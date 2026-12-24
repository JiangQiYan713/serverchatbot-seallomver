"""The CSS a profile is shown with (个人主页 → 主页外观: one of the owner's CSS slots).

A slot's CSS was only ever meant for its author's own page and nobody reviewed
it, so before other players see it:

* backslashes go first: CSS escapes (``\\75 rl(``) would hide the words below;
* ``@import`` goes (it would load anything from anywhere);
* ``url(…)`` stays only for ``data:image/…`` and the owner's own attachments
  (``/api/ext/social/file/<id>``); anything else becomes ``none``, so a
  profile cannot make every visitor's browser call another server (which would
  tell that server their IP address);
* ``image-set()`` / ``-webkit-image-set()`` (which take bare strings as URLs)
  and ``expression(`` / ``javascript:`` leftovers are dropped as well;
* 1.9: ``position: fixed`` becomes ``absolute`` and ``sticky`` ``relative``, and ``contain`` is dropped,
  so the popup's ``contain: layout paint`` holds and the CSS cannot lay a fake page (a login form)
  over the whole site.

The browser then applies it inside a Shadow DOM around the profile only.
"""
from __future__ import annotations

import re

MAX_BYTES = 64 * 1024

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_IMPORT = re.compile(r"@import\b[^;]*;?", re.I)
_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I | re.S)
_IMAGE_SET = re.compile(r"(-webkit-)?image-set\([^)]*\)", re.I)
_DANGEROUS = re.compile(r"expression\s*\(|javascript\s*:|behavior\s*:|-moz-binding", re.I)
_FIXED = re.compile(r"(position\s*:\s*)(-webkit-)?(fixed|sticky)", re.I)
_CONTAIN = re.compile(r"(?<![\w-])contain\s*:[^;}]*;?", re.I)
_ALLOWED_URL = re.compile(r"(data:image/(png|gif|jpeg|webp);base64,[A-Za-z0-9+/=\s]+|/api/ext/social/file/\d+)")


def _url(match: re.Match[str]) -> str:
    target = match.group(2).strip()
    return f'url("{target}")' if _ALLOWED_URL.fullmatch(target) else "none"


def profile_css(css: str) -> str:
    """The slot's CSS as visitors of the profile get it ("" when there is nothing left)."""
    css = _COMMENT.sub("", (css or "").replace("\\", ""))[:MAX_BYTES]
    css = _IMPORT.sub("", css)
    css = _URL.sub(_url, css)
    css = _IMAGE_SET.sub("none", css)
    css = _DANGEROUS.sub("/* 已移除 */", css)
    css = _FIXED.sub(lambda m: m.group(1) + ("absolute" if m.group(3).lower() == "fixed" else "relative"), css)
    css = _CONTAIN.sub("", css)
    return css.strip()
