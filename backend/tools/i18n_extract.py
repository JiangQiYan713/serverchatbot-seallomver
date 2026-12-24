"""Collects every Chinese text the website can show, for the lang/ files.

    python tools/i18n_extract.py [--check]

The website's own language is Chinese (zh-CN); a lang file maps those texts
to another language. Texts with values in them are patterns: ``共 {0} 条``
(``${…}`` in JavaScript template strings, ``{…}`` in Python f-strings).

Scanned: the front-end JavaScript / HTML of module_MCwebsite and the
``web/`` folders of the other modules, and the Python of those modules
(string constants that reach the browser: error messages, labels; log
messages and docstrings are left out). Prints the catalogue as JSON
(``{"strings": [...]}``); with ``--check`` lists the texts missing from
lang/en.json instead.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
MODULES = BACKEND / "modules_src"
LANG = BACKEND / "lang"
CJK = re.compile(r"[㐀-鿿＀-￯　-〿]")
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
SKIP_FILES = {"i18n.js"}


def _clean(text: str) -> str:
    return text.strip()


# ------------------------------------------------------------ JavaScript

def _template_to_pattern(body: str) -> str:
    """`共 ${n} 条` → 共 {0} 条 (balanced braces inside ${…})."""
    out, number = [], 0
    i = 0
    while i < len(body):
        if body.startswith("${", i):
            depth, j = 1, i + 2
            while j < len(body) and depth:
                depth += {"{": 1, "}": -1}.get(body[j], 0)
                j += 1
            out.append("{" + str(number) + "}")
            number += 1
            i = j
            continue
        out.append(body[i])
        i += 1
    return "".join(out)


_JS_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|\$\{(?:[^{}]|\{[^{}]*\})*\}|[^`\\])*`""",
                       re.DOTALL)


def js_strings(text: str) -> set[str]:
    found = set()
    for match in _JS_TOKEN.finditer(text):
        token = match.group(0)
        if token.startswith(("//", "/*")):
            continue
        quote, body = token[0], token[1:-1]
        if quote == "`":
            # strings inside ${ … } of a template are separate literals
            for inner in re.finditer(r"\$\{((?:[^{}]|\{[^{}]*\})*)\}", body):
                found |= js_strings(inner.group(1))
            body = _template_to_pattern(body)
        body = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), body)
        for part in body.split("\n"):
            part = _clean(part)
            if part and CJK.search(part):
                found.add(part)
    return found


def html_strings(text: str) -> set[str]:
    found = set()
    for match in re.finditer(r">([^<>]+)<|(?:title|placeholder|aria-label|content)=\"([^\"]+)\"", text):
        value = _clean(match.group(1) or match.group(2) or "")
        if value and CJK.search(value) and not value.startswith("<!--"):
            found.add(value)
    return found


# ------------------------------------------------------------ Python

def _fstring(node: ast.JoinedStr) -> str:
    out, number = [], 0
    for part in node.values:
        if isinstance(part, ast.Constant):
            out.append(str(part.value))
        else:
            out.append("{" + str(number) + "}")
            number += 1
    return "".join(out)


def py_strings(text: str) -> set[str]:
    tree = ast.parse(text)
    skip: set[int] = set()
    for node in ast.walk(tree):
        # docstrings
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skip.add(id(first.value))
        # log messages and console output
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS:
            for sub in ast.walk(node):
                skip.add(id(sub))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            for sub in ast.walk(node):
                skip.add(id(sub))
    found = set()
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.JoinedStr):
            for sub in ast.walk(node):
                skip.add(id(sub))
            value = _fstring(node)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
        else:
            continue
        for part in value.split("\n"):
            part = _clean(part)
            if part and CJK.search(part) and len(part) <= 300:
                found.add(part)
    return found


def collect() -> list[str]:
    strings: set[str] = set()
    web_roots = [MODULES / "MCwebsite" / "module_mcwebsite" / "web"] + sorted(MODULES.glob("*/module_*/web"))
    for root in dict.fromkeys(web_roots):
        for path in root.rglob("*"):
            if path.name in SKIP_FILES or not path.is_file():
                continue
            if path.suffix == ".js":
                strings |= js_strings(path.read_text(encoding="utf-8"))
            elif path.suffix == ".html":
                strings |= html_strings(path.read_text(encoding="utf-8"))
    for package in ("MCwebsite/module_mcwebsite", "jcoin/module_jcoin", "social/module_social",
                    # 2.12.0-beta.1: split out of module_MCwebsite
                    "perf/module_perf", "plugins/module_plugins", "export/module_export", "birthday/module_birthday",
                    "LANlink/module_lanlink"):
        for path in (MODULES / package).rglob("*.py"):
            strings |= py_strings(path.read_text(encoding="utf-8"))
    return sorted(strings)


def main() -> int:
    strings = collect()
    if "--check" in sys.argv:
        english = json.loads((LANG / "en.json").read_text(encoding="utf-8")).get("strings", {})
        missing = [s for s in strings if s not in english]
        print(json.dumps(missing, ensure_ascii=False, indent=1))
        print(f"{len(missing)} / {len(strings)} missing", file=sys.stderr)
        return 0
    print(json.dumps({"strings": strings}, ensure_ascii=False, indent=1))
    print(f"{len(strings)} texts", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
