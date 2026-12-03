"""AuthMe password changes from the website.

* ``POST /api/password`` — a player changes their own password with the old one.
* ``POST /api/admin/password`` — an OP / owner sets anyone's password; changing
  an OP's or owner's password needs an owner.

Both go to the authentication server's plugin (AuthMe's own password rules
apply), are written to the sensitive-operation log and log the account out
of the website everywhere else.
"""
from __future__ import annotations

import time
from typing import Any

from aiohttp import web

from ..core.http import PLAYER_NAME, ApiError
from ..core.records import rank

RULE_MESSAGES = {
    "PASSWORD_LENGTH": "密码长度不符合服务器要求",
    "PASSWORD_IS_USERNAME": "密码不能与游戏名相同",
    "PASSWORD_UNSAFE": "这个密码太常见，请换一个",
    "PASSWORD_CHARACTERS": "密码包含服务器不允许的字符",
    "PASSWORD_MATCH_ERROR": "两次输入的密码不一致",
}


class PasswordRoutes:
    """AuthMe password changes."""

    def _password_server(self) -> dict[str, Any]:
        if not self.options.password_change:
            raise ApiError(403, "本站未开放修改密码")
        possible, reason = self.login_state()
        if not possible:
            raise ApiError(503, reason)
        server = self.auth_server()
        assert server is not None
        return server

    def _check_new_password(self, name: str, password: Any) -> str:
        if not isinstance(password, str) or not password or len(password) > 256:
            raise ApiError(400, "请输入新密码")
        if len(password) < self.options.password_min_length:
            raise ApiError(400, f"新密码至少 {self.options.password_min_length} 个字符")
        if password.casefold() == name.casefold():
            raise ApiError(400, "密码不能与游戏名相同")
        return password

    async def _change(self, server: dict[str, Any], data: dict[str, Any]) -> None:
        result = await self._request(server["serverId"], "web.password.change", data, timeout=20)
        if result.get("changed"):
            return
        if result.get("reason") == "old_password":
            raise ApiError(401, "旧密码错误")
        raise ApiError(400, RULE_MESSAGES.get(str(result.get("rule", "")), "新密码不符合服务器的密码规则"))

    async def change_own_password(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        server = self._password_server()
        data = await self._json(request)
        old = data.get("old")
        if not isinstance(old, str) or not old:
            raise ApiError(400, "请输入旧密码")
        new = self._check_new_password(session.name, data.get("new"))
        if old == new:
            raise ApiError(400, "新密码不能与旧密码相同")
        ip = self.client_ip(request)
        since = time.time() - self.options.failure_window_seconds
        if self.store.failures(account=session.name, since=since) >= self.options.max_failures_account:
            raise ApiError(429, f"失败次数过多，请 {self.options.failure_window_seconds // 60} 分钟后再试")
        try:
            async with self._login_lock:
                await self._change(server, {"player": session.name, "oldPassword": old, "newPassword": new})
        except ApiError as error:
            if error.status == 401:
                self.store.record_login(ip, session.name, False)
            self.store.audit(session.name, session.role, "password.self", target=session.name,
                             server=server["serverId"], ip=ip, ok=False, detail={"error": error.message})
            raise
        self.store.audit(session.name, session.role, "password.self", target=session.name,
                         server=server["serverId"], ip=ip)
        logged_out = self.store.delete_sessions_for(session.name, keep_hash=session.token_hash)
        return web.json_response({"ok": True, "loggedOutSessions": logged_out})

    async def change_password_as_admin(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        if rank(session.role) < rank("op"):
            raise ApiError(404, "没有这个功能")
        server = self._password_server()
        data = await self._json(request)
        target = str(data.get("player", "")).strip()
        if not PLAYER_NAME.fullmatch(target):
            raise ApiError(400, "玩家名无效")
        new = self._check_new_password(target, data.get("new"))
        info = await self._request(server["serverId"], "web.player", {"player": target})
        target_role = self._role_for({**info, "name": target})
        ip = self.client_ip(request)
        if target.casefold() != session.name.casefold() and rank(target_role) >= rank("op") \
                and session.role != "owner":
            self.store.audit(session.name, session.role, "password.admin", target=target,
                             server=server["serverId"], ip=ip, ok=False, detail={"error": "需要 owner 权限"})
            raise ApiError(403, "修改 OP 或 owner 的密码需要 owner 权限")
        try:
            await self._change(server, {"player": target, "newPassword": new})
        except ApiError as error:
            self.store.audit(session.name, session.role, "password.admin", target=target,
                             server=server["serverId"], ip=ip, ok=False, detail={"error": error.message})
            raise
        self.store.audit(session.name, session.role, "password.admin", target=target,
                         server=server["serverId"], ip=ip)
        keep = session.token_hash if target.casefold() == session.name.casefold() else ""
        logged_out = self.store.delete_sessions_for(target, keep_hash=keep)
        return web.json_response({"ok": True, "loggedOutSessions": logged_out})
