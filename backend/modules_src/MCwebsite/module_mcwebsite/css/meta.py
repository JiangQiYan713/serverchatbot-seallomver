"""The traceability header of a CSS file (可追溯信息). Since 2.5.0 the author writes,
at the top, a block that looks like real code (so nobody deletes it as "just a
comment") but that browsers skip, because ``@mcweb-css`` is not a CSS at-rule:

    @mcweb-css {
      名称: 夜间主题;
      css-version: 1.2.0;
      web: 2.5.0-alpha.1;
      modules: MCwebsite 2.5.0-alpha.1, social 1.4.0-alpha.1;
      作者: Steve;
      说明: 适配深色模式;
    }

Values must not contain ``{`` ``}`` or ``;``. The older form, a comment
``/* @mcweb-css … */`` with one "key: value" per line, is still read. Every
item becomes one [key, value]; the 示例 CSS starts with such a block filled in
with this website's versions. ``web`` (the website version the CSS was written
for) is what 检查 compares with this website.
"""
from __future__ import annotations

import re

BLOCK = re.compile(r"@mcweb-css\s*\{([^{}]*)\}")
COMMENT = re.compile(r"/\*\s*@mcweb-css\b(?!\s*\{)(.*?)\*/", re.DOTALL)   # not a block quoted in a comment
_ITEM = re.compile(r"^\s*\*?\s*([^:：\n;]{1,30}?)\s*[:：]\s*(.{0,200}?)\s*$", re.DOTALL)
MAX_ITEMS = 12


def _items(text: str, separators: str) -> list[list[str]]:
    items = []
    for part in re.split(separators, text):
        found = _ITEM.match(part)
        if found and len(items) < MAX_ITEMS:
            value = found.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1].strip()
            items.append([found.group(1).strip(), value])
    return items


def css_meta(css: str) -> list[list[str]]:
    """[[key, value], …] from the first @mcweb-css block or comment (in the first 8 KB), or []."""
    head = (css or "")[:8192]
    comment = COMMENT.search(head)
    # a block inside the old comment (or after it) is not the one to read first
    block = BLOCK.search(re.sub(r"/\*.*?\*/", lambda m: " " * len(m.group(0)), head, flags=re.DOTALL))
    if block and (comment is None or block.start() < comment.start()):
        return _items(block.group(1), r"[;\n]")
    if comment:
        return _items(comment.group(1), r"\n")
    return []


def meta_value(meta: list[list[str]], *keys: str) -> str:
    wanted = {k.casefold() for k in keys}
    return next((value for key, value in meta if key.casefold() in wanted), "")
