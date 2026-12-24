"""How modules depend on each other (2.12.0-beta.9+), for the website's module map.

A ``module.yml`` may say::

    requires:                     # does not work without these
      - MCwebsite 2.1.0           # "Name" or "Name <earliest version>"
    optional:                     # works without them; they add something
      - {name: jcoin, for: 红包和团队代币}
    replaces: [MCserver]          # takes the place of these (do not run both)

Each entry is a string (``"Name"`` / ``"Name 1.2.0"``) or a map ``{name, min, for}``.
A module release says the same in its notes with
``<!-- module-relations: requires=MCserver,MCwebsite@2.11.0 optional=jcoin replaces= -->``.
Modules (and releases) from before 2.12.0-beta.9 have neither: ``KNOWN`` holds what this
repository's own modules need, and anything else falls back to ``after`` (shown as optional).
"""
from __future__ import annotations

import re
from typing import Any

KINDS = ("requires", "optional", "replaces")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")
NOTES_MARKER = re.compile(r"<!--\s*module-relations:(.*?)-->", re.S)
MAX_ENTRIES = 32

# The repository's modules before their module.yml said so (keyed by casefolded name).
KNOWN: dict[str, dict[str, list[dict[str, str]]]] = {
    "mcserver": {},
    "mcwebsite": {"requires": [{"name": "MCserver", "min": "", "for": "连接游戏服务器"}],
                  "optional": [{"name": "perf", "min": "", "for": "服务器性能历史"},
                               {"name": "plugins", "min": "", "for": "插件检测"},
                               {"name": "export", "min": "", "for": "数据导出"},
                               {"name": "birthday", "min": "", "for": "生日、生日当天的网页特效"},
                               {"name": "LANlink", "min": "", "for": "其他功能（局域网面板按钮）"},
                               {"name": "FAWE", "min": "", "for": "建筑预览、上传 schematic"},
                               {"name": "resourcepack", "min": "", "for": "资源包托管"},
                               {"name": "coreprotect", "min": "", "for": "CoreProtect 查询与回滚"}]},
    "jcoin": {"requires": [{"name": "MCwebsite", "min": "", "for": "网页组件"}],
              "optional": [{"name": "MCserver", "min": "", "for": "任务检测和 %jcoin_*% 变量"}]},
    "social": {"requires": [{"name": "MCwebsite", "min": "2.1.0", "for": "网页组件"}],
               "optional": [{"name": "MCserver", "min": "1.5.0", "for": "与游戏聊天、悄悄话互通"},
                            {"name": "jcoin", "min": "", "for": "代币红包和团队代币"}]},
    "game": {"optional": [{"name": "MCserver", "min": "", "for": "游戏内 #game 命令"}]},
    "fake": {"replaces": [{"name": "MCserver", "min": "", "for": "调试用的假服务器"}]},
    "demo": {},
    "fawe": {"requires": [{"name": "MCserver", "min": "", "for": "读写服务器上的结构文件"},
                          {"name": "MCwebsite", "min": "2.11.0-beta.9", "for": "网页组件"}]},
    "coreprotect": {"requires": [{"name": "MCserver", "min": "", "for": "通过插件调用 CoreProtect"},
                                 {"name": "MCwebsite", "min": "2.11.0-beta.9", "for": "网页组件"}]},
    "resourcepack": {"requires": [{"name": "MCwebsite", "min": "2.11.0-beta.12", "for": "网页组件、免登录下载地址"}]},
    # 2.12.0-beta.1: split out of module_MCwebsite
    "perf": {"requires": [{"name": "MCwebsite", "min": "2.12.0-beta.1", "for": "网页组件"}],
             "optional": [{"name": "MCserver", "min": "", "for": "采样游戏服务器和代理（没有它只记录机器人后台）"}]},
    "plugins": {"requires": [{"name": "MCwebsite", "min": "2.12.0-beta.1", "for": "网页组件、各服务器的插件列表"}],
                "optional": [{"name": "MCserver", "min": "", "for": "连接游戏服务器（没有它就没有服务器可查）"}]},
    "export": {"requires": [{"name": "MCwebsite", "min": "2.12.0-beta.1", "for": "网页组件、网页里的个人记录、AuthMe 密码核对"}],
               "optional": [{"name": "MCserver", "min": "", "for": "从游戏服务器取账号、背包和存档文件"}]},
    "birthday": {"requires": [{"name": "MCwebsite", "min": "2.12.0-beta.1", "for": "网页组件、生日当天的网页特效"}],
                 "optional": [{"name": "MCserver", "min": "", "for": "游戏内祝福、广播和生日礼物"},
                              {"name": "social", "min": "", "for": "个人主页里的生日和“谁可以看到我的生日”"}]},
    "lanlink": {"requires": [{"name": "MCwebsite", "min": "2.12.0-beta.1", "for": "网页组件、登录会话和 /lan/ 转发"}]},
}


def _entry(raw: Any) -> dict[str, str] | None:
    if isinstance(raw, dict):
        name, minimum, purpose = raw.get("name"), raw.get("min", ""), raw.get("for", "")
    elif isinstance(raw, str):
        parts = raw.split()
        name, minimum, purpose = (parts[0] if parts else ""), (parts[1] if len(parts) > 1 else ""), ""
    else:
        return None
    name, minimum = str(name or "").strip(), str(minimum or "").strip()
    if not NAME.fullmatch(name) or (minimum and not VERSION.fullmatch(minimum)):
        return None
    return {"name": name, "min": minimum, "for": str(purpose or "").strip()[:80]}


def _clean(raw: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    result: dict[str, list[dict[str, str]]] = {}
    for kind in KINDS:
        value = raw.get(kind) or []
        if isinstance(value, (str, dict)):
            value = [value]
        entries = [e for e in (_entry(item) for item in value[:MAX_ENTRIES] if isinstance(value, list)) if e]
        if entries:
            result[kind] = entries
    return result


def from_manifest(manifest: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    """What a module.yml says; KNOWN or ``after`` when it says nothing."""
    if any(kind in manifest for kind in KINDS):
        return _clean(manifest)
    return fallback(str(manifest.get("name", "")), manifest.get("after"))


def fallback(name: str, after: Any = None) -> dict[str, list[dict[str, str]]]:
    known = KNOWN.get(name.casefold())
    if known is not None:
        return {kind: [dict(e) for e in entries] for kind, entries in known.items()}
    if isinstance(after, str):
        after = [after]
    entries = [e for e in (_entry(item) for item in (after or [])[:MAX_ENTRIES]) if e] if isinstance(after, list) else []
    return {"optional": [{**e, "for": "加载顺序在它之后"} for e in entries]} if entries else {}


def from_notes(name: str, notes: str) -> dict[str, list[dict[str, str]]]:
    """A release's ``<!-- module-relations: … -->`` marker; KNOWN when there is none."""
    match = NOTES_MARKER.search(notes or "")
    if match is None:
        return fallback(name)
    raw: dict[str, Any] = {}
    for part in match.group(1).split():
        kind, _, value = part.partition("=")
        if kind in KINDS:
            raw[kind] = [item.replace("@", " ") for item in value.split(",") if item]
    return _clean(raw)
