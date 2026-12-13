"""Writes the appearance variables into style.css and social.css from one list.

    python tools/theme_css.py           rewrite the variable blocks
    python tools/theme_css.py --check   exit 1 when a stylesheet differs from the list

The list is ``VARIABLES`` in module_mcwebsite/css/builtin.py (light value, dark
value, explanation); the built-in looks of the CSS library and the example CSS
are made from it too. To add or change a variable: edit VARIABLES, run this
tool, then use the variable in the stylesheets. Each stylesheet keeps its
blocks between the two marker comments below.
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(BACKEND / "modules_src" / "MCwebsite"), str(BACKEND)]

from module_mcwebsite.css.builtin import VARIABLES  # noqa: E402

BEGIN = "/* ==== 变量开始（由 css/builtin.py 的 VARIABLES 生成，测试会检查两边一致；改默认外观时请两边一起改） ==== */"
END = "/* ==== 变量结束 ==== */"
STYLE = BACKEND / "modules_src" / "MCwebsite" / "module_mcwebsite" / "web" / "assets" / "style.css"
SOCIAL = BACKEND / "modules_src" / "social" / "module_social" / "web" / "social.css"


def _block(selector: str, names: set[str], dark: bool, indent: str = "  ", scheme: bool = True) -> str:
    """One rule with the variables ``names``: light values with their explanation, or the
    dark values (only those that differ from light)."""
    lines, group = [], ""
    for section, name, light, dark_value, note in VARIABLES:
        if name not in names or (dark and dark_value is None):
            continue
        if section != group:
            group = section
            lines.append(f"{indent}/* {section} */")
        lines.append(f"{indent}{name}: {dark_value if dark else light};" + ("" if dark else f"  /* {note} */"))
    if scheme:
        lines.append(f"{indent}color-scheme: {'dark' if dark else 'light'};")
    outer = indent[:-2]
    return f"{outer}{selector} {{\n" + "\n".join(lines) + f"\n{outer}}}"


def variables_css(names: set[str], scheme: bool) -> str:
    """:root (light), the dark values when following a dark system, and when always dark."""
    return "\n".join([
        _block(":root", names, False, scheme=scheme),
        "@media (prefers-color-scheme: dark) {",
        _block(':root[data-theme="auto"]', names, True, "    ", scheme=scheme),
        "}",
        _block(':root[data-theme="dark"]', names, True, scheme=scheme),
    ])


def targets() -> list[tuple[Path, str]]:
    social = {name for _, name, *_ in VARIABLES if name.startswith("--social-")}
    website = {name for _, name, *_ in VARIABLES} - social
    return [(STYLE, variables_css(website, True)), (SOCIAL, variables_css(social, False))]


def rewrite(text: str, block: str) -> str:
    lines = text.split("\n")
    start, end = lines.index(BEGIN), lines.index(END)
    return "\n".join(lines[:start + 1] + [block] + lines[end:])


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for path, block in targets():
        text = path.read_text(encoding="utf-8")
        new = rewrite(text, block)
        if new != text:
            stale.append(path)
            if not check:
                path.write_text(new, encoding="utf-8")
    for path in stale:
        print(("过期：" if check else "已更新：") + str(path.relative_to(BACKEND)))
    return 1 if check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
