"""Cross-platform PyInstaller build helper (defaults to fast-boot onedir without UPX)."""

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
    source_worlds = ROOT / "worlds" / "world_touhou"
    if not source_worlds.exists():
        raise FileNotFoundError(f"Bundled world directory missing: {source_worlds}")
    target = destination / "world_touhou"
    if destination.exists():
        shutil.rmtree(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        source_worlds,
        target,
        ignore=shutil.ignore_patterns("characters", "*.sqlite3*", "__pycache__"),
    )
    (target / "characters").mkdir(parents=True, exist_ok=True)
    return destination


def build_release(mode: str = "onedir", dry_run: bool = False) -> Path:
    spec_path = SPEC_MAP[mode]
    if not spec_path.exists():
        raise FileNotFoundError(f"PyInstaller spec not found: {spec_path}")
    clean_worlds = ROOT / "release" / "build_worlds_clean"
    if dry_run:
        return spec_path
    prepare_clean_worlds(clean_worlds)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(spec_path)]
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    return ROOT / "dist" / ("touhou" if mode == "onedir" else "touhou.exe")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build TouHou desktop release bundle.")
    parser.add_argument("--mode", choices=("onedir", "onefile"), default="onedir")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    artifact = build_release(mode=args.mode, dry_run=args.dry_run)
    print(f"Release target ({args.mode}): {artifact}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
