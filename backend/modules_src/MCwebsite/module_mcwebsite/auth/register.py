"""/api/register: a new AuthMe account from the website (login.allow_register).

The page first teaches the three AuthMe commands (/reg, /login,
/changepassword) and asks which one to use when; only with every answer right
(and the password typed twice) is the account created. The limits are AuthMe's
own, read by the plugin from plugins/AuthMe/config.yml on the authentication
server (registration on/off, name length and characters, maxRegPerIp counted
for the visitor's IP, restricted names, countries, password rules); the plugin
saves the account through AuthMe itself, so it works whatever database AuthMe
uses (also while AuthMe holds it open).
"""
from __future__ import annotations

import time
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, PLAYER_NAME, ApiError
from .password import RULE_MESSAGES

REGISTER_ATTEMPTS_PER_HOUR = 10
FEATURE = "web_register"

# question → (text, the right answer); every question offers the same four commands
QUESTIONS = (
    ("register", "第一次进入服务器、还没有账号时，在聊天栏输入什么注册？", "register"),
    ("login", "已经注册过，以后每次进入服务器时输入什么登录？", "login"),
    ("change", "想修改密码时输入什么？", "changepassword"),
)
REFUSALS = {
    "disabled": "服务器没有开放注册",
    "name_length": "游戏名长度不符合服务器要求",
    "name_chars": "游戏名含有服务器不允许的字符",
    "taken": "这个游戏名已经注册过了，请直接登录",
    "restricted": "这个游戏名只能从指定的 IP 注册和登录",
    "ip_limit": "你的 IP 注册的账号数已达到服务器上限",
    "country": "服务器不允许你所在的国家或地区注册",
}


def commands(second: str) -> dict[str, str]:
    """The command forms for AuthMe's settings.registration.secondArg."""
    register = "/reg <密码> <再输一次密码>" if second == "CONFIRMATION" else (
        "/reg <密码> [邮箱，可不填]" if second == "EMAIL_OPTIONAL" else "/reg <密码>")
    return {"register": register, "login": "/login <密码>（也可以写 /l <密码>）",
            "changepassword": "/changepassword <旧密码> <新密码>", "unregister": "/unregister <密码>"}


class RegisterRoutes:
    """Registration from the website."""

    def _register_server(self) -> dict[str, Any]:
        if not self.options.allow_register:
            raise ApiError(403, "本站未开放网页注册，请在游戏里用 /reg 注册")
        possible, reason = self.login_state()
        if not possible:
            raise ApiError(503, reason)
        server = self.auth_server()
        assert server is not None
        if FEATURE not in server["features"]:
            raise ApiError(503, f"{server['displayName']} 的插件版本过旧（网页注册需要 2.3.0+），请在游戏里注册")
        return server

    async def register_info(self, request: web.Request) -> web.StreamResponse:
        """GET: the lesson, the questions and the server's limits."""
        server = self._register_server()
        rules = await self._request(server["serverId"], "web.register.rules", {})
        forms = commands(str(rules.get("secondArg", "CONFIRMATION")))
        return web.json_response({
            "enabled": bool(rules.get("enabled")), "reason": str(rules.get("reason", "")),
            "server": server["displayName"], "commands": forms,
            "rules": {k: rules.get(k) for k in ("minName", "maxName", "minPassword", "maxPassword", "maxPerIp")},
            # the answers are no secret: the page tells right from wrong at once (the server checks again)
            "questions": [{"id": qid, "text": text, "answer": answer,
                           "options": [{"value": key, "text": form} for key, form in forms.items()]}
                          for qid, text, answer in QUESTIONS],
        })

    async def register(self, request: web.Request) -> web.StreamResponse:
        server = self._register_server()
        data = await self._json(request)
        ip = self.client_ip(request)
        since = time.time() - 3600
        if self.store.failures(account="register:" + ip, since=since) >= REGISTER_ATTEMPTS_PER_HOUR:
            raise ApiError(429, "注册尝试太频繁，请一小时后再试")
        answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
        if any(answers.get(qid) != answer for qid, _text, answer in QUESTIONS):
            raise ApiError(400, "还有命令题没答对，请先看一遍上面的说明")
        name = str(data.get("name", "")).strip()
        password, confirm = data.get("password"), data.get("confirm")
        if not PLAYER_NAME.fullmatch(name):
            raise ApiError(400, "请输入游戏名（字母、数字、下划线）")
        if not isinstance(password, str) or not password or len(password) > 256:
            raise ApiError(400, "请输入密码")
        if password != confirm:
            raise ApiError(400, "两次输入的密码不一致")
        self.store.record_login(ip, "register:" + ip, False)   # counts toward the hourly limit
        async with self._login_lock:
            result = await self._request(server["serverId"], "web.register",
                                         {"player": name, "password": password, "ip": ip}, timeout=20)
        if not result.get("registered"):
            reason = str(result.get("reason", ""))
            message = str(result.get("message") or "") or RULE_MESSAGES.get(reason) or REFUSALS.get(reason) \
                or "服务器拒绝了注册"
            self.store.audit(name, "guest", "account.register", server=server["serverId"], ip=ip, ok=False,
                             detail={"error": message})
            raise ApiError(409 if reason in ("taken", "ip_limit") else 400, message)
        canonical = str(result.get("name") or name)
        self.store.audit(canonical, "guest", "account.register", target=canonical, server=server["serverId"], ip=ip)
        LOGGER.info("网页注册：%s（%s）", canonical, ip)
        return web.json_response({"ok": True, "name": canonical})
