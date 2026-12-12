"""The traceability header of a CSS file (可追溯信息): the author writes, at the top,

    /* @mcweb-css
       名称: 夜间主题
       css-version: 1.2.0
       web: 2.2.0-alpha.1
       modules: MCwebsite 2.2.0-alpha.1, social 1.1.0-alpha.1
       作者: Steve
       说明: 适配深色模式
    */

Every "key: value" line becomes one item; the 示例 CSS download starts with
such a header filled with the versions of this website. The header is shown
in 我的 CSS and in the public library.
"""
from __future__ import annotations

import re

HEADER = re.compile(r"/\*\s*@mcweb-css\b(.*?)\*/", re.DOTALL)
_LINE = re.compile(r"^\s*\*?\s*([^:：\n]{1,30}?)\s*[:：]\s*(.{1,200}?)\s*$")
MAX_ITEMS = 12


def css_meta(css: str) -> list[list[str]]:
    """[[key, value], …] from the first @mcweb-css comment (in its first 8 KB), or []."""
    match = HEADER.search((css or "")[:8192])
    if not match:
        return []
    items = []
    for line in match.group(1).splitlines():
        found = _LINE.match(line)
        if found and len(items) < MAX_ITEMS:
            items.append([found.group(1).strip(), found.group(2).strip()])
    return items
