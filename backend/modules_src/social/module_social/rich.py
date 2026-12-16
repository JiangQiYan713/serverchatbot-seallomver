"""Message text: the allow-listed HTML subset (b i u del code br and coloured
spans, the same as the Matrix bridge uses), plain text, and exports."""
from __future__ import annotations

import html
import re
import time
from typing import Any

from app.matrix.formatting import sanitize_html

_TAG = re.compile(r"<[^>]+>")
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_COLOR_SPAN = re.compile(r'<span data-mx-color="(#[0-9A-F]{6})">')


class TextError(ValueError):
    pass


def to_plain(value: str) -> str:
    return html.unescape(_TAG.sub("", _BR.sub("\n", value)))


def from_plain(text: str) -> str:
    return html.escape(text, quote=False).replace("\n", "<br>")


def clean(raw: Any, max_chars: int, *, is_html: bool = True) -> tuple[str, str]:
    """(safe HTML, plain text) of what a player typed; TextError when empty / too long."""
    if not isinstance(raw, str):
        raise TextError("消息格式错误")
    if len(raw) > max_chars * 20:
        raise TextError(f"消息不能超过 {max_chars} 个字")
    safe = sanitize_html(raw) if is_html else from_plain(raw)
    safe = re.sub(r"(<br>)+$", "", safe.strip())
    plain = to_plain(safe).strip()
    if not plain:
        raise TextError("消息不能为空")
    if len(plain) > max_chars:
        raise TextError(f"消息不能超过 {max_chars} 个字")
    return safe, plain


def plugin_line(payload: dict[str, Any]) -> tuple[str, str]:
    """(safe HTML, plain) of a chat line a plugin sent (with the server's format)."""
    plain = str(payload.get("line") or payload.get("text") or "")[:4000]
    raw = payload.get("html")
    text = str(payload.get("text") or "")[:4000]
    if not (isinstance(raw, str) and raw.strip()) and text and plain == f"{payload.get('player', '')}: {text}":
        plain = text   # proxy edition 2.6.0–2.7.2 put the name in front; the bubble already shows it
    safe = sanitize_html(raw) if isinstance(raw, str) and raw.strip() and len(raw) <= 16384 else from_plain(plain)
    return safe, plain


# ------------------------------------------------------------ exports

def _stamp(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at))


def _who(message: dict[str, Any]) -> str:
    if message["kind"] == "game":
        return f"[{message.get('server_name') or message['server']}] {message['sender_name']}"
    if message["kind"] == "system":
        return "系统"
    return message["sender_name"] + (f"（游戏内 · {message.get('server_name') or message['server']}）"
                                      if message["server"] else "")


def _text_of(message: dict[str, Any]) -> str:
    if message["deleted"]:
        return "（此消息已被发送者删除）"
    if message["kind"] == "redpacket":
        return f"[红包] {message['plain']}"
    text = message["plain"]
    if message["hidden"]:
        text += "（已被协管隐藏，仅协管和发送者可见）"
    if message["edited"]:
        text += "（已编辑）"
    return text


def export_txt(title: str, messages: list[dict[str, Any]]) -> str:
    lines = [title, f"导出时间：{_stamp(time.time())}，共 {len(messages)} 条消息", ""]
    for message in messages:
        lines.append(f"[{_stamp(message['created'])}] {_who(message)}：{_text_of(message)}")
    return "\n".join(lines) + "\n"


def export_html(title: str, messages: list[dict[str, Any]], me: str) -> str:
    rows = []
    for message in messages:
        body = from_plain(_text_of(message)) if message["deleted"] or message["kind"] == "redpacket" else \
            _COLOR_SPAN.sub(r'<span style="color:\1">', message["html"])
        if not message["deleted"] and message["kind"] != "redpacket":
            notes = ("（已被协管隐藏）" if message["hidden"] else "") + ("（已编辑）" if message["edited"] else "")
            body += f'<span class="note">{html.escape(notes)}</span>' if notes else ""
        side = ("mine" if message["sender"] == me.casefold() else "other") + (" game" if message["kind"] == "game" else "")
        rows.append(f'<div class="msg {side}"><div class="meta">{html.escape(_who(message))} · '
                    f'{_stamp(message["created"])}</div><div class="bubble">{body}</div></div>')
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
body {{ font: 14px/1.5 system-ui, sans-serif; max-width: 860px; margin: 24px auto; padding: 0 12px; background: #f4f5f7; color: #1d2330; }}
h1 {{ font-size: 18px; }} .muted {{ color: #6b7280; }}
.msg {{ display: flex; flex-direction: column; margin: 8px 0; align-items: flex-start; }}
.msg.mine {{ align-items: flex-end; }}
.meta {{ font-size: 12px; color: #6b7280; }}
.bubble {{ background: #fff; border: 1px solid #dde1e7; border-radius: 12px; padding: 6px 10px; max-width: 75%; overflow-wrap: anywhere; }}
.msg.mine .bubble {{ background: #dbeafe; border-color: #bfdbfe; }}
.msg.game .bubble {{ background: #eef2f6; border-style: dashed; }}
.msg.game .meta {{ color: #9ca3af; }}
.note {{ color: #6b7280; font-size: 12px; }}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p class="muted">导出时间：{_stamp(time.time())}，共 {len(messages)} 条消息</p>
{''.join(rows)}
</body></html>
"""
