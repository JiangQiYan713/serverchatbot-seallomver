"""Website languages: GET /api/lang (the list) and /api/lang/<code>.json.

The website is written in Chinese (zh-CN); every other language is a JSON
file in the backend's ``lang/`` folder (shipped with the shell)::

    {"_meta": {"name": "English", "fallback": ""},
     "strings": {"退出当前账号": "Log out", "共 {0} 条": "{0} in total", …}}

Keys are the Chinese texts; ``{0}``, ``{1}`` … stand for values. A text
missing from a file falls back to the file named in ``_meta.fallback`` (for
example ja → en), then to Chinese. ``DataAndConfig/lang/<code>.json`` (same
format, only the texts to change) overrides the shipped file and survives
shell updates. Everybody may switch the language, guests too.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, ApiError

BASE = "zh-CN"
_CODE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?")


def shipped_lang_dir() -> Path:
    import app
    return Path(app.__file__).resolve().parent.parent / "lang"


class LanguageRoutes:
    def _lang_dirs(self) -> list[Path]:
        dirs = [shipped_lang_dir()]
        override = getattr(self, "lang_override_dir", None)
        if override is not None:
            dirs.append(override)
        return dirs

    def _lang_file(self, code: str) -> dict[str, Any]:
        """The merged file of one language (shipped, then the DataAndConfig override)."""
        cache = self.__dict__.setdefault("_lang_cache", {})
        files = [d / f"{code}.json" for d in self._lang_dirs()]
        stamp = tuple(f.stat().st_mtime if f.is_file() else 0 for f in files)
        if code in cache and cache[code][0] == stamp:
            return cache[code][1]
        merged: dict[str, Any] = {"_meta": {}, "strings": {}}
        for path in files:
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                LOGGER.warning("语言文件 %s 无法读取：%s", path, error)
                continue
            if isinstance(data.get("_meta"), dict):
                merged["_meta"].update(data["_meta"])
            if isinstance(data.get("strings"), dict):
                merged["strings"].update({str(k): str(v) for k, v in data["strings"].items() if isinstance(v, str) and v})
        cache[code] = (stamp, merged)
        return merged

    def languages(self) -> list[dict[str, str]]:
        found = {BASE: "简体中文"}
        for folder in self._lang_dirs():
            if folder.is_dir():
                for path in sorted(folder.glob("*.json")):
                    if _CODE.fullmatch(path.stem) and path.stem != BASE:
                        found[path.stem] = str(self._lang_file(path.stem)["_meta"].get("name") or path.stem)
        return [{"code": code, "name": name} for code, name in found.items()]

    async def list_languages(self, request: web.Request) -> web.StreamResponse:
        return web.json_response({"base": BASE, "languages": self.languages()},
                                 headers={"Cache-Control": "no-cache"})

    async def language_file(self, request: web.Request) -> web.StreamResponse:
        code = request.match_info["code"]
        if not _CODE.fullmatch(code) or code not in {item["code"] for item in self.languages()}:
            raise ApiError(404, "没有这个语言")
        strings: dict[str, str] = {}
        seen = set()
        chain = []
        while code and code != BASE and code not in seen:   # e.g. ja → en
            seen.add(code)
            data = self._lang_file(code)
            chain.append(code)
            for key, value in data["strings"].items():
                strings.setdefault(key, value)
            code = str(data["_meta"].get("fallback") or "")
        return web.json_response({"code": chain[0] if chain else BASE, "chain": chain, "strings": strings},
                                 headers={"Cache-Control": "no-cache"})
