"""The three built-in appearances of the public CSS library (跟随系统 / 浅色 / 深色).

They replace the theme choice that used to sit in 网页风格设计: a player loads
one into a slot of their own CSS and may change it there. The selector
``:root[data-theme]`` is as specific as the stylesheet's own dark-mode rule,
and the player's CSS comes later, so these always win over style.css.

``VARIABLES`` is the one list of every appearance variable of the website and
of module_social, with its light and dark value and a short explanation; the
built-in looks are generated from it (tests check that it covers every
variable the stylesheets declare). Raise ``REVISION`` when the looks change:
slots loaded from an older revision are offered the update.
"""
from __future__ import annotations

import re
from pathlib import Path

REVISION = 4
UPDATED = 1798243200   # 2026-12-26, when revision 4 was written (shown with the update offer)

# (group, variable, light, dark, explanation); dark None = same as light.
# A dark value is either one of the base colours (--bg --card --text --muted --border, the
# --code-* ones), mixed from them, or right on light pages too: style.css applies the dark
# values when the system is dark, also under a player's own CSS that only sets the base
# colours (e.g. a copy of the first built-in looks), which must not get dark input boxes.
VARIABLES: list[tuple[str, str, str, str | None, str]] = [
    ("基础颜色", "--bg", "#f3f4f6", "#0e1116", "页面背景"),
    ("基础颜色", "--card", "#ffffff", "#181b21", "组件卡片、弹窗背景"),
    ("基础颜色", "--text", "#1f2328", "#e6e8eb", "文字"),
    ("基础颜色", "--muted", "#5f6773", "#9ba3ae", "次要文字（说明、时间等）"),
    ("基础颜色", "--border", "#e2e5e9", "#2b3039", "边框、分隔线"),
    ("基础颜色", "--accent", "#2563eb", "#2f6fe0", "主题色：按钮、选中的标签"),
    ("基础颜色", "--accent-text", "#ffffff", None, "主题色上面的文字（按钮文字）"),
    ("基础颜色", "--link", "var(--accent)", "#7aa9ff", "链接"),
    ("基础颜色", "--danger", "#dc2626", "#e5484d", "删除、错误"),
    ("基础颜色", "--danger-text", "#ffffff", None, "红色按钮上的文字"),
    ("基础颜色", "--ok", "#15803d", "#3fb950", "成功、在线"),
    ("基础颜色", "--warn", "#b45309", "#e3a008", "警告、待审核"),
    ("页面元素", "--topbar-bg", "color-mix(in srgb, var(--card) 85%, transparent)", None, "顶栏背景"),
    ("页面元素", "--input-bg", "var(--card)", "color-mix(in srgb, var(--card) 60%, var(--bg))", "输入框背景"),
    ("页面元素", "--input-text", "var(--text)", None, "输入框文字"),
    ("页面元素", "--input-border", "var(--border)", "color-mix(in srgb, var(--border) 85%, var(--text))", "输入框边框"),
    ("页面元素", "--inline-code-bg", "var(--bg)", None, "文字里的 `代码` 底色"),
    ("页面元素", "--card-shadow", "0 1px 2px rgb(16 24 40 / .04), 0 1px 3px rgb(16 24 40 / .06)", "0 1px 2px rgb(0 0 0 / .4)", "组件卡片的阴影，例如 0 2px 8px rgb(0 0 0 / .08)"),
    ("页面元素", "--popup-shadow", "0 12px 32px rgb(16 24 40 / .16)", "0 12px 32px rgb(0 0 0 / .55)", "弹出菜单、浮层的阴影"),
    ("页面元素", "--backdrop", "rgb(0 0 0 / .4)", "rgb(0 0 0 / .6)", "弹窗后面的遮罩"),
    ("页面元素", "--design-shade", "rgb(110 118 128 / .45)", "rgb(20 22 26 / .55)", "组件箱编辑时组件上的灰色蒙版"),
    ("页面元素", "--grid-line", "rgb(37 99 235 / .22)", "rgb(122 169 255 / .28)", "组件箱的网格线"),
    ("形状与字体", "--radius", "12px", None, "卡片和弹窗的圆角"),
    ("形状与字体", "--button-radius", "8px", None, "按钮圆角"),
    ("形状与字体", "--input-radius", "8px", None, "输入框圆角"),
    ("形状与字体", "--gap", "16px", None, "大块之间的间距"),
    ("形状与字体", "--cell-gap", "6px", None, "组件与网格线之间的间隙（组件箱里可以关掉）"),
    ("形状与字体", "--font", 'system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif', None, "字体"),
    ("皮肤与背包", "--skin-bg", "#2b3038", "#0c0e11", "3D 皮肤预览的背景（皮肤组件里还能单独设置）"),
    ("皮肤与背包", "--inv-panel", "#c6c6c6", None, "背包底色（游戏界面的灰色）"),
    ("皮肤与背包", "--inv-slot", "#8b8b8b", None, "物品格"),
    ("皮肤与背包", "--inv-slot-shadow", "#373737", None, "物品格左上的暗边"),
    ("皮肤与背包", "--inv-slot-light", "#ffffff", None, "物品格右下的亮边、选中框"),
    ("皮肤与背包", "--inv-count", "#ffffff", None, "物品数量"),
    ("皮肤与背包", "--inv-text", "#222222", None, "没有材质时格子里的文字"),
    ("皮肤与背包", "--tooltip-bg", "rgb(16 0 16 / .94)", None, "物品悬停说明的背景"),
    ("皮肤与背包", "--tooltip-border", "#2a0a5e", None, "物品悬停说明的边框"),
    ("皮肤与背包", "--tooltip-text", "#ffffff", None, "物品悬停说明的文字"),
    ("排行榜与生日", "--gold", "#f5c542", None, "排行榜第 1 名"),
    ("排行榜与生日", "--silver", "#c9ced6", None, "第 2 名"),
    ("排行榜与生日", "--bronze", "#d79a63", None, "第 3 名"),
    ("排行榜与生日", "--medal-text", "#222222", None, "名次圆点上的数字"),
    ("排行榜与生日", "--birthday", "#f5c542", "#d4a72c", "生日当天的高亮"),
    ("排行榜与生日", "--birthday-banner", "linear-gradient(90deg, #ff9a9e, #fad0c4, #fbc2eb, #a6c1ee)", None, "生日横幅"),
    ("排行榜与生日", "--birthday-banner-text", "#3b1f2b", None, "生日横幅的文字"),
    ("排行榜与生日", "--pin", "#b45309", "#fbbf24", "“置顶”标记的文字"),
    ("排行榜与生日", "--pin-border", "#f59e0b", "#d97706", "“置顶”标记的边框"),
    ("图表", "--chart-1", "#2563eb", "#60a5fa", "图表第 1 条曲线（服务器性能历史等）"),
    ("图表", "--chart-2", "#f97316", "#fb923c", "第 2 条曲线"),
    ("图表", "--chart-3", "#16a34a", "#4ade80", "第 3 条曲线"),
    ("图表", "--chart-4", "#a855f7", "#c084fc", "第 4 条曲线"),
    ("图表", "--chart-grid", "color-mix(in srgb, var(--border) 70%, transparent)", None, "图表的网格线"),
    ("图表", "--chart-bg", "transparent", None, "图表背景"),
    ("图表", "--progress-fill", "var(--accent)", None, "运算进度条（多服运算排行榜）"),
    ("CSS 编辑区", "--code-bg", "var(--card)", None, "编辑区背景"),
    ("CSS 编辑区", "--code-text", "var(--text)", None, "编辑区文字"),
    ("CSS 编辑区", "--code-gutter-bg", "var(--bg)", None, "行号栏背景"),
    ("CSS 编辑区", "--code-gutter-text", "var(--muted)", None, "行号"),
    ("CSS 编辑区", "--code-font", 'ui-monospace, "Cascadia Mono", Consolas, "Courier New", monospace', None, "编辑区字体"),
    ("CSS 编辑区", "--code-comment", "#008000", "#6a9955", "注释"),
    ("CSS 编辑区", "--code-selector", "#0000ff", "#d7ba7d", ".类名 #id"),
    ("CSS 编辑区", "--code-tag", "#800000", "#569cd6", "元素名 body、button"),
    ("CSS 编辑区", "--code-pseudo", "#8000ff", "#c586c0", ":hover ::before"),
    ("CSS 编辑区", "--code-property", "#b5651d", "#9cdcfe", "属性名 color"),
    ("CSS 编辑区", "--code-value", "#0451a5", "#ce9178", "值 auto、solid"),
    ("CSS 编辑区", "--code-number", "#ff4500", "#b5cea8", "数字和单位 12px"),
    ("CSS 编辑区", "--code-color", "#c71585", "#f48fb1", "颜色 #fff"),
    ("CSS 编辑区", "--code-string", "#808080", "#ce9178", "字符串"),
    ("CSS 编辑区", "--code-atrule", "#af00db", "#c586c0", "@media @keyframes"),
    ("CSS 编辑区", "--code-variable", "#267f99", "#4fc1ff", "--变量"),
    ("CSS 编辑区", "--code-important", "#dc2626", "#f87171", "!important"),
    ("CSS 编辑区", "--code-punct", "var(--muted)", None, "标点"),
    ("社交（module_social）", "--social-mine", "color-mix(in srgb, var(--accent) 18%, var(--card))",
     "color-mix(in srgb, var(--accent) 30%, var(--card))", "自己的气泡"),
    ("社交（module_social）", "--social-other", "var(--card)", "color-mix(in srgb, var(--card) 92%, var(--text))", "别人的气泡"),
    ("社交（module_social）", "--social-game", "color-mix(in srgb, var(--muted) 12%, var(--card))", None, "游戏里发的消息的气泡"),
    ("社交（module_social）", "--social-mine-text", "var(--text)", None, "自己气泡的文字"),
    ("社交（module_social）", "--social-other-text", "var(--text)", None, "别人气泡的文字"),
    ("社交（module_social）", "--social-web-name", "var(--accent)", "var(--link)", "网页消息的发言人名字"),
    ("社交（module_social）", "--social-game-name", "var(--muted)", None, "游戏里发的消息的发言人名字（灰色）"),
    ("社交（module_social）", "--social-radius", "14px", None, "气泡圆角"),
    ("社交（module_social）", "--social-danger", "var(--danger)", None, "拉黑按钮、“已隐藏”标记"),
    ("社交（module_social）", "--social-packet", "#e0473c", "#c93a30", "红包"),
    ("社交（module_social）", "--social-packet-done", "#c98b84", "#7a4f4a", "领完的红包"),
    ("社交（module_social）", "--social-packet-text", "#ffffff", None, "红包上的文字"),
    ("社交（module_social）", "--social-unread", "var(--danger)", None, "未读数的小圆点"),
    ("社交（module_social）", "--social-unread-text", "#ffffff", None, "未读数的文字"),
    ("社交（module_social）", "--social-toolbar-text", "var(--text)", None, "输入框上方的格式按钮和表情"),
    ("社交（module_social）", "--social-highlight", "color-mix(in srgb, var(--accent) 30%, transparent)", None,
     "“定位到原文”时消息的高亮"),
    ("社交（module_social）", "--social-pinned", "color-mix(in srgb, var(--accent) 7%, transparent)",
     "color-mix(in srgb, var(--accent) 14%, transparent)", "私信列表里置顶的对话"),
]

# Variables added in each website version (检查 CSS lists the ones newer than the
# version a CSS declares in @mcweb-css web:). Add a line when VARIABLES grows.
ADDED: dict[str, tuple[str, ...]] = {
    "2.4.0-alpha.1": (
        "--link", "--danger-text", "--warn", "--topbar-bg", "--input-bg", "--input-text", "--input-border",
        "--inline-code-bg", "--card-shadow", "--popup-shadow", "--backdrop", "--design-shade", "--button-radius",
        "--input-radius", "--skin-bg", "--inv-panel", "--inv-slot", "--inv-slot-shadow", "--inv-slot-light",
        "--inv-count", "--inv-text", "--tooltip-bg", "--tooltip-border", "--tooltip-text", "--gold", "--silver",
        "--bronze", "--medal-text", "--birthday", "--birthday-banner", "--birthday-banner-text", "--pin",
        "--pin-border", "--social-web-name", "--social-game-name", "--social-packet-text", "--social-unread",
        "--social-unread-text", "--social-toolbar-text"),
    "2.10.0": ("--chart-1", "--chart-2", "--chart-3", "--chart-4", "--chart-grid", "--chart-bg", "--progress-fill"),
}


def declarations(dark: bool, indent: str = "  ", comments: bool = False) -> str:
    """Every variable as ``--name: value;`` lines, grouped, for a light or dark look."""
    lines, group = [], ""
    for section, name, light, dark_value, note in VARIABLES:
        if section != group:
            group = section
            lines.append(f"{indent}/* {section} */")
        value = dark_value if dark and dark_value is not None else light
        lines.append(f"{indent}{name}: {value};" + (f"  /* {note} */" if comments else ""))
    lines.append(f"{indent}color-scheme: {'dark' if dark else 'light'};")
    return "\n".join(lines)


def _module_version() -> str:
    """This module's version (module.yml next to the package), for the looks' @mcweb-css web:."""
    try:
        text = (Path(__file__).resolve().parents[2] / "module.yml").read_text(encoding="utf-8")
    except OSError:
        return ""
    found = re.search(r"^version:\s*(\S+)", text, re.MULTILINE)
    return found.group(1) if found else ""


def _look(name: str, title: str, body: str) -> str:
    version = _module_version()
    return (f"/* {title}\n   内置外观（第 {REVISION} 版）：只设置了变量。复制到自己的槽位后可以随意修改；"
            f"示例 CSS 里有每个变量的说明。下面的 @mcweb-css 是版本信息，浏览器会跳过它。 */\n"
            f"@mcweb-css {{\n  名称: {name};\n  css-version: {REVISION};\n" + (f"  web: {version};\n" if version else "")
            + f"  作者: 网站内置;\n}}\n{body}")


BUILTINS: dict[str, dict[str, str]] = {
    "auto": {
        "name": "跟随系统", "category": "other",
        "description": "网页默认的外观：系统是深色时用深色，否则用浅色",
        "css": _look("跟随系统", "跟随系统：系统设置为深色模式时用深色，否则用浅色（网页默认外观）",
                     f":root[data-theme] {{\n{declarations(False)}\n}}\n"
                     f"@media (prefers-color-scheme: dark) {{\n  :root[data-theme] {{\n{declarations(True, '    ')}\n  }}\n}}\n"),
    },
    "light": {
        "name": "浅色", "category": "light", "description": "总是浅色，不管系统设置",
        "css": _look("浅色", "浅色：总是浅色，不管系统设置", f":root[data-theme] {{\n{declarations(False)}\n}}\n"),
    },
    "dark": {
        "name": "深色", "category": "dark", "description": "总是深色，不管系统设置",
        "css": _look("深色", "深色：总是深色，不管系统设置", f":root[data-theme] {{\n{declarations(True)}\n}}\n"),
    },
}


def builtin_entry(key: str) -> dict:
    """A built-in look in the shape of a public library entry (for the update offer of slots)."""
    look = BUILTINS[key]
    return {"css": look["css"], "name": look["name"], "approved": True, "revision": REVISION, "updated": UPDATED}
