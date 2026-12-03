"""Which modules need a new GitHub release?

    python tools/module_release_plan.py [owner/repo]

Builds every module from ``git archive HEAD`` (so line endings follow
.gitattributes exactly as in a release export) and compares each zip's SHA-256
with the ``module_<Name>.zip`` asset of the newest ``module-<Name>-v*``
release (GitHub stores a sha256 digest for every asset). Prints one line per
module: unchanged (skip), new release needed, or changed without a version
bump (fix module.yml first). Uses the ``gh`` CLI for the GitHub API.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.updates.modules import MODULE_TAG  # noqa: E402
from app.updates import is_newer  # noqa: E402
from build_modules import SOURCE, build, manifest  # noqa: E402


def releases(repository: str) -> list[dict]:
    output = subprocess.run(
        ["gh", "api", f"repos/{repository}/releases?per_page=100", "--paginate"],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(output.replace("][", ","))


def main() -> int:
    repository = sys.argv[1] if len(sys.argv) > 1 else "JiangQiYan713/serverchatbot-seallomver"
    latest: dict[str, tuple[str, str]] = {}
    for item in releases(repository):
        match = MODULE_TAG.fullmatch(item.get("tag_name", ""))
        if not match:
            continue
        name, version = match.groups()
        asset = next((a for a in item.get("assets", []) if a["name"] == f"module_{name}.zip"), None)
        if asset and (name not in latest or is_newer(version, latest[name][0])):
            latest[name] = (version, str(asset.get("digest") or ""))
    problems = 0
    with tempfile.TemporaryDirectory() as directory:
        export = Path(directory) / "export"
        export.mkdir()
        archive = subprocess.run(
            ["git", "archive", "HEAD", "backend/modules_src"],
            cwd=SOURCE.parent.parent, check=True, capture_output=True,
        ).stdout
        import io
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(export, filter="data")
        source = export / "backend" / "modules_src"
        for path in build(Path(directory) / "zips", source=source):
            meta = manifest(source / path.stem.removeprefix("module_"))
            name, version = str(meta["name"]), str(meta["version"])
            digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
            previous = latest.get(name)
            if previous is None:
                print(f"{name} {version}: 首次发布 → module-{name}-v{version}")
            elif previous[1] == digest:
                print(f"{name} {version}: 与已发布的 {previous[0]} 完全相同，跳过")
            elif is_newer(version, previous[0]):
                print(f"{name} {previous[0]} → {version}: 需要发布 module-{name}-v{version}")
            else:
                problems += 1
                print(f"{name}: 内容有变化但版本仍是 {version}（已发布 {previous[0]}），请先提高 module.yml 的 version")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
