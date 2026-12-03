"""Semver-style version keys: 1.2.0-alpha.1 < 1.2.0."""
from __future__ import annotations

import re

_VERSION = re.compile(
    r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?"
)


def parse_version(value: str) -> tuple | None:
    """Semver-style key; a release sorts after its pre-releases."""
    match = _VERSION.fullmatch(value.strip())
    if match is None:
        return None
    major, minor, patch, pre = match.groups()
    if pre is None:
        pre_key: tuple = ((1,),)
    else:
        pre_key = ((0,), *(
            (0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in pre.split(".")
        ))
    return (int(major), int(minor), int(patch), pre_key)


def is_newer(candidate: str, current: str) -> bool:
    new_key, old_key = parse_version(candidate), parse_version(current)
    return new_key is not None and old_key is not None and new_key > old_key
