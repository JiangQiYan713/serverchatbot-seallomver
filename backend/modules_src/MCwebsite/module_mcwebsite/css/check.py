"""检查 CSS: what a stylesheet misses or gets wrong compared with this website.

* variables it sets that the website does not know (typos, or removed ones);
* ``var(--x)`` of variables that exist nowhere (without a fallback);
* class names and ids in selectors that the website never uses (typos, or
  elements that were renamed); the site's own stylesheets and scripts are
  scanned for the names they use (``known_names``);
* the website's variables it does not set (they keep the website's value);
  the ones added after the version in its @mcweb-css ``web:`` are listed apart;
* every ordinary declaration with its line, for the browser to check the
  property and value (``CSS.supports``) — the backend knows no property list.

Comments, strings and the @mcweb-css block are skipped; nesting, @media,
@supports, @layer and @container are followed; @keyframes and @font-face
blocks are not checked.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any, Iterable

from .builtin import ADDED, VARIABLES
from .meta import css_meta, meta_value

NAME = r"-?[_a-zA-Z][\w-]*"
_CLASS = re.compile(r"\.(" + NAME + r")")
_ID = re.compile(r"#(" + NAME + r")")
_VAR_USE = re.compile(r"var\(\s*(--[\w-]+)\s*(,)?")
_TOKEN = re.compile(r"-?[_a-zA-Z][\w-]*")
_SITE_VAR = re.compile(r"--[\w-]+")
NESTED_AT = ("@media", "@supports", "@layer", "@container", "@scope", "@document")
MAX_DECLARATIONS = 3000
MAX_ISSUES = 200


def version_key(version: str) -> tuple:
    """2.4.0-alpha.1 < 2.4.0-beta < 2.4.0-rc.2 < 2.4.0 < 2.4.1; () when there is no version."""
    match = re.match(r"\s*v?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.]+))?", version or "")
    if not match:
        return ()
    numbers = tuple(int(n) for n in match.group(1).split("."))
    numbers = numbers + (0,) * (3 - len(numbers))
    if not match.group(2):
        return numbers + ((9, 0),)
    label = match.group(2).lower()
    rank = 0 if label.startswith("alpha") else 1 if label.startswith("beta") else 2 if label.startswith("rc") else 0
    digits = re.findall(r"\d+", label)
    return numbers + ((rank, int(digits[0]) if digits else 0),)


def _blank(match: re.Match) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def _masked(css: str) -> str:
    """Comments and strings replaced by spaces (newlines kept): same length, same lines."""
    return re.sub(r"/\*.*?(?:\*/|$)|\"(?:\\.|[^\"\\\n])*\"?|'(?:\\.|[^'\\\n])*'?", _blank, css, flags=re.DOTALL)


def _without_comments(css: str) -> str:
    return re.sub(r"/\*.*?(?:\*/|$)", _blank, css, flags=re.DOTALL)


def parse(css: str) -> dict[str, Any]:
    """Selectors, variables set, var() uses and declarations, each with its line."""
    text = _without_comments(css)
    masked = _masked(css)
    result: dict[str, Any] = {"selectors": [], "sets": [], "uses": [], "declarations": [], "errors": []}
    stack: list[str] = []          # kinds: rule / group (nested rules) / skip
    start = 0
    line_starts = [0] + [i + 1 for i, ch in enumerate(masked) if ch == "\n"]

    def line_of(index: int) -> int:
        lo, hi = 0, len(line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if line_starts[mid] <= index:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    def declaration(begin: int, end: int) -> None:
        raw = masked[begin:end]
        if not raw.strip() or ":" not in raw:
            if raw.strip():
                result["errors"].append({"line": line_of(begin + len(raw) - len(raw.lstrip())),
                                         "text": f"看不懂“{text[begin:end].strip()[:60]}”（缺少冒号？）"})
            return
        colon = raw.index(":")
        offset = begin + len(raw) - len(raw.lstrip())
        prop = text[begin:begin + colon].strip()
        value = text[begin + colon + 1:end].strip()
        line = line_of(offset)
        for use in _VAR_USE.finditer(masked[begin + colon + 1:end]):
            result["uses"].append({"name": use.group(1), "line": line, "fallback": bool(use.group(2))})
        if prop.startswith("--"):
            result["sets"].append({"name": prop, "line": line})
        elif len(result["declarations"]) < MAX_DECLARATIONS:
            result["declarations"].append([line, prop.lower(), value])

    for index, ch in enumerate(masked):
        kind = stack[-1] if stack else "group"
        if ch == "{":
            prelude = masked[start:index].strip()
            if kind == "skip":
                stack.append("skip")
            elif prelude.startswith("@"):
                word = prelude.split(None, 1)[0].lower()
                stack.append("group" if word in NESTED_AT else "skip")
            else:
                stack.append("rule")
                result["selectors"].append({"text": text[start:index].strip(), "masked": prelude,
                                            "line": line_of(start + len(masked[start:index]) - len(masked[start:index].lstrip()))})
            start = index + 1
        elif ch == "}":
            if not stack:
                result["errors"].append({"line": line_of(index), "text": "多了一个 }"})
            else:
                if kind == "rule":
                    declaration(start, index)
                stack.pop()
            start = index + 1
        elif ch == ";":
            if kind == "rule":
                declaration(start, index)
            start = index + 1
    if stack:
        result["errors"].append({"line": line_of(len(masked)), "text": f"缺少 {len(stack)} 个 }}"})
    return result


class SiteNames:
    """The names the website's own files use: ``names`` (anything that may be a class or an
    id), ``styled`` (classes and ids its stylesheets style: preferred for suggestions) and
    ``variables``."""

    def __init__(self) -> None:
        self.names: set[str] = set()
        self.styled: set[str] = set()
        self.variables: set[str] = set()


def known_names(files: Iterable[Path]) -> SiteNames:
    site = SiteNames()
    names, variables = site.names, site.variables
    for path in files:
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        variables.update(_SITE_VAR.findall(source))
        if path.suffix == ".css":
            masked = _masked(source)
            site.styled.update(_CLASS.findall(masked))
            site.styled.update(_ID.findall(masked))
        else:        # scripts and HTML: every word in a string may be a class name or an id
            for literal in re.findall(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`[^`]*`", source):
                names.update(_TOKEN.findall(re.sub(r"\$\{[^}]*\}", " ", literal)))
    names.update(site.styled)
    return site


def site_files(roots: Iterable[Path]) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        if root and root.is_dir():
            files += [p for p in sorted(root.rglob("*")) if p.suffix in (".css", ".js", ".html") and p.is_file()
                      and "vendor" not in p.parts and p.name != "css-demo.css"]
    return files


def _suggest(name: str, choices: Iterable[str]) -> str:
    found = difflib.get_close_matches(name, list(choices), n=1, cutoff=0.75)
    return found[0] if found else ""


def check_css(css: str, site_version: str, site: SiteNames) -> dict[str, Any]:
    meta = css_meta(css)
    declared = meta_value(meta, "web")
    parsed = parse(css)
    theme_variables = {v[1] for v in VARIABLES}
    known_variables = theme_variables | site.variables
    names = site.names
    own_sets = {s["name"] for s in parsed["sets"]}
    own_uses = {u["name"] for u in parsed["uses"]}

    unknown_variables, seen = [], set()
    for item in parsed["sets"]:
        name = item["name"]
        if name in known_variables or name in own_uses or name in seen:
            continue                 # the author's own helper variables are used with var()
        seen.add(name)
        unknown_variables.append({"name": name, "line": item["line"], "suggest": _suggest(name, theme_variables)})

    missing_references, seen = [], set()
    for item in parsed["uses"]:
        name = item["name"]
        if item["fallback"] or name in known_variables or name in own_sets or name in seen:
            continue
        seen.add(name)
        missing_references.append({"name": name, "line": item["line"], "suggest": _suggest(name, known_variables)})

    unknown_classes, unknown_ids, seen = [], [], set()
    for selector in parsed["selectors"]:
        for pattern, bucket, mark in ((_CLASS, unknown_classes, "."), (_ID, unknown_ids, "#")):
            for found in pattern.finditer(selector["masked"]):
                name = found.group(1)
                if name in names or (mark, name) in seen:
                    continue
                seen.add((mark, name))
                bucket.append({"name": mark + name, "line": selector["line"],
                               "suggest": (mark + s) if (s := _suggest(name, site.styled) or _suggest(name, names)) else ""})

    declared_key, site_key = version_key(declared), version_key(site_version)
    added_after = {name for version, added in ADDED.items()
                   if not declared_key or version_key(version) > declared_key for name in added}
    themed = bool(own_sets & theme_variables)
    unset = [{"name": name, "group": group, "note": note, "new": name in added_after and bool(declared_key)}
             for group, name, _light, _dark, note in VARIABLES if name not in own_sets] if themed else []
    issues = len(unknown_variables) + len(missing_references) + len(unknown_classes) + len(unknown_ids) + len(parsed["errors"])
    return {
        "meta": meta, "declaredWeb": declared, "siteWeb": site_version,
        "outdated": bool(declared_key and site_key and declared_key < site_key),
        "newer": bool(declared_key and site_key and declared_key > site_key),
        "themed": themed, "unset": unset, "newUnset": [u["name"] for u in unset if u["new"]],
        "unknownVariables": unknown_variables[:MAX_ISSUES], "missingReferences": missing_references[:MAX_ISSUES],
        "unknownClasses": unknown_classes[:MAX_ISSUES], "unknownIds": unknown_ids[:MAX_ISSUES],
        "errors": parsed["errors"][:MAX_ISSUES], "issues": issues,
        "declarations": parsed["declarations"],
    }
