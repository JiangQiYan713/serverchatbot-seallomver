"""Packs backend/modules_src/<name>/ into module_<name>.zip files.

    python tools/build_modules.py [--bundled-only] [output_dir]   (default: backend/module)

Release builds put the zips both inside the backend zip (module/) and next
to it as separate release assets. Modules with ``bundled: false`` in
module.yml (e.g. MCwebsite, which opens a public port) are only released as
separate assets; ``--bundled-only`` skips them.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parent.parent
SOURCE = BACKEND / "modules_src"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def bundled(folder: Path) -> bool:
    manifest = yaml.safe_load((folder / "module.yml").read_text(encoding="utf-8")) or {}
    return manifest.get("bundled", True) is not False


def build(output: Path, bundled_only: bool = False) -> list[Path]:
    output.mkdir(parents=True, exist_ok=True)
    built = []
    for folder in sorted(SOURCE.iterdir()):
        if not (folder / "module.yml").is_file():
            continue
        if bundled_only and not bundled(folder):
            continue
        target = output / f"module_{folder.name}.zip"
        files = sorted(
            path for path in folder.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
        )
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                info = zipfile.ZipInfo(path.relative_to(folder).as_posix(), FIXED_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (0o755 if path.suffix == ".sh" else 0o644) << 16
                archive.writestr(info, path.read_bytes())
        built.append(target)
    return built


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if a != "--bundled-only"]
    destination = Path(arguments[0]) if arguments else BACKEND / "module"
    for path in build(destination, bundled_only="--bundled-only" in sys.argv):
        print(path)
