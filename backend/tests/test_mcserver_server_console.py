"""2.6.1: backend console `server list|create|modify|remove` (module_MCserver 1.8.0)."""
# ruff: noqa: I001
import hashlib
import re
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.support import build_core, module
from tests.test_mcserver_unbound_scope import settings
from tests.test_shell_modules_binding_migration import FakeMatrixClient

from module_mcserver.core.shared import LOGGER


class ClosingSocket:
    def __init__(self) -> None:
        self.closed = None

    async def close(self, code: int, reason: str) -> None:
        self.closed = (code, reason)


class ServerConsoleTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.core = build_core(settings(root), root)
        self.core.matrix_client = FakeMatrixClient()
        self.mc = module(self.core, "MCserver")
        # the module registers "server" while it is set up
        self.assertIn("server", self.core.console_commands)

    def tearDown(self) -> None:
        self.mc.database.close()
        self.core.database.close()
        self.directory.cleanup()

    async def run_command(self, line: str) -> str:
        with self.assertLogs(LOGGER, "INFO") as logs:
            self.assertTrue(await self.core.run_console_command(line))
        return "\n".join(record.getMessage() for record in logs.records)

    async def test_create_with_and_without_token(self) -> None:
        out = await self.run_command("server create survival 生存服 main")
        token = re.search(r"token：([0-9a-f]{64})", out).group(1)
        server = self.mc.database.get_server("survival")
        self.assertEqual(("生存服", "main", True), (server.display_name, server.relay_group, server.enabled))
        self.assertEqual(hashlib.sha256(token.encode()).hexdigest(), server.token_hash)
        out = await self.run_command('server create lobby "Lobby Server" main my-own-token-123456')
        self.assertNotIn("token：", out)
        self.assertEqual(hashlib.sha256(b"my-own-token-123456").hexdigest(), self.mc.database.get_server("lobby").token_hash)
        self.assertEqual("Lobby Server", self.mc.database.get_server("lobby").display_name)
        self.assertIn("已经登记过了", await self.run_command("server create lobby 另一个 main"))
        self.assertIn("至少 16 个字符", await self.run_command("server create x 名称 main short"))
        self.assertIn("id 只能包含", await self.run_command("server create 坏/id 名称 main"))
        self.assertIsNone(self.mc.database.get_server("x"))

    async def test_group_on_create_and_modify(self) -> None:
        out = await self.run_command("server create creative 创造服 build")
        self.assertEqual("build", self.mc.database.get_server("creative").relay_group)
        self.assertIn("bridge.relay-group 写成 build", out)
        self.assertIn("不会转发到 Matrix 房间", out)
        # the group comes before the token; "group=main" works too
        await self.run_command("server create lobby 大厅 group=main lobby-token-1234567")
        lobby = self.mc.database.get_server("lobby")
        self.assertEqual(("main", hashlib.sha256(b"lobby-token-1234567").hexdigest()), (lobby.relay_group, lobby.token_hash))
        self.assertIn("互通组不能为空", await self.run_command("server create x 名称 group="))
        self.assertIn("需要写明互通组", await self.run_command("server create x 名称"))
        self.assertIn("需要写明互通组", await self.run_command("server create x 名称 main tok-1234567890123 extra"))
        self.assertIsNone(self.mc.database.get_server("x"))
        out = await self.run_command("server modify creative group main")
        self.assertEqual("main", self.mc.database.get_server("creative").relay_group)
        self.assertIn("从 build 改为 main", out)
        self.assertNotIn("不会转发到 Matrix 房间", out)
        self.assertIn("没有登记服务器", await self.run_command("server modify nope group main"))

    async def test_list(self) -> None:
        self.assertIn("还没有登记服务器", await self.run_command("server list"))
        await self.run_command("server create survival 生存服 main")
        await self.run_command("server create lobby 大厅 main")
        self.mc.servers["lobby"] = ClosingSocket()
        out = await self.run_command("server list")
        self.assertIn("已登记 2 台", out)
        self.assertRegex(out, r"lobby  大厅  main  在线")
        self.assertRegex(out, r"survival  生存服  main  离线  从未连接")
        self.assertIn("用法", await self.run_command("server what"))

    async def test_modify_name_and_token(self) -> None:
        await self.run_command("server create survival 生存服 main")
        await self.run_command('server modify survival name "新 生存服"')
        self.assertEqual("新 生存服", self.mc.database.get_server("survival").display_name)
        # the plugin's hello no longer renames it
        self.mc.database.update_server_hello("survival", "插件名", None)
        self.assertEqual("新 生存服", self.mc.database.get_server("survival").display_name)
        await self.run_command("server modify survival name -")
        self.assertEqual("插件名", self.mc.database.get_server("survival").display_name)

        socket = ClosingSocket()
        self.mc.servers["survival"] = socket
        out = await self.run_command("server modify survival token")
        token = re.search(r"新 token：([0-9a-f]{64})", out).group(1)
        self.assertEqual(hashlib.sha256(token.encode()).hexdigest(), self.mc.database.get_server("survival").token_hash)
        self.assertEqual((4001, "Token changed"), socket.closed)
        await self.run_command("server modify survival token another-token-123456")
        self.assertEqual(hashlib.sha256(b"another-token-123456").hexdigest(),
                         self.mc.database.get_server("survival").token_hash)
        self.assertIn("没有登记服务器", await self.run_command("server modify nope name x"))

    async def test_remove_needs_confirm(self) -> None:
        await self.run_command("server create survival 生存服 main")
        socket = ClosingSocket()
        self.mc.servers["survival"] = socket
        out = await self.run_command("server remove survival")
        self.assertIn("server remove survival confirm", out)
        self.assertIsNotNone(self.mc.database.get_server("survival"))
        self.assertIsNone(socket.closed)
        await self.run_command("server remove survival confirm")
        self.assertIsNone(self.mc.database.get_server("survival"))
        self.assertEqual((4001, "Server removed"), socket.closed)
        self.assertIn("没有登记服务器", await self.run_command("server remove survival confirm"))


if __name__ == "__main__":
    unittest.main()
