"""In-process coordination and status tracking for player turns."""

import asyncio
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from functools import wraps
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple


TurnOperation = Callable[[], Awaitable[Dict[str, Any]]]


@dataclass
class TurnStatus:
    character_id: str
    turn_id: str
    kind: str
    state: str = "queued"
    created_at: float = 0.0
    updated_at: float = 0.0
    recovered: bool = False
    shared_waiters: int = 0
    error: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    phase_timestamps: Dict[str, float] = field(default_factory=dict)

    def public_dict(self, *, include_result: bool = False) -> Dict[str, Any]:
        payload = asdict(self)
        from backend.services.runtime_diagnostics_service import phase_durations_ms

        payload["duration_ms"] = round(max(0, self.updated_at - self.created_at) * 1000, 2)
        payload["phase_durations_ms"] = phase_durations_ms(self.phase_timestamps)
        if not include_result:
            payload.pop("result", None)
        return payload


class TurnCoordinator:
    """Serialize turns per character and share duplicate in-flight requests."""

    def __init__(self) -> None:
        self._guards: Dict[int, asyncio.Lock] = {}
        self._character_locks: Dict[Tuple[int, str], asyncio.Lock] = {}
        self._inflight: Dict[Tuple[int, str, str], asyncio.Task] = {}
        self._statuses: Dict[Tuple[str, str], TurnStatus] = {}
        self._cancel_events: Dict[Tuple[str, str], threading.Event] = {}
        self._stream_channels: Dict[Tuple[int, str, str], Dict[str, Any]] = {}
        self._closed_streams: Dict[Tuple[int, str, str], float] = {}
        self.lock_timeout = max(10.0, min(600.0, float(os.environ.get("TOUHOU_TURN_LOCK_TIMEOUT", "120") or 120)))

    def _get_or_create_channel(self, loop_id: int, character_id: str, turn_id: str, loop: Optional[asyncio.AbstractEventLoop] = None) -> Dict[str, Any]:
        key = (loop_id, str(character_id), str(turn_id))
        channel = self._stream_channels.get(key)
        if channel is None:
            channel = {
                "loop": loop or asyncio.get_running_loop(),
                "history": [],
                "history_chars": 0,
                "subscribers": set(),
            }
            self._stream_channels[key] = channel
        return channel

    def subscribe_stream(self, character_id: str, turn_id: str) -> Tuple[asyncio.Queue, list]:
        """Register an SSE subscriber for (character_id, turn_id) and return (queue, buffered_events)."""
        loop = asyncio.get_running_loop()
        channel = self._get_or_create_channel(id(loop), character_id, turn_id, loop=loop)
        queue: asyncio.Queue = asyncio.Queue()
        channel["subscribers"].add(queue)
        return queue, list(channel["history"])

    def unsubscribe_stream(self, character_id: str, turn_id: str, queue: asyncio.Queue) -> None:
        """Detach an SSE subscriber queue without affecting the underlying turn."""
        try:
            loop_id = self._loop_id()
        except RuntimeError:
            return
        key = (loop_id, str(character_id), str(turn_id))
        channel = self._stream_channels.get(key)
        if channel is None:
            return
        channel["subscribers"].discard(queue)
        if not channel["subscribers"] and key not in self._inflight:
            self._stream_channels.pop(key, None)

    def publish_stream(self, character_id: str, turn_id: str, event: str, payload: Dict[str, Any], *, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        """Broadcast a streaming event to all live subscribers and append to the replay buffer."""
        if not event:
            return
        target_loop = loop
        if target_loop is None:
            try:
                target_loop = asyncio.get_running_loop()
            except RuntimeError:
                return
        if target_loop.is_closed():
            return
        key = (id(target_loop), str(character_id), str(turn_id))
        item = (str(event), dict(payload or {}))

        def _deliver() -> None:
            channel = self._stream_channels.get(key)
            if channel is None:
                if key in self._closed_streams:
                    return
                channel = {
                    "loop": target_loop,
                    "history": [],
                    "history_chars": 0,
                    "subscribers": set(),
                }
                self._stream_channels[key] = channel
            if item[0] == "token":
                text = str(item[1].get("text") or "")
                if channel["history_chars"] + len(text) <= 65536 and len(channel["history"]) < 4096:
                    channel["history"].append(item)
                    channel["history_chars"] += len(text)
            elif item[0] == "status" and len(channel["history"]) < 4096:
                channel["history"].append(item)
            for subscriber in list(channel["subscribers"]):
                try:
                    subscriber.put_nowait(item)
                except Exception:
                    channel["subscribers"].discard(subscriber)

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is target_loop:
            _deliver()
        else:
            try:
                target_loop.call_soon_threadsafe(_deliver)
            except RuntimeError as exc:
                from backend.utils.runtime_diagnostics import record_suppressed_error
                record_suppressed_error("turn_coordinator.publish_stream_loop", exc)

    def get_cancel_event(self, character_id: str, turn_id: str) -> threading.Event:
        key = (str(character_id), str(turn_id))
        event = self._cancel_events.get(key)
        if event is None:
            event = threading.Event()
            self._cancel_events[key] = event
        return event

    @staticmethod
    def ensure_turn_id(value: Optional[str]) -> str:
        return str(value or uuid.uuid4())

    def _loop_id(self) -> int:
        return id(asyncio.get_running_loop())

    def _guard(self) -> asyncio.Lock:
        loop_id = self._loop_id()
        guard = self._guards.get(loop_id)
        if guard is None:
            guard = asyncio.Lock()
            self._guards[loop_id] = guard
        return guard

    async def execute(
        self,
        *,
        character_id: str,
        turn_id: str,
        kind: str,
        operation: TurnOperation,
    ) -> Dict[str, Any]:
        loop_id = self._loop_id()
        inflight_key = (loop_id, character_id, turn_id)
        status_key = (character_id, turn_id)
        async with self._guard():
            task = self._inflight.get(inflight_key)
            if task is None:
                self._closed_streams.pop(inflight_key, None)
                now = time.time()
                status = TurnStatus(
                    character_id=character_id,
                    turn_id=turn_id,
                    kind=kind,
                    created_at=now,
                    updated_at=now,
                    phase_timestamps={"queued": now},
                )
                self._statuses[status_key] = status
                character_key = (loop_id, character_id)
                lock = self._character_locks.setdefault(character_key, asyncio.Lock())
                task = asyncio.create_task(
                    self._run_serialized(lock, status, operation),
                    name=f"turn:{character_id}:{turn_id}",
                )
                self._inflight[inflight_key] = task
                task.add_done_callback(
                    lambda completed, key=inflight_key: self._finish_inflight(key, completed)
                )
            else:
                status = self._statuses.get(status_key)
                if status is not None:
                    status.shared_waiters += 1
                    status.recovered = True
                    status.updated_at = time.time()

        # A disconnected SSE client must not cancel the authoritative turn. A
        # retry with the same turn_id can join this task and receive its result.
        return await asyncio.shield(task)

    async def _run_serialized(
        self,
        lock: asyncio.Lock,
        status: TurnStatus,
        operation: TurnOperation,
    ) -> Dict[str, Any]:
        try:
            try:
                await asyncio.wait_for(lock.acquire(), timeout=self.lock_timeout)
            except TimeoutError as exc:
                status.state = "failed"
                status.error = "等待上一回合结束超时"
                status.updated_at = time.time()
                status.phase_timestamps["lock_timeout"] = status.updated_at
                raise TimeoutError("等待上一回合结束超时，请检查网络或重新载入角色") from exc
            try:
                status.state = "running"
                status.updated_at = time.time()
                status.phase_timestamps["running"] = status.updated_at
                result = await operation()
                status.result = result
                status.state = "committed"
                status.updated_at = time.time()
                status.phase_timestamps["committed"] = status.updated_at
                return result
            finally:
                lock.release()
        except asyncio.CancelledError:
            status.state = "cancelled"
            status.updated_at = time.time()
            status.phase_timestamps["cancelled"] = status.updated_at
            raise
        except Exception as exc:
            status.state = "failed"
            status.error = str(exc)[:500]
            status.updated_at = time.time()
            status.phase_timestamps["failed"] = status.updated_at
            raise

    def _finish_inflight(self, key: Tuple[int, str, str], task: asyncio.Task) -> None:
        current = self._inflight.get(key)
        if current is task:
            self._inflight.pop(key, None)
        if not any(item[:2] == key[:2] for item in self._inflight):
            self._character_locks.pop(key[:2], None)
        self._cancel_events.pop((key[1], key[2]), None)
        self._closed_streams[key] = time.time()
        channel = self._stream_channels.get(key)
        if channel is not None and not channel["subscribers"]:
            self._stream_channels.pop(key, None)
        if not task.cancelled():
            task.exception()
        self._prune_statuses()

    def _prune_statuses(self, *, max_entries: int = 300) -> None:
        if len(self._closed_streams) > max_entries:
            oldest = sorted(self._closed_streams.items(), key=lambda item: item[1])
            for key, _ in oldest[:max(0, len(self._closed_streams) - max_entries)]:
                self._closed_streams.pop(key, None)
        if len(self._statuses) <= max_entries:
            return
        active = {(owner, identity) for (_, owner, identity), task in self._inflight.items() if not task.done()}
        ended = [(key, status) for key, status in self._statuses.items()
                 if status.state in {"committed", "failed", "cancelled"} and key not in active]
        ended.sort(key=lambda item: item[1].updated_at)
        for key, _ in ended[:max(0, len(self._statuses) - max_entries)]:
            self._statuses.pop(key, None)

    def get_status(self, character_id: str, turn_id: str) -> Optional[TurnStatus]:
        return self._statuses.get((character_id, turn_id))

    async def cancel(self, character_id: str, turn_id: str) -> bool:
        loop_id = self._loop_id()
        key = (loop_id, character_id, turn_id)
        cancel_event = self._cancel_events.get((str(character_id), str(turn_id)))
        async with self._guard():
            task = self._inflight.get(key)
            status = self._statuses.get((character_id, turn_id))
            if task is None or task.done():
                return False
            if status is not None and status.state in {"settling", "checkpoint_cleanup", "committed"}:
                return False
            if status is not None:
                status.state = "cancelling"
                status.updated_at = time.time()
            if cancel_event is not None:
                cancel_event.set()
            task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
        return task.cancelled()

    def set_state(self, character_id: str, turn_id: str, state: str, **updates: Any) -> None:
        status = self.get_status(character_id, turn_id)
        if status is None:
            return
        status.state = state
        status.updated_at = time.time()
        status.phase_timestamps[state] = status.updated_at
        for key, value in updates.items():
            if hasattr(status, key):
                setattr(status, key, value)

    def recent_statuses(self, character_id: str, limit: int = 10) -> list:
        statuses = [
            status for (owner, _), status in self._statuses.items()
            if owner == character_id
        ]
        statuses.sort(key=lambda item: item.updated_at, reverse=True)
        return [status.public_dict() for status in statuses[:limit]]

    def endpoint(self, kind: str):
        """Wrap an existing FastAPI turn handler without changing its schema."""

        def decorator(handler):
            @wraps(handler)
            async def wrapped(request, *args, **kwargs):
                turn_id = self.ensure_turn_id(getattr(request, "turn_id", None))
                request.turn_id = turn_id
                return await self.execute(
                    character_id=str(request.character_id),
                    turn_id=turn_id,
                    kind=kind,
                    operation=lambda: handler(request, *args, **kwargs),
                )

            return wrapped

        return decorator


turn_coordinator = TurnCoordinator()
