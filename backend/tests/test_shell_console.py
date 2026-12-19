import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.console import main as console
from app.core.layout import Layout
from tests.test_shell_modules_binding_migration import LEGACY_CONFIG


class FakeCore:
    instances = []

    def __init__(self, settings, layout, console_raw=None):
        self.settings, self.layout = settings, layout
        self.update_checker = mock.Mock()
        self.http_routes = mock.Mock()
        self.stopped = False
        FakeCore.instances.append(self)

    async def run(self):
        try:
            await asyncio.Event().wait()
        finally:
            self.stopped = True

    def status_lines(self):
        return ["ok"]

    def module_summary_lines(self):
        return []

    def console_help(self):
        return []

    def spawn(self, coroutine):
        return asyncio.ensure_future(coroutine)

    async def run_console_command(self, command):
        return command == "demo"


class ConsoleLoopTest(unittest.IsolatedAsyncioTestCase):
    async def test_reload_then_migrate_then_stop(self) -> None:
        FakeCore.instances.clear()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config.yml").write_text(LEGACY_CONFIG, encoding="utf-8")
            layout = Layout.detect(root)
            settings, raw = console.load_settings(layout)
            queue_holder = {}
            real_queue = asyncio.Queue

            def make_queue():
                queue = real_queue()
                queue_holder["q"] = queue
                return queue

            with mock.patch.object(console, "BotCore", FakeCore), \
                    mock.patch.object(console.sys, "stdin", None), \
                    mock.patch.object(console.asyncio, "Queue", make_queue):
                task = asyncio.create_task(console._run(layout, settings, raw))
                await asyncio.sleep(0.05)
                queue = queue_holder["q"]
                for command in ("status", "demo", "reload", "migrate dataandconfig",
                                "migrate dataandconfig confirm"):
                    queue.put_nowait(command)
                    await asyncio.sleep(0.1)
                for _ in range(100):  # migration runs in a thread
                    if len(FakeCore.instances) == 3:
                        break
                    await asyncio.sleep(0.05)
                self.assertTrue((root / "DataAndConfig" / "config_console.yml").is_file())
                self.assertTrue(FakeCore.instances[-1].layout.split)
                # reload and migrate each started a fresh core
                self.assertEqual(3, len(FakeCore.instances))
                self.assertTrue(all(core.stopped for core in FakeCore.instances[:-1]))
                queue.put_nowait("stop")
                self.assertEqual(0, await asyncio.wait_for(task, 5))

    async def test_reload_with_broken_config_keeps_running(self) -> None:
        FakeCore.instances.clear()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.yml"
            config.write_text(LEGACY_CONFIG, encoding="utf-8")
            layout = Layout.detect(root)
            settings, raw = console.load_settings(layout)
            queue = asyncio.Queue()
            config.write_text("matrix: [broken", encoding="utf-8")
            with mock.patch.object(console, "BotCore", FakeCore):
                task = asyncio.create_task(console._session(layout, settings, raw, queue))
                queue.put_nowait("reload")
                await asyncio.sleep(0.1)
                self.assertFalse(task.done())
                self.assertFalse(FakeCore.instances[0].stopped)
                queue.put_nowait("stop")
                self.assertEqual(("stop", None), await asyncio.wait_for(task, 5))


if __name__ == "__main__":
    unittest.main()
