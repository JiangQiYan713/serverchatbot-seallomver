"""2.12.0-beta.1: features split out of module_MCwebsite (perf, plugins, export, birthday, LANlink) take their
data from website.db once, leave it there, keep their URLs and widget ids, and read the old settings."""
import sqlite3
import time
from pathlib import Path
from dataclasses import replace
from datetime import date

from tests.support import module
import tests.test_web_basics as base

LEGACY = """
CREATE TABLE perf_samples (server_id TEXT NOT NULL, at REAL NOT NULL, data TEXT NOT NULL);
CREATE TABLE export_jobs (id TEXT PRIMARY KEY, name_key TEXT NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0, step TEXT NOT NULL DEFAULT '', created REAL NOT NULL, started REAL, finished REAL,
    expires REAL, file TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, password_mode TEXT NOT NULL,
    contents TEXT NOT NULL DEFAULT '[]', formats TEXT NOT NULL DEFAULT '[]', error TEXT NOT NULL DEFAULT '');
CREATE TABLE birthdays (name_key TEXT PRIMARY KEY, name TEXT NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL,
    public INTEGER NOT NULL DEFAULT 1, updated REAL NOT NULL);
CREATE TABLE birthday_greetings (name_key TEXT NOT NULL, server TEXT NOT NULL, date TEXT NOT NULL,
    PRIMARY KEY (name_key, server, date));
CREATE TABLE birthday_gifts (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, servers TEXT NOT NULL DEFAULT '[]',
    commands TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, updated REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE TABLE lan_links (id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL UNIQUE, label TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '', scheme TEXT NOT NULL, host TEXT NOT NULL, port INTEGER NOT NULL,
    path TEXT NOT NULL DEFAULT '/', access TEXT NOT NULL DEFAULT 'player', isolate INTEGER NOT NULL DEFAULT 1,
    sort INTEGER NOT NULL DEFAULT 0, updated_by TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL DEFAULT 0);
"""


class SplitMigrationTest(base.WebsiteTest):
    for _name in [n for n in dir(base.WebsiteTest) if n.startswith("test_")]:
        locals()[_name] = None     # only the tests below
    del _name

    async def before_start(self) -> None:
        """What module_MCwebsite 2.11 left: rows in website.db and a finished package in exports/."""
        folder = module(self.core, "MCwebsite").context.data_dir
        folder.mkdir(parents=True, exist_ok=True)
        today, now = date.today(), time.time()
        connection = sqlite3.connect(folder / "website.db")
        with connection:
            connection.executescript(LEGACY)
            connection.executemany("INSERT INTO perf_samples VALUES (?, ?, ?)",
                                   [("survival", now - 120, '{"tps":19.9}'), ("survival", now - 60, '{"tps":20.0}')])
            connection.execute("INSERT INTO export_jobs (id, name_key, name, status, created, finished, expires, file, "
                               "size, password_mode, contents, formats) VALUES ('job1', 'steve', 'Steve', 'done', ?, ?, ?, "
                               "'job1.zip', 3, 'generated', '[\"account\"]', '[\"json\"]')", (now - 300, now - 200, now + 3600))
            connection.execute("INSERT INTO birthdays VALUES ('alex', 'Alex', ?, ?, 1, ?)", (today.month, today.day, now))
            connection.execute("INSERT INTO birthday_gifts VALUES (7, '蛋糕', '[]', 'give {player} cake 1', 1, ?, 'boss')", (now,))
            connection.execute("INSERT INTO birthday_greetings VALUES ('alex', 'survival', ?)", (today.isoformat(),))
            connection.execute("INSERT INTO lan_links (id, slug, label, scheme, host, port, path, access) "
                               "VALUES (3, 'Ab3dEf6hIj', 'UPS', 'http', '192.168.1.20', 80, '/', 'player')")
        connection.close()
        (folder / "exports").mkdir()
        (folder / "exports" / "job1.zip").write_bytes(b"zip")
        # the split layout: the shell copied each example to config_<name>.yml (the tests' layout hands out the
        # examples themselves, which must stay untouched)
        for name in ("birthday", "export"):
            context = module(self.core, name).context
            own = Path(self.directory.name) / f"config_{name}.yml"
            own.write_text(context.config_path.read_text(encoding="utf-8"), encoding="utf-8")
            context.config_path = own
        # settings an admin had in config_MCwebsite.yml (the split modules' own files start as the examples)
        config = module(self.core, "MCwebsite").context.config
        config["birthdays"] = {**(config.get("birthdays") or {}), "title": "&a生日快乐 & 祝福", "upcoming_days": 9}
        config["export"] = {**(config.get("export") or {}), "enabled": False}

    async def test_old_data_moves_once_and_stays(self) -> None:
        perf, export = module(self.core, "perf"), module(self.core, "export")
        birthday, lanlink = module(self.core, "birthday"), module(self.core, "LANlink")
        self.assertEqual(2, len(perf.store.samples("survival", 0)))
        job = export.store.export_job("job1")
        self.assertEqual(("done", "job1.zip"), (job["status"], job["file"]))
        self.assertEqual(b"zip", (export.queue.folder / "job1.zip").read_bytes())          # the package moved along
        self.assertEqual("Alex", birthday.store.birthday("alex")["name"])
        self.assertEqual(7, birthday.store.birthday_gift(7)["id"])
        self.assertTrue(birthday.store.greeted("alex", "survival", date.today().isoformat()))   # no second greeting
        self.assertEqual("UPS", lanlink.store.lan_link_by_slug("Ab3dEf6hIj")["label"])     # same slug: same /lan/ URL
        # website.db keeps its rows (a step back to 2.11 still finds them)
        website = self.web.website_api
        self.assertEqual((2, 1, 1, 1), tuple(website.legacy_count(t) for t in
                                             ("perf_samples", "export_jobs", "birthdays", "lan_links")))
        self.assertEqual(0, website.legacy_count("no_such_table"))
        # starting again copies nothing twice
        for split in (perf, export, birthday, lanlink):
            await split.stop()
            await split.start()
        self.assertEqual(2, len(perf.store.samples("survival", 0)))
        self.assertEqual(1, len(birthday.store.birthdays()))
        self.assertEqual(1, len(lanlink.store.lan_links()))
        # the old URLs and widget ids answer from the modules (exports: switched off by before_start's settings)
        export._options = replace(export.options, enabled=True)
        await self.login("steve", "pw-steve")
        _, data, _ = await self.call("GET", "/api/exports")
        self.assertEqual(["job1"], [j["id"] for j in data["jobs"]])
        _, widget, _ = await self.call("GET", "/api/widget/birthday")
        self.assertEqual([("Alex", 0)], [(c["name"], c["inDays"]) for c in widget["coming"]])
        _, links, _ = await self.call("GET", "/api/widget/links")
        self.assertEqual(["UPS"], [link["label"] for link in links["links"]])
        self.assertRegex(links["links"][0]["url"], r"^/lan/[0-9a-f]{32}/Ab3dEf6hIj/$")

    async def test_old_settings_without_an_own_config_file(self) -> None:
        birthday, export, perf = module(self.core, "birthday"), module(self.core, "export"), module(self.core, "perf")
        for split in (birthday, export, perf):
            split._options = None          # as with no config_<name>.yml: config_MCwebsite.yml's old sections
        self.web.app.options = replace(self.web.app.options, birthdays_upcoming_days=7, birthdays_gift_role="owner",
                                       export_keep_seconds=2 * 3600, perf_interval_seconds=120)
        self.assertEqual((7, "owner"), (birthday.options.upcoming_days, birthday.options.gift_role))
        self.assertEqual(2 * 3600, export.options.keep_seconds)
        self.assertEqual(120, perf.options.interval_seconds)

    async def test_a_missing_module_is_named(self) -> None:
        await module(self.core, "LANlink").stop()
        await self.login("boss", "pw-boss")
        status, data, _ = await self.call("POST", "/api/links", {"label": "x"})
        self.assertEqual(404, status)
        self.assertIn("module_LANlink", data["error"])
        self.assertNotIn("links", [w["id"] for w in (await self.call("GET", "/api/me"))[1]["widgets"]])
        status, data, _ = await self.call("GET", "/api/nothing-here")
        self.assertEqual((404, "没有这个接口"), (status, data["error"]))

    async def test_old_sections_are_written_into_the_new_files_once(self) -> None:
        birthday, export = module(self.core, "birthday"), module(self.core, "export")
        self.assertEqual(("&a生日快乐 & 祝福", 9), (birthday.options.title, birthday.options.upcoming_days))
        self.assertFalse(export.options.enabled)                     # a site that had exports off keeps them off
        text = birthday.context.config_path.read_text(encoding="utf-8")
        self.assertIn('title: "&a生日快乐 & 祝福"', text)
        self.assertIn("# 文字里的 {player} 换成玩家名", text)                 # the comments stay
        self.assertIn("enabled: false", export.context.config_path.read_text(encoding="utf-8"))
        # once: later edits of config_MCwebsite.yml no longer reach the module's own file
        module(self.core, "MCwebsite").context.config["birthdays"]["title"] = "changed"
        await birthday.stop()
        await birthday.start()
        self.assertNotIn("changed", birthday.context.config_path.read_text(encoding="utf-8"))
        await self.login("steve", "pw-steve")
        self.assertEqual(404, (await self.call("GET", "/api/exports"))[0])

    async def test_the_examples_are_never_written(self) -> None:
        """In the single-config layout the shell hands a module its own example: nothing is written there."""
        perf = module(self.core, "perf")
        self.assertTrue(perf.context.config_path.name.endswith(".example.yml"))
        before = perf.context.config_path.read_text(encoding="utf-8")
        (perf.context.data_dir / "adopted-config_MCwebsite.txt").unlink(missing_ok=True)
        module(self.core, "MCwebsite").context.config["performance"] = {"enabled": False}
        self.assertIsNone(self.web.website_api.adopt_section(perf.context, "performance", True))
        self.assertEqual(before, perf.context.config_path.read_text(encoding="utf-8"))

