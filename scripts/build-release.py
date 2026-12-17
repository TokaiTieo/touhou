"""Cross-platform PyInstaller build helper (defaults to onefile to match release.ps1/release_status.py; supports --mode onedir)."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC_MAP = {
    "onedir": ROOT / "api_release_onedir.spec",
    "onefile": ROOT / "api_release.spec",
}


def prepare_clean_worlds(destination: Path) -> Path:
    source_root = ROOT / "worlds"
    source_worlds = source_root / "world_touhou"
    if not source_worlds.exists():
        raise FileNotFoundError(f"Bundled world directory missing: {source_worlds}")
    target = destination / "world_touhou"
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)
    worlds_index = source_root / "worlds_index.json"
    if worlds_index.is_file():
        shutil.copy2(worlds_index, destination / "worlds_index.json")
    shutil.copytree(
        source_worlds,
        target,
        ignore=shutil.ignore_patterns("sessions", "wiki", "*.sqlite3*", "__pycache__", ".*"),
    )
    (target / "sessions" / "characters").mkdir(parents=True, exist_ok=True)
    published_wiki = source_worlds / "wiki" / "published.json"
    if published_wiki.is_file():
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "static-wiki.py"), "export", "--destination", str(target / "wiki")],
            cwd=str(ROOT),
            check=True,
        )
    return destination


def _release_artifact_path(mode: str, platform: str | None = None) -> Path:
    plat = platform or sys.platform
    if mode == "onedir":
        return ROOT / "dist" / "touhou"
    binary_name = "touhou.exe" if plat == "win32" else "touhou"
    return ROOT / "dist" / binary_name


def build_release(mode: str = "onefile", dry_run: bool = False) -> Path:
    spec_path = SPEC_MAP[mode]
    if not spec_path.exists():
        raise FileNotFoundError(f"PyInstaller spec not found: {spec_path}")
    clean_worlds = ROOT / "release" / "build_worlds_clean"
    if dry_run:
        return spec_path
    prepare_clean_worlds(clean_worlds)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from build_identity import write_build_identity
    write_build_identity(ROOT)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(spec_path)]
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    return _release_artifact_path(mode)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build TouHou desktop release bundle.")
    parser.add_argument("--mode", choices=("onedir", "onefile"), default="onefile")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    artifact = build_release(mode=args.mode, dry_run=args.dry_run)
    print(f"Release target ({args.mode}): {artifact}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
