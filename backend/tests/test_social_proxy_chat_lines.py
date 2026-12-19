"""2.7.3: public-channel lines from the proxy edition carry only the message (no "name: " in front)."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path

from module_social import rich
from module_social.store import PUBLIC_CHANNEL, SocialStore


class PluginLineTest(unittest.TestCase):
    def test_proxy_prefix_removed(self):
        html, plain = rich.plugin_line({"player": "Steve", "text": "hi <3", "line": "Steve: hi <3"})
        self.assertEqual("hi <3", plain)
        self.assertEqual("hi &lt;3", html)

    def test_paper_format_kept(self):
        # a server's own chat-format is shown as the server formats it
        self.assertEqual("[VIP] hi", rich.plugin_line({"player": "Steve", "text": "hi", "line": "[VIP] hi"})[1])
        self.assertEqual("hi", rich.plugin_line({"player": "Steve", "text": "hi", "line": "hi"})[1])
        self.assertEqual("<b>Steve: hi</b>", rich.plugin_line(
            {"player": "Steve", "text": "hi", "line": "Steve: hi", "html": "<b>Steve: hi</b>"})[0])


class StoredLinesTest(unittest.TestCase):
    def test_old_lines_cleaned_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "social.db"
            store = SocialStore(path)
            proxy = store.add_message(PUBLIC_CHANNEL, "Steve", "game", "Steve: a &amp; b", "Steve: a & b",
                                      extra={"text": "a & b"})
            own = store.add_message(PUBLIC_CHANNEL, "Alex", "game", "Alex: x", "Alex: x", extra={"text": "y"})
            web = store.add_message(PUBLIC_CHANNEL, "Steve", "text", "Steve: z", "Steve: z", extra={"text": "z"})
            store.close()
            db = sqlite3.connect(path)
            db.execute("PRAGMA user_version = 0")   # as written by 1.7.2
            db.commit()
            db.close()
            store = SocialStore(path)
            rows = {r[0]: (r[1], r[2]) for r in store.db.execute("SELECT id, plain, html FROM messages")}
            self.assertEqual(("a & b", "a &amp; b"), rows[proxy])
            self.assertEqual(("Alex: x", "Alex: x"), rows[own])
            self.assertEqual(("Steve: z", "Steve: z"), rows[web])
            self.assertEqual(1, store.db.execute("PRAGMA user_version").fetchone()[0])
            store.close()


if __name__ == "__main__":
    unittest.main()
