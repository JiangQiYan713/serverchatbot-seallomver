"""The three built-in appearances of the public CSS library (跟随系统 / 浅色 / 深色).

They replace the theme choice that used to sit in 网页风格设计: a player loads
one into a slot of their own CSS and may change it there. The selector
``:root[data-theme]`` is as specific as the stylesheet's own dark-mode rule,
and the player's CSS comes later, so these always win over style.css.
"""
from __future__ import annotations

_LIGHT = """  --bg: #f4f5f7; --card: #ffffff; --text: #1d2129; --muted: #6b7280; --border: #e3e5e8;
  --accent: #3b82f6; --accent-text: #ffffff;
  /* 编辑区配色 */
  --code-comment: #008000; --code-selector: #0000ff; --code-tag: #800000; --code-pseudo: #8000ff;
  --code-property: #b5651d; --code-value: #0451a5; --code-number: #ff4500; --code-color: #c71585;
  --code-string: #808080; --code-atrule: #af00db; --code-variable: #267f99; --code-important: #dc2626;
  color-scheme: light;"""

_DARK = """  --bg: #111317; --card: #1b1e24; --text: #e6e8eb; --muted: #9aa1ab; --border: #2b3038;
  --accent: #3b82f6; --accent-text: #ffffff;
  /* 编辑区配色 */
  --code-comment: #6a9955; --code-selector: #d7ba7d; --code-tag: #569cd6; --code-pseudo: #c586c0;
  --code-property: #9cdcfe; --code-value: #ce9178; --code-number: #b5cea8; --code-color: #f48fb1;
  --code-string: #ce9178; --code-atrule: #c586c0; --code-variable: #4fc1ff; --code-important: #f87171;
  color-scheme: dark;"""

BUILTINS: dict[str, dict[str, str]] = {
    "auto": {
        "name": "跟随系统", "category": "other",
        "description": "网页默认的外观：系统是深色时用深色，否则用浅色",
        "css": "/* 跟随系统：系统设置为深色模式时用深色，否则用浅色（网页默认外观） */\n"
               f":root[data-theme] {{\n{_LIGHT}\n}}\n"
               f"@media (prefers-color-scheme: dark) {{\n  :root[data-theme] {{\n{_DARK.replace(chr(10), chr(10) + '  ')}\n  }}\n}}\n",
    },
    "light": {
        "name": "浅色", "category": "light", "description": "总是浅色，不管系统设置",
        "css": f"/* 浅色：总是浅色，不管系统设置 */\n:root[data-theme] {{\n{_LIGHT}\n}}\n",
    },
    "dark": {
        "name": "深色", "category": "dark", "description": "总是深色，不管系统设置",
        "css": f"/* 深色：总是深色，不管系统设置 */\n:root[data-theme] {{\n{_DARK}\n}}\n",
    },
}
