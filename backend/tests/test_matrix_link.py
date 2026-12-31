"""2.12.0-beta.23: Matrix connection failures are retried after 1, 2, 4, 8 … minutes; modules keep running."""
import asyncio
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nio import LoginResponse, WhoamiError, WhoamiResponse

from app.core.layout import Layout
from app.core.matrixlink import MAX_RETRY_MINUTES, next_retry_minutes
from tests.support import MODULES_SRC
from tests.test_shell_modules_binding_migration import settings


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class MatrixLinkTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def core(self, with_modules: bool = False, **changes):
        import os
        from app.core import BotCore

        os.environ["MATRIX_BRIDGE_MODULE_DIR"] = str(MODULES_SRC if with_modules else self.root / "none")
        try:
            core = BotCore(settings(self.root, **changes), Layout(self.root, False, self.root / "config.yml"))
        finally:
            os.environ.pop("MATRIX_BRIDGE_MODULE_DIR", None)
        return core

    def test_waiting_time_doubles(self) -> None:
        minutes, seen = 1, []
        for _ in range(6):
            seen.append(minutes)
            minutes = next_retry_minutes(minutes)
        self.assertEqual([1, 2, 4, 8, 16, 32], seen)
        self.assertEqual(MAX_RETRY_MINUTES, next_retry_minutes(MAX_RETRY_MINUTES))

    async def test_loop_retries_with_doubling_waits_and_resets(self) -> None:
        core = self.core()
        attempts, waits = [], []
        synced = asyncio.Event()
        stop = asyncio.Event()

        async def connect():
            attempts.append(1)
            if len(attempts) <= 3:
                raise RuntimeError("Matrix 登录失败: 502")
            return "token"

        async def wait(minutes):
            waits.append(minutes)
            self.assertFalse(core.matrix_connected)
            self.assertEqual("waiting", core.matrix_state["state"])
            self.assertIn("502", core.matrix_status_line())

        async def sync_forever(token):
            self.assertEqual("token", token)
            synced.set()
            await stop.wait()

        core._connect_matrix, core._wait_matrix_retry, core._sync_forever = connect, wait, sync_forever
        core._register_callbacks = mock.Mock()
        task = asyncio.create_task(core._matrix_loop())
        await asyncio.wait_for(synced.wait(), 5)
        self.assertEqual([1, 2, 4], waits)
        self.assertTrue(core.matrix_connected)
        self.assertEqual(("online", 0), (core.matrix_state["state"], core.matrix_state["failures"]))
        core._register_callbacks.assert_called_once()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        core.database.close()

    async def test_matrix_retry_skips_the_wait(self) -> None:
        core = self.core()
        self.assertFalse(core.retry_matrix_now())               # not waiting
        core.matrix_state["state"] = "waiting"
        waiting = asyncio.create_task(core._wait_matrix_retry(60))
        await asyncio.sleep(0)
        self.assertTrue(core.retry_matrix_now())
        await asyncio.wait_for(waiting, 2)                      # did not wait an hour
        core.database.close()

    async def test_offline_sends_fail_fast_and_rooms_answer_none(self) -> None:
        core = self.core()
        core.matrix_client.room_send = mock.AsyncMock()
        core.matrix_client.join = mock.AsyncMock()
        core.matrix_state["state"] = "waiting"
        with self.assertRaisesRegex(RuntimeError, "Matrix 未连接"):
            await core.send_room_content({"body": "hi", "msgtype": "m.text"}, use_command_thread=False)
        self.assertIsNone(await core.ensure_room("#other:example.org"))
        core.matrix_client.room_send.assert_not_called()
        core.matrix_client.join.assert_not_called()
        core.database.close()

    async def test_server_error_keeps_the_saved_session(self) -> None:
        core = self.core()
        core.database.set_setting("matrix_access_token", "saved")
        core.database.set_setting("matrix_device_id", "DEV")
        core.matrix_client.whoami = mock.AsyncMock(return_value=WhoamiError("Bad Gateway", "502"))
        core.matrix_client.login = mock.AsyncMock()
        with self.assertRaisesRegex(RuntimeError, "登录会话保留"):
            await core._authenticate_matrix()
        self.assertEqual("saved", core.database.get_setting("matrix_access_token"))
        core.matrix_client.login.assert_not_called()
        # an invalid token is still replaced by a new login
        core.matrix_client.whoami = mock.AsyncMock(return_value=WhoamiError("Unknown token", "M_UNKNOWN_TOKEN"))
        core.matrix_client.login = mock.AsyncMock(return_value=LoginResponse("@bot:example.org", "NEW", "fresh"))
        await core._authenticate_matrix()
        self.assertEqual("fresh", core.database.get_setting("matrix_access_token"))
        core.matrix_client.whoami = mock.AsyncMock(return_value=WhoamiResponse("@bot:example.org", "NEW", False))
        await core._authenticate_matrix()
        core.database.close()

    async def test_connection_attempt_fails_fast_and_restores_retries(self) -> None:
        core = self.core()
        seen = []

        async def auth():
            seen.append(core.matrix_client.config.max_timeouts)
            raise OSError("unreachable")
        core._authenticate_matrix = auth
        with self.assertRaises(OSError):
            await core._connect_matrix()
        self.assertEqual([1], seen)                               # no endless nio retries while connecting
        self.assertIsNone(core.matrix_client.config.max_timeouts)  # the sync loop keeps nio's own retrying
        core.database.close()

    async def test_modules_and_websocket_run_while_matrix_is_down(self) -> None:
        port = free_port()
        core = self.core(with_modules=True, ws_port=port)
        attempts = []

        async def connect():
            attempts.append(1)
            raise RuntimeError("Matrix 登录失败: 连接被拒绝")

        async def wait(minutes):
            await asyncio.sleep(3600)
        core._connect_matrix, core._wait_matrix_retry = connect, wait
        import os
        os.environ["MATRIX_BRIDGE_MODULE_DIR"] = str(MODULES_SRC)
        self.addCleanup(os.environ.pop, "MATRIX_BRIDGE_MODULE_DIR", None)
        task = asyncio.create_task(core.run())
        for _ in range(100):
            await asyncio.sleep(0.05)
            if attempts and core.modules and all(m.state != "loaded" for m in core.modules):
                break
        self.assertFalse(task.done())                             # the backend did not exit
        self.assertTrue(attempts)
        running = [m.source.name for m in core.modules if m.state == "running"]
        self.assertIn("MCserver", running)
        self.assertIn("MCwebsite", running)
        for _ in range(100):                                      # the WebSocket port opens
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                break
            except OSError:
                await asyncio.sleep(0.05)
        else:
            self.fail("WebSocket port not open")
        writer.close()
        await writer.wait_closed()
        self.assertIn("未连接", core.status_lines()[1])
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
