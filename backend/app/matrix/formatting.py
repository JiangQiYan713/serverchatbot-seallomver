"""Rich-text bridge between Minecraft styles and Matrix HTML.

Both directions use one small, allow-listed HTML subset:
``b i u del code br font span`` with ``data-mx-color``/``color`` (#RRGGBB) and
``data-mx-spoiler``. Anything else is dropped while its text is kept, so
neither a plugin nor a Matrix user can smuggle arbitrary markup through.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import unquote

_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_MATRIX_TO_USER = re.compile(r"https://matrix\.to/#/(@[^/?#\s]+)")

# Synonyms are normalised so the plugin only has to understand one spelling.
_TAG_ALIASES = {
    "b": "b", "strong": "b",
    "i": "i", "em": "i",
    "u": "u", "ins": "u",
    "del": "del", "s": "del", "strike": "del",
    "code": "code",
    "font": "font", "span": "span",
}
_VOID = {"br"}
_BLOCK_BREAKS = {"p", "div", "li", "blockquote", "pre", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
_SKIP_CONTENT = {"mx-reply", "script", "style"}


class _Sanitizer(HTMLParser):
    def __init__(self, mention_names: dict[str, str] | None):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[tuple[str, str | None]] = []
        self.skip_depth = 0
        self.mention_names = mention_names or {}
        self.link_stack: list[str | None] = []
        self.pending_break = False

    def _text(self, text: str) -> None:
        if self.pending_break and self.out:
            self.out.append("<br>")
        self.pending_break = False
        self.out.append(html.escape(text, quote=False))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skip_depth or tag in _SKIP_CONTENT:
            if tag not in _VOID:
                self.skip_depth += 1
            return
        if tag == "br":
            self.out.append("<br>")
            self.pending_break = False
            return
        if tag in _BLOCK_BREAKS:
            self.pending_break = True
        if tag == "a":
            href = dict(attrs).get("href") or ""
            match = _MATRIX_TO_USER.match(href)
            name = self.mention_names.get(unquote(match.group(1))) if match else None
            self.link_stack.append(name)
            if name:
                self._text("@" + name)
            return
        canonical = _TAG_ALIASES.get(tag)
        if canonical is None:
            return
        opening, closing = canonical, canonical
        if canonical in {"font", "span"}:
            attributes = dict(attrs)
            color = attributes.get("data-mx-color") or attributes.get("color") or ""
            parts = []
            if _COLOR.fullmatch(color):
                parts.append(f'data-mx-color="{color.upper()}"')
            if canonical == "span" and "data-mx-spoiler" in attributes:
                parts.append("data-mx-spoiler")
            if parts:
                opening, closing = "span " + " ".join(parts), "span"
            else:
                opening = closing = None
        if opening is not None:
            if self.pending_break and self.out:
                self.out.append("<br>")
            self.pending_break = False
            self.out.append(f"<{opening}>")
        # Stack entries: (source tag, closing tag or None when nothing was emitted).
        self.stack.append((canonical, closing))

    def handle_endtag(self, tag: str) -> None:
        if self.skip_depth:
            if tag not in _VOID:
                self.skip_depth -= 1
            return
        if tag in _BLOCK_BREAKS:
            self.pending_break = True
            return
        if tag == "a":
            if self.link_stack:
                self.link_stack.pop()
            return
        canonical = _TAG_ALIASES.get(tag)
        if canonical is None or all(source != canonical for source, _ in self.stack):
            return  # stray closing tag
        while self.stack:
            source, closing = self.stack.pop()
            if closing:
                self.out.append(f"</{closing}>")
            if source == canonical:
                break

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.link_stack and self.link_stack[-1]:
            return  # mention text already replaced by the player name
        if data:
            self._text(data)

    def result(self) -> str:
        while self.stack:
            _, closing = self.stack.pop()
            if closing:
                self.out.append(f"</{closing}>")
        return "".join(self.out)


def sanitize_html(value: str, mention_names: dict[str, str] | None = None) -> str:
    parser = _Sanitizer(mention_names)
    parser.feed(value)
    parser.close()
    return parser.result()


def has_markup(value: str) -> bool:
    return "<" in value


def plugin_html(payload: dict[str, object]) -> str | None:
    """Sanitised ``message.html`` from a plugin event, if present."""
    message = payload.get("message")
    if not isinstance(message, dict):
        return None
    raw = message.get("html")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 16_384:
        return None
    cleaned = sanitize_html(raw)
    return cleaned if cleaned.strip() else None


def plugin_layout(payload: dict[str, object]) -> tuple[str, str | None] | None:
    """``message.layout`` from a plugin event (message-format): the whole line
    as (plain/Markdown fallback, sanitised HTML or None), or None if absent."""
    message = payload.get("message")
    layout = message.get("layout") if isinstance(message, dict) else None
    if not isinstance(layout, dict):
        return None
    plain = layout.get("plain")
    if not isinstance(plain, str) or not plain.strip() or len(plain) > 8_192:
        return None
    raw = layout.get("html")
    cleaned = None
    if isinstance(raw, str) and raw.strip() and len(raw) <= 16_384:
        cleaned = sanitize_html(raw) or None
    return plain, cleaned


def matrix_event_html(event: object, mention_names: dict[str, str]) -> str | None:
    """Sanitised formatted_body of a Matrix event, only when it carries styling."""
    source = getattr(event, "source", {})
    content = source.get("content", {}) if isinstance(source, dict) else {}
    if not isinstance(content, dict) or content.get("format") != "org.matrix.custom.html":
        return None
    raw = content.get("formatted_body")
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 16_384:
        return None
    cleaned = sanitize_html(raw, mention_names)
    return cleaned if has_markup(cleaned) else None
