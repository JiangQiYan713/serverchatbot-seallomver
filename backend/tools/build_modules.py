"""Packs backend/modules_src/<name>/ into module_<name>.zip files.

    python tools/build_modules.py [output_dir] [Name ...]   (default: backend/module, all modules)

Each module is released on its own (tag ``module-<Name>-v<version>``, asset
``module_<Name>.zip``); the backend zip contains no modules. Zips are built
with fixed timestamps, so an unchanged module gives a byte-identical zip:
compare the printed SHA-256 with the digest of the last release asset to see
whether a module needs a new release at all (tools/module_release_plan.py).
"""
from __future__ import annotations

import hashlib
import sys
import zipfile
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parent.parent
SOURCE = BACKEND / "modules_src"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def manifest(folder: Path) -> dict:
    return yaml.safe_load((folder / "module.yml").read_text(encoding="utf-8")) or {}


def build(output: Path, names: list[str] | None = None, source: Path = SOURCE) -> list[Path]:
    output.mkdir(parents=True, exist_ok=True)
    wanted = {name.casefold() for name in names or []}
    built = []
    for folder in sorted(source.iterdir()):
        if not (folder / "module.yml").is_file():
            continue
        if wanted and folder.name.casefold() not in wanted:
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
    arguments = sys.argv[1:]
    destination = Path(arguments[0]) if arguments else BACKEND / "module"
    for path in build(destination, arguments[1:]):
        meta = manifest(SOURCE / path.stem.removeprefix("module_"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        print(f"{path}  {meta.get('name')} {meta.get('version')}  sha256:{digest}")
