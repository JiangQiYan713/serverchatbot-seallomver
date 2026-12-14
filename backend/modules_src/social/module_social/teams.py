"""团队: create (costs coins), join (open / closed / a condition; optionally a
leader's or vice leader's approval), leader / vice leaders / members, a team
blacklist, the member history (成员变更记录), time limits on leaving and
joining again, the contribution pool (contributions, upgrades, subsidies; each
transfer pays the jcoin tax), the pool log, inactive leaders.

Size at level i: at most floor(2 + 0.2 i) vice leaders and floor(10 + 5 i)
members in total (leader and vice leaders included).
"""
from __future__ import annotations

import asyncio
import io
import math
import re
import time
from typing import Any

ROLE_NAMES = {"leader": "队长", "vice": "副队长", "member": "队员"}
JOIN_MODES = {"open": "所有人可以加入", "closed": "不允许加入", "condition": "满足条件才能加入"}
TEAM_NAME = re.compile(r"[^\x00-\x1f\x7f<>&§]{2,16}")
_CONDITION = re.compile(r"(papi\s+(%[A-Za-z0-9_]{1,60}%)|jcoin)\s*(>=|<=|==|!=|>|<)\s*(-?\d+(?:\.\d+)?)"
                        r"(?:\s+server=([A-Za-z0-9_.:-]{1,64}))?$")
NOTICE_EXAMPLE = """## 欢迎加入！

- 每周日晚 8 点集合打副本
- 贡献代币可以帮团队升级，升级后能容纳更多队员
- 有问题在**团队频道**里说

> 队长：{{name}}
"""


# 成员变更记录
EVENT_NAMES = {"create": "创建团队", "join": "加入", "request": "申请加入", "cancel": "取消申请", "approve": "同意申请",
               "reject": "拒绝申请", "leave": "退出", "disband": "解散团队", "remove": "移出", "vice": "设为副队长",
               "member": "设回队员", "transfer": "转让队长", "inactive": "队长长期无活动", "block": "拉黑",
               "unblock": "移出黑名单"}


def wait_text(seconds: float) -> str:
    """“3 小时 20 分钟” for a remaining wait."""
    minutes = max(1, math.ceil(seconds / 60))
    days, rest = divmod(minutes, 1440)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days} 天 {hours} 小时" if hours else f"{days} 天"
    if hours:
        return f"{hours} 小时 {minutes} 分钟" if minutes else f"{hours} 小时"
    return f"{minutes} 分钟"


def vice_cap(level: int) -> int:
    return math.floor(2 + 0.2 * level)


def member_cap(level: int) -> int:
    return math.floor(10 + 5 * level)


def parse_condition(text: str) -> list[tuple[str, str, str, float, str]]:
    """Lines of ``papi %x% >= 10 [server=ID]`` / ``jcoin >= 1000``; # comments."""
    result = []
    for number, raw in enumerate(str(text).splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = _CONDITION.fullmatch(line)
        if not match:
            raise ValueError(f"第 {number} 行：写法是 papi %变量% >= 数 [server=服务器ID] 或 jcoin >= 数")
        kind = "jcoin" if match.group(1) == "jcoin" else "papi"
        result.append((kind, match.group(2) or "", match.group(3), float(match.group(4)), match.group(5) or ""))
    if len(result) > 10:
        raise ValueError("最多 10 个条件")
    return result


def _compare(value: float, op: str, target: float) -> bool:
    return {">=": value >= target, ">": value > target, "<=": value <= target, "<": value < target,
            "==": value == target, "!=": value != target}[op]


class TeamRoutes:
    """Team routes (mixed into SocialWeb)."""

    # ------------------------------------------------------------ views

    def team_info(self, team: dict[str, Any], viewer: Any) -> dict[str, Any]:
        store = self.store
        members = store.team_members(team["id"])
        mine = store.team_of(viewer.name)
        role = mine["role"] if mine and mine["team_id"] == team["id"] else ""
        inside = bool(role) or self.social_admin(viewer)
        return {
            "id": team["id"], "name": team["name"], "level": team["level"], "pool": team["pool"] if inside else None,
            "notice": team["notice"], "joinMode": team["join_mode"], "joinModeName": JOIN_MODES[team["join_mode"]],
            "approval": bool(team["approval"]),
            "joinCondition": team["join_condition"], "created": int(team["created"] * 1000),
            "avatar": f"/api/ext/social/team/{team['id']}/avatar?size=thumb&v={int(team['created'])}" if team["has_avatar"] else "",
            "avatarFull": f"/api/ext/social/team/{team['id']}/avatar?size=full" if team["has_avatar"] else "",
            "members": [{"name": m["name"], "role": m["role"], "roleName": ROLE_NAMES[m["role"]],
                         "avatar": self.avatar(m["name"]), "contributed": m["contributed"],
                         "joined": int(m["joined"] * 1000)} for m in members],
            "count": len(members), "cap": member_cap(team["level"]), "viceCap": vice_cap(team["level"]),
            "vices": sum(1 for m in members if m["role"] == "vice"),
            "myRole": role, "channel": team["channel_id"] if inside else None,
            "upgradeCost": self.options.team_upgrade_cost * team["level"] if team["level"] < self.options.team_max_level else None,
            "maxLevel": self.options.team_max_level,
        }

    def team_home(self, viewer: Any) -> dict[str, Any]:
        """团队-主页: my team (if any) and every team, with what I can do about each."""
        store = self.store
        jcoin = self.module.jcoin()
        mine = store.team_of(viewer.name)
        now = time.time()
        join_at = store.last_leave(viewer.name) + self.options.team_join_hours * 3600
        base = {"me": viewer.name, "createCost": self.options.team_create_cost if jcoin is not None else 0,
                "coin": jcoin.coin_name if jcoin is not None else "", "noticeExample": NOTICE_EXAMPLE,
                "isAdmin": self.social_admin(viewer), "teams": self.team_list(viewer),
                "joinAgainAt": int(join_at * 1000) if join_at > now else 0,
                "limits": {"leaveHours": self.options.team_leave_hours, "joinHours": self.options.team_join_hours,
                           "returnDays": self.options.team_return_days}}
        if mine is None:
            return {**base, "team": None}
        team = store.team(mine["team_id"])
        leave_at = mine["joined"] + self.options.team_leave_hours * 3600
        return {**base, "team": self.team_info(team, viewer), "leaveAt": int(leave_at * 1000) if leave_at > now else 0}

    def team_list(self, viewer: Any) -> list[dict[str, Any]]:
        store = self.store
        mine = store.team_of(viewer.name)
        banned, requested = store.banned_teams(viewer.name), store.requested_teams(viewer.name)
        now = time.time()
        rows = []
        for t in store.teams():
            back_at = store.last_leave(viewer.name, t["id"]) + self.options.team_return_days * 86400
            rows.append({
                "id": t["id"], "name": t["name"], "level": t["level"], "members": t["members"],
                "cap": member_cap(t["level"]), "joinMode": t["join_mode"], "joinModeName": JOIN_MODES[t["join_mode"]],
                "joinCondition": t["join_condition"], "approval": bool(t["approval"]),
                "avatar": f"/api/ext/social/team/{t['id']}/avatar?size=thumb&v={int(t['created'])}" if t["has_avatar"] else "",
                "avatarFull": f"/api/ext/social/team/{t['id']}/avatar?size=full" if t["has_avatar"] else "",
                "joined": bool(mine and mine["team_id"] == t["id"]), "banned": t["id"] in banned,
                "requested": t["id"] in requested, "returnAt": int(back_at * 1000) if back_at > now else 0})
        return rows

    def team_detail(self, team: dict[str, Any], viewer: Any) -> dict[str, Any]:
        """Anyone (logged in) sees a team's avatar, notice and members."""
        info = self.team_info(team, viewer)
        row = next((t for t in self.team_list(viewer) if t["id"] == team["id"]), {})
        return {"team": {**info, **{k: row.get(k) for k in ("joined", "banned", "requested", "returnAt")}}}

    def team_channel_widget(self, viewer: Any) -> dict[str, Any]:
        store = self.store
        mine = store.team_of(viewer.name)
        result: dict[str, Any] = {"me": viewer.name, "channel": None}
        if mine is not None:
            team = store.team(mine["team_id"])
            result["channel"] = self.channel_state(store.channel(team["channel_id"]), viewer)
        if self.social_admin(viewer):   # owners read every team channel
            result["all"] = [{"team": t["name"], "channel": store.team(t["id"])["channel_id"]} for t in store.teams()]
        return result

    def team_board(self, viewer: Any) -> dict[str, Any]:
        store = self.store
        mine = store.team_of(viewer.name)
        jcoin = self.module.jcoin()
        if mine is None:
            return {"team": None}
        team = store.team(mine["team_id"])
        week = time.time() - 7 * 86400
        return {"team": {"id": team["id"], "name": team["name"], "pool": team["pool"]},
                "coin": jcoin.coin_name if jcoin else "", "balance": jcoin.balance(viewer.name) if jcoin else 0,
                "taxPercent": jcoin.tax_percent if jcoin else 0,
                "all": self._board_rows(store.board(team["id"])), "week": self._board_rows(store.board(team["id"], week))}

    def _board_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"name": r["name"], "received": r["received"], "paid": r["paid"], "member": bool(r["member"]),
                 "avatar": self.avatar(r["name"])} for r in rows]

    def team_admin(self, viewer: Any) -> dict[str, Any]:
        store = self.store
        mine = store.team_of(viewer.name)
        jcoin = self.module.jcoin()
        if mine is None:
            return {"team": None, "isAdmin": self.social_admin(viewer),
                    "teams": [{"id": t["id"], "name": t["name"]} for t in store.teams()] if self.social_admin(viewer) else []}
        team = store.team(mine["team_id"])
        managing = mine["role"] in ("leader", "vice")
        return {"team": self.team_info(team, viewer), "canManage": managing, "isAdmin": self.social_admin(viewer),
                "log": self._log_rows(team["id"]) if managing or self.social_admin(viewer) else [],
                "logDays": self.options.team_log_days, "coin": jcoin.coin_name if jcoin else "",
                "taxPercent": jcoin.tax_percent if jcoin else 0, "noticeExample": NOTICE_EXAMPLE,
                "joinModes": JOIN_MODES, "hasCoins": jcoin is not None}

    def team_members_widget(self, viewer: Any) -> dict[str, Any]:
        """团队-成员管理: members, join requests, the blacklist and the member history of my team;
        owners may open any team's (read only unless it is their own team)."""
        store = self.store
        mine = store.team_of(viewer.name)
        admin = self.social_admin(viewer)
        result: dict[str, Any] = {"isAdmin": admin, "team": None,
                                  "teams": [{"id": t["id"], "name": t["name"]} for t in store.teams()] if admin else []}
        if mine is not None:
            result.update(self.team_members_view(store.team(mine["team_id"]), viewer))
        return result

    def team_members_view(self, team: dict[str, Any], viewer: Any) -> dict[str, Any]:
        store = self.store
        mine = store.team_of(viewer.name)
        role = mine["role"] if mine and mine["team_id"] == team["id"] else ""
        managing = role in ("leader", "vice")
        if not role and not self.social_admin(viewer):
            raise self.error(403, "只能查看自己团队的成员管理")
        seeing = managing or self.social_admin(viewer)
        return {"team": self.team_info(team, viewer), "canManage": managing, "isLeader": role == "leader",
                "readOnly": not managing,
                "requests": [{"name": r["name"], "avatar": self.avatar(r["name"]), "at": int(r["at"] * 1000)}
                             for r in store.team_requests(team["id"])] if seeing else [],
                "bans": [{"name": b["name"], "by": b["by_name"], "at": int(b["at"] * 1000), "note": b["note"]}
                         for b in store.team_bans(team["id"])] if seeing else [],
                "events": [{"id": e["id"], "at": int(e["at"] * 1000), "actor": e["actor"], "kind": e["kind"],
                            "kindName": EVENT_NAMES.get(e["kind"], e["kind"]), "target": e["target"], "note": e["note"]}
                           for e in store.team_events(team["id"])] if seeing else [],
                "eventDays": self.options.team_member_log_days, "eventNames": EVENT_NAMES}

    def _log_rows(self, team_id: int) -> list[dict[str, Any]]:
        return [{"id": r["id"], "at": int(r["at"] * 1000), "actor": r["actor"], "kind": r["kind"], "amount": r["amount"],
                 "pool": r["pool"], "other": r["other"], "note": r["note"]} for r in self.store.pool_log(team_id)]

    # ------------------------------------------------------------ /teams, /team/…

    async def handle_teams(self, method, parts, viewer, data, query):
        if method == "GET":
            return self.team_home(viewer)
        if method == "POST":
            return await self.create_team(viewer, data)
        raise self.error(405, "不支持")

    async def create_team(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        store = self.store
        if store.team_of(viewer.name) is not None:
            raise self.error(409, "每人只能加入一个团队，请先退出现在的团队")
        left = store.last_leave(viewer.name)
        if left and time.time() < left + self.options.team_join_hours * 3600:
            raise self.error(409, f"退出团队后 {self.options.team_join_hours} 小时内不能创建或加入其他团队"
                                  f"（还要 {wait_text(left + self.options.team_join_hours * 3600 - time.time())}）")
        name = " ".join(str(data.get("name", "")).split())
        if not TEAM_NAME.fullmatch(name):
            raise self.error(400, "团队名称需要 2–16 个字（不能有 < > & §）")
        if store.team_name_taken(name):
            raise self.error(409, "已经有同名的团队")
        jcoin = self.module.jcoin()
        cost = self.options.team_create_cost if jcoin is not None else 0
        if cost:
            try:
                jcoin.spend(viewer.name, cost, "team_create", note=name)
            except jcoin.BalanceError as error:
                raise self.error(409, f"创建团队需要 {cost} {jcoin.coin_name}：{error}") from error
        try:
            team_id = store.create_team(name, viewer.name)
        except Exception:
            if cost:   # e.g. the same name was taken a moment ago: give the coins back
                jcoin.grant(viewer.name, cost, "team_create", note=f"{name} 创建失败，退回")
            raise self.error(409, "创建失败（可能刚好有同名的团队），代币已退回") from None
        store.log(team_id, viewer.name, "create", 0, note=f"创建花费 {cost}" if cost else "")
        store.team_event(team_id, viewer.name, "create")
        store.drop_requests(viewer.name)
        return {"ok": True, **self.team_home(viewer)}

    def _my_team(self, viewer: Any, roles: tuple[str, ...] = ("leader", "vice", "member")) -> tuple[dict, dict]:
        store = self.store
        mine = store.team_of(viewer.name)
        if mine is None:
            raise self.error(404, "你还没有加入团队")
        if mine["role"] not in roles:
            raise self.error(403, "只有" + "、".join(ROLE_NAMES[r] for r in roles) + "可以这样做")
        return store.team(mine["team_id"]), mine

    async def handle_team(self, method, parts, viewer, data, query):
        store = self.store
        if len(parts) == 2 and parts[1].isdigit() and method == "GET":
            team = store.team(int(parts[1]))
            if team is None:
                raise self.error(404, "没有这个团队")
            return self.team_detail(team, viewer)
        if len(parts) >= 3 and parts[1].isdigit():
            team = store.team(int(parts[1]))
            if team is None:
                raise self.error(404, "没有这个团队")
            if parts[2] == "members" and method == "GET":
                return self.team_members_view(team, viewer)
            if parts[2] == "request" and method == "DELETE":
                return self.cancel_request(viewer, team)
            if parts[2] == "avatar" and method == "GET":
                body = store.team_avatar(team["id"], query.get("size") != "full")
                if body is None:
                    raise self.error(404, "这个团队没有头像")
                return self.module.website().File(body, "image/png", cache_seconds=300)
            if parts[2] == "join" and method == "POST":
                return await self.join_team(viewer, team)
            if parts[2] == "log" and self.social_admin(viewer):   # owners: any team's pool log
                if method == "DELETE":
                    return self.delete_log(viewer, team, data)
                return {"log": self._log_rows(team["id"])}
            raise self.error(405, "不支持")
        action = parts[1] if len(parts) > 1 else ""
        if action == "leave" and method == "POST":
            return self.leave_team(viewer)
        if action == "settings" and method == "PUT":
            return self.team_settings(viewer, data)
        if action == "avatar" and method == "POST":
            return await self.team_avatar_upload(viewer, data)
        if action == "role" and method == "POST":
            return self.set_role(viewer, data)
        if action == "remove" and method == "POST":
            return self.remove_member(viewer, data)
        if action == "request" and method == "POST":
            return self.decide_request(viewer, data)
        if action == "blacklist" and method in ("POST", "DELETE"):
            return self.team_blacklist(viewer, method, data)
        if action == "transfer" and method == "POST":
            return self.transfer(viewer, data)
        if action == "contribute" and method == "POST":
            return self.contribute(viewer, data)
        if action == "upgrade" and method == "POST":
            return self.upgrade(viewer)
        if action == "subsidy" and method == "POST":
            return self.subsidy(viewer, data)
        if action == "log" and method == "DELETE":
            team, _mine = self._my_team(viewer)
            return self.delete_log(viewer, team, data)
        raise self.error(405, "不支持")

    # ------------------------------------------------------------ membership

    def _join_checks(self, name: str, team: dict[str, Any]) -> None:
        """Everything but the condition: membership, blacklist, mode, time limits, size."""
        store = self.store
        current = store.team_of(name)
        if current is not None:
            if current["team_id"] == team["id"]:
                raise self.error(409, "已经在这个团队里了")
            raise self.error(409, "每人只能加入一个团队，请先退出现在的团队")
        if team["id"] in store.banned_teams(name):
            raise self.error(403, "你已被这个团队拉黑，不能加入")
        if team["join_mode"] == "closed":
            raise self.error(403, "这个团队现在不允许加入")
        now = time.time()
        left = store.last_leave(name)
        if left and now < left + self.options.team_join_hours * 3600:
            raise self.error(409, f"退出团队后 {self.options.team_join_hours} 小时内不能加入其他团队"
                                  f"（还要 {wait_text(left + self.options.team_join_hours * 3600 - now)}）")
        back = store.last_leave(name, team["id"])
        if back and now < back + self.options.team_return_days * 86400:
            raise self.error(409, f"退出团队后 {self.options.team_return_days} 天内不能回到这个团队"
                                  f"（还要 {wait_text(back + self.options.team_return_days * 86400 - now)}）")
        if len(store.team_members(team["id"])) >= member_cap(team["level"]):
            raise self.error(409, f"团队已满（{team['level']} 级最多 {member_cap(team['level'])} 人）")

    async def join_team(self, viewer: Any, team: dict[str, Any]) -> dict[str, Any]:
        store = self.store
        self._join_checks(viewer.name, team)
        if team["join_mode"] == "condition":
            ok, why = await self.check_condition(team["join_condition"], viewer.name)
            if not ok:
                raise self.error(403, f"不满足加入条件：{why}")
        if team["approval"]:
            if team["id"] in store.requested_teams(viewer.name):
                raise self.error(409, "已经申请过了，请等待队长或副队长审批")
            store.request_join(team["id"], viewer.name)
            store.team_event(team["id"], viewer.name, "request")
            return {"ok": True, "requested": True, **self.team_home(viewer)}
        store.add_team_member(team["id"], viewer.name, team["channel_id"])
        store.team_event(team["id"], viewer.name, "join")
        return {"ok": True, **self.team_home(viewer)}

    def cancel_request(self, viewer: Any, team: dict[str, Any]) -> dict[str, Any]:
        if not self.store.drop_requests(viewer.name, team["id"]):
            raise self.error(404, "没有这个申请")
        self.store.team_event(team["id"], viewer.name, "cancel")
        return {"ok": True, **self.team_home(viewer)}

    def decide_request(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        """POST team/request {name, action: approve | reject | block}: leaders and vice leaders."""
        store = self.store
        team, _mine = self._my_team(viewer, ("leader", "vice"))
        name = self.player_name(data.get("name"))
        action = data.get("action")
        if action not in ("approve", "reject", "block"):
            raise self.error(400, "只能同意、拒绝或拉黑")
        if not any(r["name_key"] == name.casefold() for r in store.team_requests(team["id"])):
            raise self.error(404, f"{name} 没有申请加入")
        if action == "approve":
            try:
                self._join_checks(name, team)
            except Exception:
                store.drop_requests(name, team["id"])        # e.g. joined another team meanwhile
                raise
            store.add_team_member(team["id"], name, team["channel_id"])
            store.team_event(team["id"], viewer.name, "approve", name)
        elif action == "reject":
            store.drop_requests(name, team["id"])
            store.team_event(team["id"], viewer.name, "reject", name)
        else:
            store.ban_from_team(team["id"], name, viewer.name, "拒绝申请时拉黑")
            store.team_event(team["id"], viewer.name, "block", name, "拒绝申请时拉黑")
        return {"ok": True, **self.team_members_view(store.team(team["id"]), viewer)}

    def team_blacklist(self, viewer: Any, method: str, data: dict[str, Any]) -> dict[str, Any]:
        """POST / DELETE team/blacklist {name[, note]}: leaders and vice leaders. Blacklisting a
        member also moves them out (vice leaders: ordinary members only)."""
        store = self.store
        team, mine = self._my_team(viewer, ("leader", "vice"))
        name = self.player_name(data.get("name"))
        if method == "DELETE":
            if not store.unban_from_team(team["id"], name):
                raise self.error(404, f"{name} 不在黑名单里")
            store.team_event(team["id"], viewer.name, "unblock", name)
            return {"ok": True, **self.team_members_view(team, viewer)}
        if name.casefold() == viewer.name.casefold():
            raise self.error(400, "不能拉黑自己")
        note = " ".join(str(data.get("note", "")).split())[:100]
        member = next((m for m in store.team_members(team["id"]) if m["name_key"] == name.casefold()), None)
        if member is not None:
            if member["role"] == "leader" or (mine["role"] == "vice" and member["role"] != "member"):
                raise self.error(403, "副队长只能拉黑队员；队长不能被拉黑")
            store.remove_team_member(team["id"], member["name"], team["channel_id"])
            store.team_event(team["id"], viewer.name, "remove", member["name"], "拉黑")
            name = member["name"]
        store.ban_from_team(team["id"], name, viewer.name, note)
        store.team_event(team["id"], viewer.name, "block", name, note)
        return {"ok": True, **self.team_members_view(team, viewer)}

    async def check_condition(self, text: str, name: str) -> tuple[bool, str]:
        try:
            rules = parse_condition(text)
        except ValueError as error:
            return False, f"团队的加入条件写错了（{error}）"
        website = self.module.website()
        jcoin = self.module.jcoin()
        for kind, placeholder, op, target, server in rules:
            if kind == "jcoin":
                value = float(jcoin.balance(name)) if jcoin is not None else 0.0
                label = "代币余额"
            else:
                server = server or self._default_server()
                try:
                    info = await website.request(server, "web.player", {"player": name, "placeholders": {"v": placeholder}},
                                                 timeout=8)
                except Exception:   # noqa: BLE001
                    return False, f"无法向服务器 {server} 查询 {placeholder}"
                raw = str((info.get("placeholders") or {}).get("v", ""))
                found = re.search(r"-?\d+(?:\.\d+)?", re.sub(r"[§&][0-9a-fk-orx]", "", raw).replace(",", ""))
                if not found:
                    return False, f"{placeholder} 的值不是数字（{raw or '空'}）"
                value, label = float(found.group()), placeholder
            if not _compare(value, op, target):
                return False, f"{label} = {value:g}，需要 {op} {target:g}"
        return True, ""

    def leave_team(self, viewer: Any) -> dict[str, Any]:
        store = self.store
        team, mine = self._my_team(viewer)
        members = store.team_members(team["id"])
        wait = mine["joined"] + self.options.team_leave_hours * 3600 - time.time()
        if wait > 0:
            raise self.error(409, f"加入团队 {self.options.team_leave_hours} 小时后才能退出（还要 {wait_text(wait)}）")
        if mine["role"] == "leader":
            if len(members) > 1:
                raise self.error(409, "队长要先把团队转让给别人才能退出")
            store.delete_team(team["id"])        # the last one leaves: the team is gone (its pool too)
            store.team_event(team["id"], viewer.name, "disband")
            self.audit(viewer, "social.team", detail={"team": team["name"], "disbanded": True, "pool": team["pool"]})
        else:
            store.remove_team_member(team["id"], viewer.name, team["channel_id"])
            store.team_event(team["id"], viewer.name, "leave")
        store.record_leave(viewer.name, team["id"])
        return {"ok": True, **self.team_home(viewer)}

    def _member(self, team: dict[str, Any], raw: Any) -> dict[str, Any]:
        name = self.player_name(raw)
        member = next((m for m in self.store.team_members(team["id"]) if m["name_key"] == name.casefold()), None)
        if member is None:
            raise self.error(404, f"{name} 不在团队里")
        return member

    def set_role(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        team, _mine = self._my_team(viewer, ("leader",))
        member = self._member(team, data.get("name"))
        role = data.get("role")
        if role not in ("vice", "member") or member["role"] == "leader":
            raise self.error(400, "只能设为副队长或队员")
        if role == "vice" and member["role"] != "vice":
            vices = sum(1 for m in self.store.team_members(team["id"]) if m["role"] == "vice")
            if vices >= vice_cap(team["level"]):
                raise self.error(409, f"{team['level']} 级团队最多 {vice_cap(team['level'])} 个副队长")
        if member["role"] != role:
            self.store.set_team_role(team["id"], member["name"], role)
            self.store.team_event(team["id"], viewer.name, role, member["name"])
        return {"ok": True, **self.team_members_view(team, viewer)}

    def remove_member(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        team, mine = self._my_team(viewer, ("leader", "vice"))
        member = self._member(team, data.get("name"))
        if member["role"] == "leader" or (mine["role"] == "vice" and member["role"] != "member") \
                or member["name_key"] == viewer.name.casefold():
            raise self.error(403, "副队长只能移出队员；队长不能被移出")
        self.store.remove_team_member(team["id"], member["name"], team["channel_id"])
        self.store.team_event(team["id"], viewer.name, "remove", member["name"])
        return {"ok": True, **self.team_members_view(team, viewer)}

    def transfer(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        team, _mine = self._my_team(viewer, ("leader",))
        member = self._member(team, data.get("name"))
        if member["name_key"] == viewer.name.casefold():
            raise self.error(400, "你已经是队长")
        self._hand_over(team, viewer.name, member["name"])
        return {"ok": True, **self.team_members_view(team, viewer)}

    def _hand_over(self, team: dict[str, Any], old: str, new: str) -> None:
        store = self.store
        store.set_team_role(team["id"], new, "leader")
        vices = sum(1 for m in store.team_members(team["id"]) if m["role"] == "vice")
        store.set_team_role(team["id"], old, "vice" if vices < vice_cap(team["level"]) else "member")
        store.log(team["id"], old, "transfer", 0, other=new)
        store.team_event(team["id"], old, "transfer", new)

    # ------------------------------------------------------------ settings

    def team_settings(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        store = self.store
        team, _mine = self._my_team(viewer, ("leader", "vice"))
        values: dict[str, Any] = {}
        if "name" in data:
            name = " ".join(str(data["name"]).split())
            if not TEAM_NAME.fullmatch(name):
                raise self.error(400, "团队名称需要 2–16 个字（不能有 < > & §）")
            if store.team_name_taken(name, team["id"]):
                raise self.error(409, "已经有同名的团队")
            values.update(name=name, name_key=name.casefold())
        if "notice" in data:
            notice = str(data["notice"])
            if len(notice) > 10000:
                raise self.error(400, "公告最多 10000 个字")
            values["notice"] = notice
        if "joinMode" in data:
            if data["joinMode"] not in JOIN_MODES:
                raise self.error(400, "加入方式无效")
            values["join_mode"] = data["joinMode"]
        if "approval" in data:
            if not isinstance(data["approval"], bool):
                raise self.error(400, "加入审批只能是开或关")
            values["approval"] = int(data["approval"])
        if "joinCondition" in data:
            text = str(data["joinCondition"])[:2000]
            try:
                parse_condition(text)
            except ValueError as error:
                raise self.error(400, str(error)) from error
            values["join_condition"] = text
        if values.get("join_mode", team["join_mode"]) == "condition" and \
                not parse_condition(values.get("join_condition", team["join_condition"])):
            raise self.error(400, "选择“满足条件才能加入”时要写加入条件")
        if values:
            store.update_team(team["id"], **values)
        return {"ok": True, **self.team_admin(viewer)}

    async def team_avatar_upload(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        team, _mine = self._my_team(viewer, ("leader", "vice"))
        body = data.get("_body")
        if not isinstance(body, (bytes, bytearray)) or not body:
            raise self.error(400, "请选择图片")
        try:
            full, thumb = await asyncio.to_thread(self._avatar_images, bytes(body))
        except ValueError as error:
            raise self.error(400, str(error)) from error
        self.store.update_team(team["id"], avatar=full, thumb=thumb)
        return {"ok": True, **self.team_admin(viewer)}

    @staticmethod
    def _avatar_images(data: bytes) -> tuple[bytes, bytes]:
        """A square crop, at most 1000×1000, and the 100×100 thumbnail (both PNG)."""
        from PIL import Image

        try:
            with Image.open(io.BytesIO(data)) as source:
                if source.width > 8192 or source.height > 8192:
                    raise ValueError("图片太大")
                image = source.convert("RGBA")
        except ValueError:
            raise
        except Exception as error:   # noqa: BLE001
            raise ValueError("无法读取这张图片") from error
        side = min(image.size)
        left, top = (image.width - side) // 2, (image.height - side) // 2
        square = image.crop((left, top, left + side, top + side))
        full = square.resize((1000, 1000), Image.Resampling.LANCZOS) if side > 1000 else square
        thumb = square.resize((100, 100), Image.Resampling.LANCZOS)
        out_full, out_thumb = io.BytesIO(), io.BytesIO()
        full.save(out_full, "PNG", optimize=True)
        thumb.save(out_thumb, "PNG", optimize=True)
        return out_full.getvalue(), out_thumb.getvalue()

    # ------------------------------------------------------------ coins

    def _coins(self):
        jcoin = self.module.jcoin()
        if jcoin is None:
            raise self.error(404, "没有安装代币模块（module_jcoin）")
        return jcoin

    @staticmethod
    def _amount(raw: Any) -> int:
        if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
            raise ValueError("金额必须是正整数")
        return raw

    def contribute(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        jcoin = self._coins()
        team, _mine = self._my_team(viewer)
        try:
            amount = self._amount(data.get("amount"))
        except ValueError as error:
            raise self.error(400, str(error)) from error
        tax = jcoin.tax_for(amount)
        try:
            jcoin.spend(viewer.name, amount, "team_contribute", other=team["name"], note=f"税 {tax}" if tax else "")
        except jcoin.BalanceError as error:
            raise self.error(409, str(error)) from error
        try:
            self.store.contribute(team["id"], viewer.name, amount, amount - tax, 2_147_483_647)
        except ValueError as error:
            jcoin.grant(viewer.name, amount, "team_contribute", other=team["name"], note="退回")
            raise self.error(409, str(error)) from error
        return {"ok": True, "tax": tax, "received": amount - tax, **self.team_board(viewer)}

    def upgrade(self, viewer: Any) -> dict[str, Any]:
        self._coins()
        team, _mine = self._my_team(viewer, ("leader", "vice"))
        if team["level"] >= self.options.team_max_level:
            raise self.error(409, f"已经是最高等级（{self.options.team_max_level}）")
        cost = self.options.team_upgrade_cost * team["level"]
        try:
            self.store.take_from_pool(team["id"], cost, viewer.name, "upgrade", note=f"{team['level']} → {team['level'] + 1} 级")
        except ValueError as error:
            raise self.error(409, f"升级需要贡献库里有 {cost}：{error}") from error
        self.store.update_team(team["id"], level=team["level"] + 1)
        return {"ok": True, **self.team_admin(viewer)}

    def subsidy(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        jcoin = self._coins()
        team, _mine = self._my_team(viewer, ("leader", "vice"))
        member = self._member(team, data.get("name"))
        try:
            amount = self._amount(data.get("amount"))
        except ValueError as error:
            raise self.error(400, str(error)) from error
        tax = jcoin.tax_for(amount)
        try:
            self.store.take_from_pool(team["id"], amount, viewer.name, "subsidy", other=member["name"],
                                      note=f"税 {tax}" if tax else "")
        except ValueError as error:
            raise self.error(409, str(error)) from error
        try:
            jcoin.grant(member["name"], amount - tax, "team_subsidy", other=team["name"])
        except jcoin.BalanceError as error:
            self.store.put_back(team["id"], amount, viewer.name, f"补助 {member['name']} 失败")
            raise self.error(409, str(error)) from error
        return {"ok": True, "tax": tax, **self.team_admin(viewer)}

    def delete_log(self, viewer: Any, team: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
        """Only owners delete pool log lines (they are kept log_days at most anyway)."""
        if not self.social_admin(viewer):
            raise self.error(403, "贡献库的使用记录只有 owner 可以删除")
        ids = data.get("ids")
        if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, int) for i in ids)):
            raise self.error(400, "格式错误")
        removed = self.store.delete_pool_log(team["id"], ids)
        self.audit(viewer, "social.team", detail={"team": team["name"], "logDeleted": removed})
        return {"ok": True, "removed": removed, "log": self._log_rows(team["id"])}

    # ------------------------------------------------------------ inactive leaders

    async def check_inactive_leaders(self) -> None:
        """A leader without any activity (website, joining a server) for inactive_days is
        moved out of the team; the vice leader, else the member, who contributed most leads."""
        store = self.module.store
        if store is None:
            return
        limit = time.time() - self.options.team_inactive_days * 86400
        website = self.module.website()
        for listed in store.teams():
            team = store.team(listed["id"])
            while True:
                members = store.team_members(team["id"])
                leader = next((m for m in members if m["role"] == "leader"), None)
                if leader is None or len(members) <= 1:
                    break
                seen = store.last_active(leader["name"])
                if website is not None and hasattr(website, "online_sessions"):
                    seen = max(seen, website.online_sessions(leader["name"]))
                seen = max(seen, leader["joined"])
                if seen >= limit:
                    break
                others = [m for m in members if m["role"] != "leader"]
                successor = max(others, key=lambda m: (m["role"] == "vice", m["contributed"], -m["joined"]))
                store.set_team_role(team["id"], successor["name"], "leader")
                store.remove_team_member(team["id"], leader["name"], team["channel_id"])
                store.log(team["id"], "系统", "inactive", 0, other=successor["name"],
                          note=f"{leader['name']} {self.options.team_inactive_days} 天没有活动，已移出")
                store.team_event(team["id"], "系统", "inactive", successor["name"],
                                 f"{leader['name']} {self.options.team_inactive_days} 天没有活动，已移出，由 {successor['name']} 接任")
                self.module.context.logger.info("团队「%s」：队长 %s 长期没有活动，已转让给 %s", team["name"],
                                                leader["name"], successor["name"])
