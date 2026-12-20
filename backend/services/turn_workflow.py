"""LangGraph Functional API adapter for resumable model generation."""

import asyncio
import hashlib
import importlib
import json
import logging
import math
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, Optional, Type

from pydantic import BaseModel

from backend.config import DATA_DIR
from backend.services.ai_contracts import (
    DialogueTurnResult,
    EnvironmentTurnResult,
    parse_turn_response,
)
from backend.services.ai_service import ai_service, call_ai_async


os.environ.setdefault("LANGSMITH_TRACING", "false")
os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")

logger = logging.getLogger(__name__)

CHECKPOINT_PATH = Path(DATA_DIR) / "runtime" / "turn_checkpoints.sqlite3"
WORKFLOW_VERSION = 2
PROMPT_CONTRACT_VERSION = 1
CHECKPOINT_RETENTION_HOURS = int(os.environ.get("TOUHOU_CHECKPOINT_RETENTION_HOURS", "72"))
MAX_CHECKPOINT_THREADS = int(os.environ.get("TOUHOU_MAX_CHECKPOINT_THREADS", "200"))

_RUNTIMES: Dict[str, Dict[str, Any]] = {}
_RUNTIME_GUARDS: Dict[str, asyncio.Lock] = {}
_LAST_DIAGNOSTIC: Dict[str, Any] = {
    "enabled": False,
    "fallback": False,
    "recovered": False,
    "cleanup_error": None,
    "last_error": None,
}


class WorkflowUnavailableError(RuntimeError):
    """Checkpoint runtime cannot be used, but the legacy path remains available."""


class TurnInputConflictError(RuntimeError):
    """A turn id was reused with different generation input."""


def _runtime_thread_id(thread_id: str) -> str:
    return f"turn-v{WORKFLOW_VERSION}:{thread_id}"


def _runtime_key(path: Path = None) -> str:
    target = Path(path or CHECKPOINT_PATH).resolve()
    return f"{target}|loop:{id(asyncio.get_running_loop())}"


def _runtime_guard(path: Path = None) -> asyncio.Lock:
    key = _runtime_key(path)
    guard = _RUNTIME_GUARDS.get(key)
    if guard is None:
        guard = asyncio.Lock()
        _RUNTIME_GUARDS[key] = guard
    return guard


def _contract_for_kind(kind: str) -> Type[BaseModel]:
    return DialogueTurnResult if kind == "npc_dialogue" else EnvironmentTurnResult


def _input_identity(
    kind: str,
    prompt: str,
    temperature: float,
    system_prompt: Optional[str] = None,
) -> Dict[str, str]:
    payload = {
        "kind": kind,
        "prompt": prompt,
        "temperature": round(float(temperature), 6),
        "workflow_version": WORKFLOW_VERSION,
        "prompt_contract_version": PROMPT_CONTRACT_VERSION,
        "model": str(getattr(ai_service, "model", "") or ""),
    }
    if system_prompt:
        payload["system_prompt"] = system_prompt
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return {
        "input_hash": hashlib.sha256(encoded).hexdigest(),
        "model": payload["model"],
    }


def _load_runtime_dependencies() -> Dict[str, Any]:
    try:
        aiosqlite = importlib.import_module("aiosqlite")
        sqlite_module = importlib.import_module("langgraph.checkpoint.sqlite.aio")
        func_module = importlib.import_module("langgraph.func")
        types_module = importlib.import_module("langgraph.types")
    except (ImportError, ModuleNotFoundError) as exc:
        raise WorkflowUnavailableError(f"LangGraph 运行依赖不可用: {exc}") from exc
    return {
        "aiosqlite": aiosqlite,
        "AsyncSqliteSaver": sqlite_module.AsyncSqliteSaver,
        "entrypoint": func_module.entrypoint,
        "task": func_module.task,
        "RetryPolicy": types_module.RetryPolicy,
    }


def _build_workflow(saver: Any, kind: str, dependencies: Dict[str, Any]):
    from backend.services.ai_service import get_outer_timeout

    task = dependencies["task"]
    entrypoint = dependencies["entrypoint"]
    RetryPolicy = dependencies["RetryPolicy"]
    outer_timeout = get_outer_timeout(single_attempt=False)
    gen_timeout = min(360, max(165, int(math.ceil(outer_timeout)) + 20))
    entry_timeout = min(390, gen_timeout + 20)

    @task(
        name="generate_turn_response",
        timeout=gen_timeout,
        retry_policy=RetryPolicy(max_attempts=1),
    )
    async def generate_turn_response(payload: Dict) -> str:
        sys_prompt = payload.get("system_prompt") or None
        if sys_prompt:
            return await call_ai_async(
                str(payload.get("prompt") or ""),
                temperature=float(payload.get("temperature", 0.8)),
                system_prompt=sys_prompt,
            )
        return await call_ai_async(
            str(payload.get("prompt") or ""),
            temperature=float(payload.get("temperature", 0.8)),
        )

    @task(name="parse_turn_contract")
    def parse_turn_contract(payload: Dict) -> Dict:
        return parse_turn_response(
            str(payload.get("response") or ""),
            _contract_for_kind(str(payload.get("kind") or kind)),
        )

    @entrypoint(
        checkpointer=saver,
        name=f"{kind}_turn_v{WORKFLOW_VERSION}",
        timeout=entry_timeout,
    )
    async def workflow(inputs: Dict) -> Dict:
        response = await generate_turn_response({
            "prompt": inputs["prompt"],
            "system_prompt": inputs.get("system_prompt"),
            "temperature": inputs.get("temperature", 0.8),
        })
        result = await parse_turn_contract({
            "kind": inputs["kind"],
            "response": response,
        })
        return {"response": response, "result": result}

    return workflow


async def _configure_connection(connection: Any) -> None:
    await connection.execute("PRAGMA auto_vacuum=INCREMENTAL")
    await connection.execute("PRAGMA journal_mode=WAL")
    await connection.execute("PRAGMA synchronous=NORMAL")
    await connection.execute("PRAGMA busy_timeout=5000")
    await connection.execute(
        """
        CREATE TABLE IF NOT EXISTS touhou_turn_threads (
            thread_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '',
            workflow_version INTEGER NOT NULL,
            prompt_contract_version INTEGER NOT NULL,
            status TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            recovered INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    await connection.commit()


def _quarantine_checkpoint(path: Path) -> None:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        if not candidate.exists():
            continue
        target = candidate.with_name(f"{candidate.name}.corrupt-{stamp}")
        try:
            candidate.replace(target)
        except OSError:
            logger.exception("Unable to quarantine checkpoint file %s", candidate)


def _connection_lock(runtime: Dict[str, Any]) -> asyncio.Lock:
    """Share AsyncSqliteSaver's asyncio.Lock so raw SQL never overlaps saver transactions."""
    saver = runtime.get("saver")
    saver_lock = getattr(saver, "lock", None)
    if isinstance(saver_lock, asyncio.Lock):
        return saver_lock
    lock = runtime.get("db_lock")
    if not isinstance(lock, asyncio.Lock):
        lock = asyncio.Lock()
        runtime["db_lock"] = lock
    return lock


async def _connect_for_runtime(aiosqlite, path):
    # Cancelling the await on aiosqlite.connect can leave a SQLite handle in
    # its worker thread before it has been assigned to our runtime.
    opening = asyncio.ensure_future(aiosqlite.connect(str(path.resolve())))
    try:
        return await asyncio.shield(opening)
    except asyncio.CancelledError:
        try:
            connection = await opening
            await connection.close()
        except Exception as exc:
            from backend.utils.runtime_diagnostics import record_suppressed_error
            record_suppressed_error("turn_workflow.cancel_open", exc)
        raise


async def _open_runtime(kind: str, *, retry_corrupt: bool = True) -> Dict[str, Any]:
    path = Path(CHECKPOINT_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    dependencies = _load_runtime_dependencies()
    connection = None
    try:
        connection = await _connect_for_runtime(dependencies["aiosqlite"], path)
        await _configure_connection(connection)
        saver = dependencies["AsyncSqliteSaver"](connection)
        await saver.setup()
        saver_lock = getattr(saver, "lock", None)
        runtime = {
            "connection": connection,
            "saver": saver,
            "db_lock": saver_lock if isinstance(saver_lock, asyncio.Lock) else asyncio.Lock(),
            "workflows": {},
            "dependencies": dependencies,
            "last_gc": 0.0,
        }
        runtime["workflows"][kind] = _build_workflow(saver, kind, dependencies)
        await _garbage_collect(runtime, force=True)
        return runtime
    except asyncio.CancelledError:
        if connection is not None:
            await connection.close()
        raise
    except WorkflowUnavailableError:
        if connection is not None:
            await connection.close()
        raise
    except Exception as exc:
        if connection is not None:
            try:
                await connection.close()
            except Exception as close_exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("turn_workflow.close_connection", close_exc)
        message = str(exc).lower()
        corrupt = any(
            marker in message
            for marker in ("not a database", "malformed", "disk image is malformed")
        )
        if corrupt and retry_corrupt:
            logger.error("Checkpoint database is corrupt; rebuilding it: %s", exc)
            _quarantine_checkpoint(path)
            return await _open_runtime(kind, retry_corrupt=False)
        raise WorkflowUnavailableError(f"检查点数据库不可用: {exc}") from exc


async def _get_runtime(kind: str) -> Dict[str, Any]:
    key = _runtime_key()
    runtime = _RUNTIMES.get(key)
    if runtime is not None:
        if kind not in runtime["workflows"]:
            runtime["workflows"][kind] = _build_workflow(
                runtime["saver"], kind, runtime["dependencies"]
            )
        await _garbage_collect(runtime)
        return runtime
    async with _runtime_guard():
        runtime = _RUNTIMES.get(key)
        if runtime is None:
            runtime = await _open_runtime(kind)
            _RUNTIMES[key] = runtime
        elif kind not in runtime["workflows"]:
            runtime["workflows"][kind] = _build_workflow(
                runtime["saver"], kind, runtime["dependencies"]
            )
    return runtime


async def _garbage_collect(runtime: Dict[str, Any], *, force: bool = False) -> None:
    now = time.time()
    if not force and now - float(runtime.get("last_gc", 0)) < 3600:
        return
    runtime["last_gc"] = now
    connection = runtime["connection"]
    lock = _connection_lock(runtime)
    cutoff = now - max(1, CHECKPOINT_RETENTION_HOURS) * 3600
    async with lock:
        async with connection.execute(
            """
            SELECT thread_id FROM touhou_turn_threads
            WHERE updated_at < ?
            ORDER BY updated_at ASC
            """,
            (cutoff,),
        ) as cursor:
            expired = [row[0] for row in await cursor.fetchall()]
        async with connection.execute(
            """
            SELECT thread_id FROM touhou_turn_threads
            WHERE status != 'running'
            ORDER BY updated_at DESC
            LIMIT -1 OFFSET ?
            """,
            (max(1, MAX_CHECKPOINT_THREADS),),
        ) as cursor:
            overflow = [row[0] for row in await cursor.fetchall()]

    target_threads = list(dict.fromkeys(expired + overflow))
    for thread_id in target_threads:
        await runtime["saver"].adelete_thread(thread_id)

    async with lock:
        try:
            for thread_id in target_threads:
                await connection.execute(
                    "DELETE FROM touhou_turn_threads WHERE thread_id = ?", (thread_id,)
                )
            # Also prune old terminated collaborative-agent ledger rows sharing turn_checkpoints.sqlite3
            agent_pruned = await _prune_agent_tables(connection, cutoff)
            if target_threads or agent_pruned:
                await connection.commit()
        except BaseException:
            try:
                await connection.rollback()
            except Exception:
                pass
            raise
        if target_threads or agent_pruned:
            await connection.execute("PRAGMA incremental_vacuum(200)")
            await connection.execute("PRAGMA wal_checkpoint(PASSIVE)")


async def _prune_agent_tables(connection, cutoff: float) -> bool:
    cursor = await connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('agent_turns', 'agent_jobs', 'agent_calls', 'wiki_pins', 'checkpoints', 'writes')"
    )
    existing_tables = {row[0] for row in await cursor.fetchall()}
    if "agent_turns" not in existing_tables:
        return False
    cursor = await connection.execute(
        """
        SELECT scope FROM agent_turns
        WHERE status != 'running' AND updated < ?
        """,
        (cutoff,),
    )
    expired_scopes = [row[0] for row in await cursor.fetchall()]
    cursor = await connection.execute(
        """
        SELECT scope FROM agent_turns
        WHERE status != 'running'
        ORDER BY updated DESC
        LIMIT -1 OFFSET ?
        """,
        (max(1, MAX_CHECKPOINT_THREADS),),
    )
    overflow_scopes = [row[0] for row in await cursor.fetchall()]
    scopes_to_remove = list(dict.fromkeys(expired_scopes + overflow_scopes))
    if not scopes_to_remove:
        return False
    placeholders = ",".join("?" for _ in scopes_to_remove)
    job_ids: set[str] = set()
    if "agent_jobs" in existing_tables:
        col_cur = await connection.execute("PRAGMA table_info(agent_jobs)")
        job_cols = {row[1] for row in await col_cur.fetchall()}
        if "job" in job_cols:
            cursor = await connection.execute(
                f"SELECT job FROM agent_jobs WHERE scope IN ({placeholders})",
                tuple(scopes_to_remove),
            )
            for row in await cursor.fetchall():
                if row and row[0]:
                    job_ids.add(str(row[0]))
    turn_col_cur = await connection.execute("PRAGMA table_info(agent_turns)")
    turn_cols = {row[1] for row in await turn_col_cur.fetchall()}
    if "jobs" in turn_cols:
        cursor = await connection.execute(
            f"SELECT jobs FROM agent_turns WHERE scope IN ({placeholders})",
            tuple(scopes_to_remove),
        )
        for row in await cursor.fetchall():
            if not row or not row[0]:
                continue
            try:
                parsed = json.loads(row[0])
                if isinstance(parsed, list):
                    for item in parsed:
                        if item:
                            job_ids.add(str(item))
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("turn_workflow.prune_jobs_json", exc)

    if job_ids:
        thread_ids = [f"agent-v1:{job}" for job in sorted(job_ids)]
        for i in range(0, len(thread_ids), 400):
            batch = thread_ids[i:i + 400]
            batch_ph = ",".join("?" for _ in batch)
            for ckpt_table in ("checkpoints", "writes"):
                if ckpt_table in existing_tables:
                    await connection.execute(
                        f"DELETE FROM {ckpt_table} WHERE thread_id IN ({batch_ph})",
                        tuple(batch),
                    )

    for table in ("agent_jobs", "agent_calls", "wiki_pins", "agent_turns"):
        if table in existing_tables:
            await connection.execute(
                f"DELETE FROM {table} WHERE scope IN ({placeholders})",
                tuple(scopes_to_remove),
            )
    return True


async def _prepare_thread(
    runtime: Dict[str, Any],
    *,
    runtime_thread_id: str,
    kind: str,
    identity: Dict[str, str],
) -> bool:
    connection = runtime["connection"]
    lock = _connection_lock(runtime)
    async with lock:
        async with connection.execute(
            """
            SELECT input_hash, workflow_version, prompt_contract_version
            FROM touhou_turn_threads WHERE thread_id = ?
            """,
            (runtime_thread_id,),
        ) as cursor:
            row = await cursor.fetchone()
    config = {"configurable": {"thread_id": runtime_thread_id}}
    checkpoint = await runtime["saver"].aget_tuple(config)

    # V1 checkpoints did not carry request identity. Discarding an unfinished
    # legacy checkpoint is safer than resuming it against an unverified prompt.
    if checkpoint is not None and row is None:
        await runtime["saver"].adelete_thread(runtime_thread_id)
        checkpoint = None

    now = time.time()
    async with lock:
        async with connection.execute(
            """
            SELECT input_hash, workflow_version, prompt_contract_version
            FROM touhou_turn_threads WHERE thread_id = ?
            """,
            (runtime_thread_id,),
        ) as cursor:
            row = await cursor.fetchone()
        try:
            if row is not None:
                if (
                    row[0] != identity["input_hash"]
                    or int(row[1]) != WORKFLOW_VERSION
                    or int(row[2]) != PROMPT_CONTRACT_VERSION
                ):
                    raise TurnInputConflictError(
                        "相同 turn_id 已用于不同的回合输入，请生成新的 turn_id"
                    )
                await connection.execute(
                    """
                    UPDATE touhou_turn_threads
                    SET status = ?, updated_at = ?, recovered = ?
                    WHERE thread_id = ?
                    """,
                    ("recovering" if checkpoint is not None else "starting", now, int(checkpoint is not None), runtime_thread_id),
                )
            else:
                await connection.execute(
                    """
                    INSERT INTO touhou_turn_threads (
                        thread_id, kind, input_hash, model, workflow_version,
                        prompt_contract_version, status, created_at, updated_at, recovered
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        runtime_thread_id,
                        kind,
                        identity["input_hash"],
                        identity["model"],
                        WORKFLOW_VERSION,
                        PROMPT_CONTRACT_VERSION,
                        "starting",
                        now,
                        now,
                    ),
                )
            await connection.commit()
        except BaseException:
            try:
                await connection.rollback()
            except Exception:
                pass
            raise
    return checkpoint is not None


async def _set_thread_status(runtime: Dict[str, Any], thread_id: str, status: str) -> None:
    connection = runtime["connection"]
    async with _connection_lock(runtime):
        try:
            await connection.execute(
                "UPDATE touhou_turn_threads SET status = ?, updated_at = ? WHERE thread_id = ?",
                (status, time.time(), thread_id),
            )
            await connection.commit()
        except BaseException:
            try:
                await connection.rollback()
            except Exception:
                pass
            raise


async def _legacy_generation(
    kind: str,
    prompt: str,
    temperature: float,
    system_prompt: Optional[str] = None,
) -> Dict:
    if system_prompt:
        response = await call_ai_async(prompt, temperature=temperature, system_prompt=system_prompt)
    else:
        response = await call_ai_async(prompt, temperature=temperature)
    return {
        "response": response,
        "result": parse_turn_response(response, _contract_for_kind(kind)),
        "workflow_fallback": True,
    }


async def run_turn_workflow(
    *,
    kind: str,
    prompt: str,
    thread_id: str,
    temperature: float = 0.8,
    system_prompt: Optional[str] = None,
) -> Dict:
    """Run or resume generation without making gameplay-state writes."""
    _LAST_DIAGNOSTIC.update({
        "enabled": True,
        "fallback": False,
        "recovered": False,
        "cleanup_error": None,
        "last_error": None,
    })
    try:
        runtime = await _get_runtime(kind)
    except WorkflowUnavailableError as exc:
        logger.warning("%s; using direct generation for this turn", exc)
        _LAST_DIAGNOSTIC.update({"fallback": True, "last_error": str(exc)})
        return await _legacy_generation(kind, prompt, temperature, system_prompt=system_prompt)

    runtime_id = _runtime_thread_id(thread_id)
    identity = _input_identity(kind, prompt, temperature, system_prompt=system_prompt)
    recovered = await _prepare_thread(
        runtime,
        runtime_thread_id=runtime_id,
        kind=kind,
        identity=identity,
    )
    _LAST_DIAGNOSTIC["recovered"] = recovered
    workflow = runtime["workflows"][kind]
    config = {"configurable": {"thread_id": runtime_id}}
    workflow_input = None if recovered else {
        "kind": kind,
        "prompt": prompt,
        "system_prompt": system_prompt,
        "temperature": temperature,
    }
    await _set_thread_status(runtime, runtime_id, "generating")
    started_at = time.perf_counter()
    try:
        result = await workflow.ainvoke(workflow_input, config=config)
    except Exception as exc:
        await _set_thread_status(runtime, runtime_id, "interrupted")
        _LAST_DIAGNOSTIC["last_error"] = str(exc)
        raise
    await _set_thread_status(runtime, runtime_id, "parsed")
    _LAST_DIAGNOSTIC["workflow_ms"] = round(
        (time.perf_counter() - started_at) * 1000, 2
    )
    result["workflow_recovered"] = recovered
    return result


async def clear_turn_checkpoint(thread_id: str, *, strict: bool = False) -> bool:
    """Best-effort cleanup after a durable game-state commit."""
    if not CHECKPOINT_PATH.exists():
        return True
    try:
        runtime = await _get_runtime("environment")
        runtime_id = _runtime_thread_id(thread_id)
        await runtime["saver"].adelete_thread(runtime_id)
        connection = runtime["connection"]
        async with _connection_lock(runtime):
            try:
                await connection.execute(
                    "DELETE FROM touhou_turn_threads WHERE thread_id = ?", (runtime_id,)
                )
                await connection.commit()
            except BaseException:
                try:
                    await connection.rollback()
                except Exception:
                    pass
                raise
        _LAST_DIAGNOSTIC["cleanup_error"] = None
        return True
    except Exception as exc:
        _LAST_DIAGNOSTIC["cleanup_error"] = str(exc)
        logger.exception("Checkpoint cleanup failed for %s", thread_id)
        if strict:
            raise
        return False


async def clear_all_turn_checkpoints() -> Dict[str, Any]:
    """Delete all recovery threads without touching character save files."""
    if not CHECKPOINT_PATH.exists():
        return {"cleared": 0}
    try:
        runtime = await _get_runtime("environment")
    except WorkflowUnavailableError:
        cleared = 0
        for candidate in (
            CHECKPOINT_PATH,
            Path(f"{CHECKPOINT_PATH}-wal"),
            Path(f"{CHECKPOINT_PATH}-shm"),
        ):
            if candidate.exists():
                candidate.unlink(missing_ok=True)
                cleared += 1
        return {"cleared": cleared}
    connection = runtime["connection"]
    lock = _connection_lock(runtime)
    async with lock:
        async with connection.execute("SELECT thread_id FROM touhou_turn_threads") as cursor:
            thread_ids = [row[0] for row in await cursor.fetchall()]
        try:
            async with connection.execute("SELECT DISTINCT thread_id FROM checkpoints") as cursor:
                thread_ids.extend(row[0] for row in await cursor.fetchall())
        except Exception as exc:
            from backend.utils.runtime_diagnostics import record_suppressed_error
            record_suppressed_error("turn_workflow.clear_checkpoints_query", exc)
    thread_ids = list(dict.fromkeys(thread_ids))
    for thread_id in thread_ids:
        await runtime["saver"].adelete_thread(thread_id)
    async with lock:
        try:
            await connection.execute("DELETE FROM touhou_turn_threads")
            async with connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_turns'") as cursor:
                has_agent_turns = await cursor.fetchone()
            if has_agent_turns:
                await connection.execute("UPDATE agent_turns SET status='cancelled',jobs='[]' WHERE status!='committed'")
            await connection.commit()
        except BaseException:
            try:
                await connection.rollback()
            except Exception:
                pass
            raise
    return {"cleared": len(thread_ids)}


async def get_checkpoint_metrics() -> Dict[str, Any]:
    if not CHECKPOINT_PATH.exists():
        return {
            "active_threads": 0,
            "oldest_age_seconds": 0,
            "database_bytes": 0,
        }
    try:
        runtime = await _get_runtime("environment")
        async with _connection_lock(runtime):
            async with runtime["connection"].execute(
                "SELECT COUNT(*), MIN(created_at) FROM touhou_turn_threads"
            ) as cursor:
                count, oldest = await cursor.fetchone()
        return {
            "active_threads": int(count or 0),
            "oldest_age_seconds": max(0, int(time.time() - oldest)) if oldest else 0,
            "database_bytes": CHECKPOINT_PATH.stat().st_size,
        }
    except Exception as exc:
        return {
            "active_threads": 0,
            "oldest_age_seconds": 0,
            "database_bytes": CHECKPOINT_PATH.stat().st_size if CHECKPOINT_PATH.exists() else 0,
            "error": str(exc),
        }


def _read_persisted_status(path: Path, character_id: str, turn_id: str, timeline_epoch: str) -> Dict[str, Any]:
    """Polling must never migrate, rotate or open a long-lived writer on a checkpoint."""
    from backend.services.npc_agent_runtime import _sqlite_ro_uri, persisted_agent_status

    agent_status = persisted_agent_status(path, character_id, turn_id, timeline_epoch)
    if agent_status:
        return agent_status
    suffix = ":" + timeline_epoch if timeline_epoch else ""
    candidates = tuple(
        _runtime_thread_id(f"{character_id}:{kind}:{turn_id}{suffix}")
        for kind in ("environment", "npc_dialogue")
    )
    with closing(sqlite3.connect(_sqlite_ro_uri(path), uri=True, timeout=5)) as connection:
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='touhou_turn_threads'"
        ).fetchone():
            return {"state": "unknown"}
        row = connection.execute(
            """SELECT kind, status, updated_at, recovered FROM touhou_turn_threads
               WHERE thread_id IN (?, ?) ORDER BY updated_at DESC LIMIT 1""",
            candidates,
        ).fetchone()
    if row is None:
        return {"state": "unknown"}
    return {
        "state": str(row[1]),
        "kind": str(row[0]),
        "updated_at": float(row[2]),
        "recovered": bool(row[3]),
        "persisted": True,
    }


async def get_persisted_turn_status(character_id: str, turn_id: str, timeline_epoch: str = "") -> Dict[str, Any]:
    """Read recovery state after a process restart without exposing prompt data."""
    path = Path(CHECKPOINT_PATH)
    if not path.exists():
        return {"state": "unknown"}
    try:
        return await asyncio.to_thread(_read_persisted_status, path, character_id, turn_id, timeline_epoch)
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        return {"state": "unknown", "error": str(exc)}


def get_workflow_diagnostic() -> Dict[str, Any]:
    return dict(_LAST_DIAGNOSTIC)


async def close_workflow_runtime(path: Path = None) -> None:
    """Close SQLite workers during tests and application shutdown."""
    if path is None:
        keys = list(_RUNTIMES)
    else:
        path_key = str(Path(path).resolve())
        keys = [key for key in _RUNTIMES if key.startswith(f"{path_key}|loop:")]
    for key in keys:
        runtime = _RUNTIMES.pop(key, None)
        _RUNTIME_GUARDS.pop(key, None)
        if runtime is not None:
            async with _connection_lock(runtime):
                await runtime["connection"].close()


def workflow_enabled() -> bool:
    return os.environ.get("TOUHOU_LANGGRAPH", "1").lower() not in ("0", "false", "no")
