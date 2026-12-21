"""jcoin 1.5.0: where a task can really be checked, and why not.

Every condition needs something on the game server (a plugin) or in the backend (a module);
a task is checked only on the servers ticked for it that are connected and have all of it.
The report says what is missing and whose it is:

* ``jcoin``  代币模组：the backend side of jcoin — module_MCserver, module_social, a bridge
  plugin that answers jcoin requests;
* ``task``   任务设置：the task itself — its conditions, no server ticked, ticked servers gone, conditions the
  website (1.7.0, ``WEBSITE``) cannot check;
* ``plugin`` 任务所需插件：plugins the conditions need on a server (PlaceholderAPI, ajLeaderboards, Parkour).
"""
from __future__ import annotations

from typing import Any

from . import conditions as cond

SOURCES = {"jcoin": "代币模组", "task": "任务设置", "plugin": "任务所需插件"}
JCOIN_FEATURE = "jcoin"
COMMANDS_FEATURE = "jcoin_commands"

#: condition kind → plugins it needs on the server
PLUGINS = {"papi": ("PlaceholderAPI",), "ajlb": ("ajLeaderboards",), "parkour_finish": ("Parkour",),
           "parkour_best": ("Parkour", "PlaceholderAPI")}
#: jcoin 1.7.0: the website as a place where tasks are checked — when a registered player logs in to it or opens
#: it (module_MCwebsite 2.11.0-beta.7+). No game server there: only the player's name is known.
WEBSITE = "@website"
WEBSITE_NAME = "网站（登录 / 打开网页时）"
WEBSITE_PLACEHOLDERS = ("%player_name%", "%player%")
WEBSITE_KINDS = ("team_contribute", "combo", "parkour_finish")


def website_unsupported(rules: cond.Rules) -> list[str]:
    """Conditions that cannot be checked on the website (they need a game server)."""
    return [f"第 {c.line} 行 {c.describe()}" for c in rules.conditions
            if not (c.kind in WEBSITE_KINDS or c.kind == "papi" and c.placeholder in WEBSITE_PLACEHOLDERS)]


def website_ready(rules: cond.Rules) -> bool:
    return not website_unsupported(rules)


#: condition kind → backend modules (services) it needs
MODULES = {"team_contribute": ("social", "module_social"), "combo": ("combo", "module_MCwebsite 2.10.0+")}


def needs(rules: cond.Rules) -> list[dict[str, Any]]:
    """[{"need", "kind": plugin|module, "for": [condition text]}] in a stable order."""
    found: dict[tuple[str, str], list[str]] = {}
    for condition in rules.conditions:
        for plugin in PLUGINS.get(condition.kind, ()):
            found.setdefault(("plugin", plugin), []).append(f"第 {condition.line} 行 {condition.describe()}")
        if condition.kind in MODULES:
            found.setdefault(("module", MODULES[condition.kind][1]), []).append(f"第 {condition.line} 行 {condition.describe()}")
    return [{"need": need, "kind": kind, "for": lines} for (kind, need), lines in found.items()]


def missing_plugins(rules: cond.Rules, server: dict[str, Any]) -> list[str]:
    """Plugins the conditions need that ``server`` (a connected one) does not have."""
    have = server.get("integrations") or {}
    wanted = {p for c in rules.conditions for p in PLUGINS.get(c.kind, ())}
    return sorted(p for p in wanted if not have.get(p))


def server_ready(rules: cond.Rules, server: dict[str, Any]) -> bool:
    return JCOIN_FEATURE in (server.get("features") or []) and not missing_plugins(rules, server)


def report(task: dict[str, Any], rules: cond.Rules | None, error: str, chosen: tuple[str, ...],
           connected: list[dict[str, Any]], known: list[dict[str, Any]], services: dict[str, bool],
           written: tuple[str, ...] = ()) -> dict[str, Any]:
    """The dependency table and state of one task.

    ``chosen``: where it is checked (ticked servers, narrowed by a ``server`` line);
    ``connected``: minecraft.servers(); ``known``: every registered server;
    ``services``: {"minecraft": bool, "social": bool}."""
    issues: list[dict[str, str]] = []

    def issue(source: str, level: str, text: str) -> None:
        issues.append({"source": source, "sourceName": SOURCES[source], "level": level, "text": text})

    names = {s["serverId"]: s.get("displayName") or s["serverId"] for s in known}
    names.update({s["serverId"]: s.get("displayName") or s["serverId"] for s in connected})
    online = {s["serverId"]: s for s in connected if s.get("role") != "proxy"}
    if rules is None:
        issue("task", "error", f"条件有误：{error}")
        return _result("error", "条件有误", issues, [], [], [])
    table = needs(rules)
    if not services.get("minecraft"):
        issue("jcoin", "error", "后台没有加载 module_MCserver：任务不会被检测")
    for row in table:
        service = next((key for key, name in MODULES.values() if name == row["need"]), "")
        if row["kind"] == "module" and not services.get(service):
            issue("jcoin", "error", f"条件需要后台模组 {row['need']}，它没有运行（{'；'.join(row['for'])}）")
    servers: list[dict[str, Any]] = []
    ticked = tuple(s for s in chosen if s != "\0none")
    if not chosen:
        issue("task", "warn" if not task.get("enabled") else "error", "没有勾选任何服务器：任务不会在任何服务器上检测")
    elif not ticked:
        issue("task", "error", f"勾选的服务器和条件里的 server {' '.join(written)} 没有交集")
    for sid in ticked:
        if sid == WEBSITE:
            entry = {"id": WEBSITE, "name": WEBSITE_NAME, "known": True, "online": bool(services.get("website_visit")),
                     "ready": False, "missing": [], "reasons": [], "website": True}
            if not entry["online"]:
                entry["reasons"].append("需要 module_MCwebsite 2.11.0-beta.7+")
                issue("jcoin", "error", "勾选了“网站”，但后台没有 module_MCwebsite 2.11.0-beta.7+：登录网站时不会检测")
            unsupported = website_unsupported(rules)
            if unsupported:
                entry["reasons"].append("条件需要游戏服务器")
                issue("task", "error", "这些条件在网站上无法检测（网站上只知道玩家名：只支持 %player_name% / %player%、"
                                       "团队贡献、多服运算排行、跑酷完成次数）：" + "；".join(unsupported))
            if (task.get("commands") or "").strip() and not task.get("command_server"):
                issue("task", "warn", "在网站上完成时没有服务器执行奖励命令：请在“执行命令的服务器”里选一台")
            entry["ready"] = not entry["reasons"]
            servers.append(entry)
            continue
        entry = {"id": sid, "name": names.get(sid, sid), "known": sid in names, "online": sid in online,
                                 "ready": False, "missing": [], "reasons": []}
        server = online.get(sid)
        if server is None:
            entry["reasons"].append("没有连接" if sid in names else "后台没有这台服务器的注册记录")
        else:
            entry["missing"] = missing_plugins(rules, server)
            if JCOIN_FEATURE not in (server.get("features") or []):
                entry["reasons"].append("插件版本过旧，不支持代币任务")
                issue("jcoin", "error", f"{entry['name']}：MatrixChatBridge 插件版本过旧，不支持代币任务")
            for plugin in entry["missing"]:
                why = next((r["for"] for r in table if r["need"] == plugin), [])
                issue("plugin", "error", f"{entry['name']}：没有安装 {plugin}（{'；'.join(why)}）")
            entry["reasons"] += [f"没有安装 {p}" for p in entry["missing"]]
            entry["ready"] = not entry["reasons"]
        servers.append(entry)
    games = [s for s in servers if not s.get("website")]
    gone = [s for s in servers if not s["known"]]
    if gone:
        issue("task", "warn", "勾选的服务器后台已没有注册记录：" + "、".join(s["id"] for s in gone))
    offline = [s for s in games if s["known"] and not s["online"]]
    if offline:
        issue("task", "warn", ("勾选的服务器现在没有连接，连上后继续检测：" if len(offline) < len(games)
                               else "勾选的服务器都没有连接，连上后开始检测：") + "、".join(s["name"] for s in offline))
    command_server = str(task.get("command_server") or "")
    if (task.get("commands") or "").strip():
        targets = [online[command_server]] if command_server in online else \
            [online[s["id"]] for s in games if s["online"]] if not command_server else []
        if command_server and command_server not in online:
            issue("task", "warn", f"执行奖励命令的服务器 {names.get(command_server, command_server)} 现在没有连接，命令会等它连上再执行")
        old = [names.get(s["serverId"], s["serverId"]) for s in targets if COMMANDS_FEATURE not in (s.get("features") or [])]
        if old:
            issue("jcoin", "warn", "这些服务器的插件不支持奖励命令（需要 2.3.0+）：" + "、".join(old))
    # the website column: no plugins there; "ok" when the task's conditions can be checked without them
    plugins_table = [{**row, "servers": [{"id": s["id"], "name": s["name"], "online": s["online"],
                                          "ok": s["ready"] if s.get("website") else s["online"] and row["need"] not in s["missing"],
                                          **({"website": True} if s.get("website") else {})} for s in servers]}
                     if row["kind"] == "plugin" else
                     {**row, "servers": [], "ok": bool(services.get("social"))} for row in table]
    ready = [s["id"] for s in servers if s["ready"]]
    if any(i["source"] == "jcoin" and i["level"] == "error" and "module_" in i["text"] for i in issues):
        state, label = "paused", "暂停检测"
    elif not chosen or not ticked:
        state, label = "noservers", "未勾选服务器" if not chosen else "没有可检测的服务器"
    elif ready:
        state, label = ("ok", "正常") if len(ready) == len(servers) else ("partial", "部分服务器可检测")
    elif any(s["online"] for s in games) or any(s.get("website") for s in servers):
        state, label = "paused", "暂停检测"
    else:
        state, label = "waiting", "等服务器上线"
    return _result(state, label, issues, servers, plugins_table, ready)


def _result(state: str, label: str, issues: list[dict[str, str]], servers: list[dict[str, Any]],
            table: list[dict[str, Any]], ready: list[str]) -> dict[str, Any]:
    return {"state": state, "label": label, "issues": issues, "servers": servers, "table": table, "ready": ready}
