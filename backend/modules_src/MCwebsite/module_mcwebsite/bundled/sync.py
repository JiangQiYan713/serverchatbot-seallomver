"""Copies the bundled web/ and scripts/ files to the data folder without overwriting the owner's edits."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent.parent  # module_mcwebsite/


BUNDLED = {"web": PACKAGE_DIR / "web", "scripts": PACKAGE_DIR / "scripts"}


MANIFEST = ".bundled.json"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_bundled(source: Path, target: Path, logger: Any) -> None:
    """Copies the bundled files to ``target``. A file is replaced by a newer
    bundled version only while it is still the copy we shipped last time, so
    the owner's own edits are never overwritten."""
    manifest_path = target / MANIFEST
    try:
        shipped = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        shipped = {}
    new_manifest: dict[str, str] = {}
    for file in sorted(p for p in source.rglob("*") if p.is_file()):
        relative = file.relative_to(source).as_posix()
        if "__pycache__" in relative:
            continue
        bundled_hash = _digest(file)
        destination = target / relative
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, destination)
        else:
            current = _digest(destination)
            if current != bundled_hash:
                if shipped.get(relative) == current:
                    shutil.copyfile(file, destination)
                else:
                    logger.info("保留你修改过的 %s（新版模块自带的版本未覆盖它）", destination)
                    new_manifest[relative] = shipped.get(relative, "")
                    continue
        new_manifest[relative] = bundled_hash
    target.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(new_manifest, indent=1, sort_keys=True), encoding="utf-8")
