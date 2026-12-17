"""Fingerprint only release inputs, never local credentials or player data."""

import hashlib
import json
from pathlib import Path


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def build_identity(root, *, source_worlds=False):
    root = Path(root).resolve()
    files = {}
    for name in ("version.json", "index.html", "api_release.spec", "build_identity.py", "requirements.txt"):
        files[name] = digest(root / name)
    for name in ("api_release_onedir.spec", "requirements-runtime.txt", "requirements-dev.txt"):
        candidate = root / name
        if candidate.is_file():
            files[name] = digest(candidate)
    for name in ("backend", "js", "css", "static", "avatars", "prompts", "content_schemas"):
        directory = root / name
        if not directory.exists():
            continue
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.name.startswith(".") or path.suffix in {".pyc", ".log", ".dat"}:
                continue
            if name == "backend" and path.suffix not in {".py", ".json"}:
                continue
            files[path.relative_to(root).as_posix()] = digest(path)
    world_root = root / "worlds" if source_worlds else root / "release" / "build_worlds_clean"
    if not world_root.exists():
        raise ValueError("Prepare clean release worlds before building")
    wiki = world_root / "world_touhou/wiki"
    if source_worlds and (wiki / "published.json").is_file():
        from backend.services.wiki_store import Store, release_files
        for name, content in release_files(Store(wiki.parent, wiki)).items():
            files["worlds/world_touhou/wiki/" + name] = hashlib.sha256(content.encode("utf-8")).hexdigest()
    for path in sorted(world_root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(world_root)
        is_runtime_file = (
            "sessions" in relative.parts
            or "__pycache__" in relative.parts
            or any(part.startswith(".") for part in relative.parts)
            or path.name == "profile_codex.json"
            or ".sqlite3" in path.name
        )
        if source_worlds and path.is_relative_to(wiki):
            continue
        if source_worlds and is_runtime_file:
            continue
        if is_runtime_file:
            raise ValueError("Release world contains runtime files")
        files["worlds/" + relative.as_posix()] = digest(path)
    version = json.loads((root / "version.json").read_text(encoding="utf-8-sig"))
    identity = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return {"build_id": identity, "version": version["version"], "files": files}


def write_build_identity(root):
    root = Path(root)
    output = root / "release" / "build-info.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(build_identity(root), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return str(output)


if __name__ == "__main__":
    print(build_identity(Path(__file__).parent)["build_id"])
