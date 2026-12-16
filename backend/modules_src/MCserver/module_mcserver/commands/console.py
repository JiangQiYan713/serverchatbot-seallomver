"""Backend console: server create / list / modify / remove (1.8.0)."""
from __future__ import annotations

import hashlib
import secrets
import shlex
import uuid

from ..core.shared import LOGGER, SERVER_ID_PATTERN

USAGE = (
    "用法：",
    "  server list",
    "  server create <id> <名称> <互通组> [token]",
    "                                         互通组必填（与插件的 bridge.relay-group 相同，通常是 main）；",
    "                                         不填 token 则随机生成（只显示这一次）",
    "  server modify <id> name <新名称>       名称含空格时加引号；写 - 恢复为插件自己报的名称",
    "  server modify <id> token [新token]     不填则随机生成；旧 token 立即失效",
    "  server modify <id> group <互通组>",
    "  server remove <id> confirm",
    "  server group                           列出互通组和名称",
    "  server group <互通组> <名称>            互通组的显示名称（网页公共频道等），写 - 恢复为互通组本身",
)
MIN_TOKEN = 16
MAX_NAME = 64
GROUP_PREFIX = "group="


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class ServerConsole:
    """``server`` in the backend console: register, list, rename, rotate tokens, remove."""

    def _say(self, *lines: str) -> None:
        for line in lines:
            LOGGER.info("%s", line)

    async def _server_console(self, args: str) -> None:
        try:
            words = shlex.split(args)
        except ValueError as error:
            self._say(f"参数有误：{error}")
            return
        action = words[0].lower() if words else "list"
        rest = words[1:]
        if action == "list" and not rest:
            self._server_list()
        elif action == "create" and len(rest) in (3, 4):
            # <id> <name> <group> [token]; "group=main" is accepted for the group too
            group = rest[2][len(GROUP_PREFIX):] if rest[2].lower().startswith(GROUP_PREFIX) else rest[2]
            self._server_create(rest[0], rest[1], group, rest[3] if len(rest) == 4 else None)
        elif action == "create":
            self._say("server create 需要写明互通组：server create <id> <名称> <互通组> [token]"
                      f"（后台的互通组是 {self.context.relay_group}）")
        elif action == "modify" and len(rest) >= 2 and rest[1].lower() in {"name", "token", "group"}:
            if rest[1].lower() == "name" and len(rest) == 3:
                self._server_rename(rest[0], rest[2])
            elif rest[1].lower() == "group" and len(rest) == 3:
                self._server_regroup(rest[0], rest[2])
            elif rest[1].lower() == "token" and len(rest) in (2, 3):
                await self._server_token(rest[0], rest[2] if len(rest) == 3 else None)
            else:
                self._say(*USAGE)
        elif action == "group" and not rest:
            for group in self.relay_groups():
                mark = "（后台 / Matrix）" if group["matrix"] else ""
                self._say(f"  {group['id']}{mark}  名称：{group['name']}  服务器：{'、'.join(group['servers']) or '无'}")
        elif action == "group" and len(rest) == 2:
            try:
                self.rename_relay_group(rest[0], "" if rest[1] == "-" else rest[1])
            except ValueError as error:
                self._say(str(error))
            else:
                self._say(f"互通组 {rest[0]} 的名称：{self.relay_group_name(rest[0])}")
        elif action == "remove" and len(rest) in (1, 2):
            await self._server_remove(rest[0], len(rest) == 2 and rest[1].lower() == "confirm")
        else:
            self._say(*USAGE)

    def _server_list(self) -> None:
        servers = self.database.all_servers()
        if not servers:
            self._say("还没有登记服务器。用 server create <id> <名称> 登记。")
            return
        self._say(f"已登记 {len(servers)} 台服务器（id / 名称 / 互通组 / 状态 / 上次连接）：")
        for server in servers:
            if not server.enabled:
                state = "已停用"
            elif server.server_id in self.servers:
                state = "在线" + ("（代理）" if self._is_proxy(server.server_id) else "")
                proxy = self._proxied_by(server.server_id)
                if proxy:
                    state += f"（在代理 {proxy} 之后）"
            else:
                state = "离线"
            name = server.display_name + ("（手动命名）" if server.display_name_override else "")
            self._say(f"  {server.server_id}  {name}  {server.relay_group}  {state}  {server.last_seen or '从未连接'}")

    def _check_token(self, token: str) -> bool:
        if len(token) < MIN_TOKEN or any(ch.isspace() for ch in token):
            self._say(f"token 至少 {MIN_TOKEN} 个字符，不能有空格。")
            return False
        return True

    def _check_group(self, group: str) -> bool:
        if not group or len(group) > MAX_NAME or any(ch.isspace() for ch in group):
            self._say(f"互通组不能为空、不能有空格，最长 {MAX_NAME} 字符。")
            return False
        return True

    def _group_note(self, group: str) -> None:
        if group != self.context.relay_group:
            self._say(f"注意：互通组 {group} 与后台的互通组 {self.context.relay_group} 不同，"
                      "这台服务器的聊天只与同组服务器互通，不会转发到 Matrix 房间。")

    def _server_create(self, server_id: str, name: str, group: str, token: str | None = None) -> None:
        if not SERVER_ID_PATTERN.fullmatch(server_id):
            self._say("id 只能包含字母、数字、点、下划线或连字符，最长 64 字符。")
            return
        name = name.strip()
        if not name or len(name) > MAX_NAME:
            self._say(f"名称不能为空，最长 {MAX_NAME} 字符。")
            return
        if self.database.get_server(server_id) is not None:
            self._say(f"服务器 {server_id} 已经登记过了；改名或换 token 用 server modify。")
            return
        group = group.strip()
        if not self._check_group(group):
            return
        generated = token is None
        if generated:
            token = secrets.token_hex(32)
        elif not self._check_token(token):
            return
        self.database.save_server(server_id, name, _hash(token), group, enabled=True)
        self._say(f"已登记服务器 {server_id}（{name}，互通组 {group}）。")
        if generated:
            self._say(f"token：{token}",
                      "请立即保存这个 token，填进插件 config.yml 的 bridge.token；后台只保存它的哈希，之后无法再查看。")
        self._say(f"插件 config.yml 的 bridge.server-id 要写成 {server_id}，bridge.relay-group 写成 {group}。")
        self._group_note(group)

    def _server_rename(self, server_id: str, name: str) -> None:
        server = self.database.get_server(server_id)
        if server is None:
            self._say(f"没有登记服务器 {server_id}。")
            return
        name = name.strip()
        clear = name == "-"
        if not clear and (not name or len(name) > MAX_NAME):
            self._say(f"名称不能为空，最长 {MAX_NAME} 字符。")
            return
        self.database.admin_update_server(server_id, "display_name_override", None if clear else name,
                                          "console", f"console:{uuid.uuid4()}", "rename")
        updated = self.database.get_server(server_id)
        shown = updated.display_name if updated else name
        self._say(f"{server_id} 的名称已恢复为插件报的名称：{shown}" if clear
                  else f"{server_id} 的名称已改为 {shown}（插件 config.yml 的 server-name 不再覆盖它；写 - 可恢复）。")

    def _server_regroup(self, server_id: str, group: str) -> None:
        server = self.database.get_server(server_id)
        if server is None:
            self._say(f"没有登记服务器 {server_id}。")
            return
        group = group.strip()
        if not self._check_group(group):
            return
        self.database.admin_update_server(server_id, "relay_group", group, "console", f"console:{uuid.uuid4()}",
                                          "regroup")
        self._say(f"{server_id} 的互通组已从 {server.relay_group} 改为 {group}"
                  f"（插件 config.yml 的 bridge.relay-group 也请改成 {group}，否则日志会提示不一致）。")
        self._group_note(group)

    async def _server_token(self, server_id: str, token: str | None) -> None:
        if self.database.get_server(server_id) is None:
            self._say(f"没有登记服务器 {server_id}。")
            return
        generated = token is None
        if generated:
            token = secrets.token_hex(32)
        elif not self._check_token(token):
            return
        self.database.rotate_server_token(server_id, _hash(token))
        await self._close_server(server_id, "Token changed")
        self._say(f"{server_id} 的 token 已更换，旧 token 立即失效（当前连接已断开）。")
        if generated:
            self._say(f"新 token：{token}", "请立即保存，填进该服插件 config.yml 的 bridge.token，然后执行 /matrixbridge reload。")

    async def _server_remove(self, server_id: str, confirmed: bool) -> None:
        server = self.database.get_server(server_id)
        if server is None:
            self._say(f"没有登记服务器 {server_id}。")
            return
        if not confirmed:
            self._say(f"将删除服务器 {server_id}（{server.display_name}）的登记：它的插件将无法再连接；"
                      "玩家绑定和历史记录保留。确认请输入：",
                      f"  server remove {server_id} confirm")
            return
        if not hasattr(self.database, "delete_server"):
            self._say("删除服务器需要后台外壳 2.6.1 或更新版本；旧版本可以用 python -m app.admin set-enabled 停用它。")
            return
        await self._close_server(server_id, "Server removed")
        self.database.delete_server(server_id)
        if server_id in self.proxy_servers:
            await self._proxy_disconnected(server_id)
        if self.database.get_setting(f"proxy_servers:{server_id}"):
            self.database.set_setting(f"proxy_servers:{server_id}", "")
        self._say(f"已删除服务器 {server_id} 的登记。")

    async def _close_server(self, server_id: str, reason: str) -> None:
        websocket = self.servers.get(server_id)
        if websocket is not None:
            try:
                await websocket.close(code=4001, reason=reason)
            except Exception:
                LOGGER.debug("关闭 %s 的连接失败", server_id, exc_info=True)
