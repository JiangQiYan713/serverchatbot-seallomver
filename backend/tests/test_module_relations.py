"""2.12.0-beta.9: module relations (module.yml requires / optional / replaces, the release-notes marker,
the fallback table) and the feedback widget's module map (/api/feedback/modules)."""
# ruff: noqa: I001
import unittest

import yaml

import tests.support as support
from app.modules import relations

import tests.test_web_roles_owner_social as social_tests


class RelationsTest(unittest.TestCase):
    def test_manifest_notes_and_fallback(self) -> None:
        manifest = {"name": "x", "after": ["MCserver"], "requires": ["MCwebsite 2.1.0", {"name": "MCserver", "for": "连接"}],
                    "optional": "jcoin", "replaces": [{"name": "bad name"}, 5, "Ok 1.x"]}
        self.assertEqual({"requires": [{"name": "MCwebsite", "min": "2.1.0", "for": ""},
                                       {"name": "MCserver", "min": "", "for": "连接"}],
                          "optional": [{"name": "jcoin", "min": "", "for": ""}]}, relations.from_manifest(manifest))
        # nothing said: the repository's own modules are known, others fall back to `after`
        self.assertEqual(["MCwebsite"], [e["name"] for e in relations.from_manifest({"name": "jcoin"})["requires"]])
        self.assertEqual({"optional": [{"name": "MCserver", "min": "", "for": "加载顺序在它之后"}]},
                         relations.from_manifest({"name": "other", "after": "MCserver"}))
        self.assertEqual({}, relations.from_manifest({"name": "other"}))
        notes = "说明\n<!-- module-relations: requires=MCserver,MCwebsite@2.11.0-beta.9 optional=jcoin replaces= -->"
        self.assertEqual({"requires": [{"name": "MCserver", "min": "", "for": ""}, {"name": "MCwebsite", "min": "2.11.0-beta.9", "for": ""}],
                          "optional": [{"name": "jcoin", "min": "", "for": ""}]}, relations.from_notes("New", notes))
        self.assertEqual(relations.KNOWN["social"], relations.from_notes("social", "旧的发布说明"))

    def test_repository_modules_say_it_themselves(self) -> None:
        """Every module.yml in modules_src states its relations, matching the fallback table for old releases."""
        for folder in sorted(support.MODULES_SRC.iterdir()):
            if not (folder / "module.yml").is_file():
                continue
            manifest = yaml.safe_load((folder / "module.yml").read_text(encoding="utf-8"))
            self.assertTrue(any(k in manifest for k in relations.KINDS), folder.name)
            self.assertEqual(relations.fallback(manifest["name"]), relations.from_manifest(manifest), folder.name)


class ModuleMapTest(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def test_module_map(self) -> None:
        steve = await self.as_player("steve", elevate=False)
        app = self.web.app
        app.loaded_modules = lambda: [
            {"name": "MCserver", "version": "1.10.0", "state": "running", "relations": {}},
            {"name": "MCwebsite", "version": "2.11.0-beta.9", "state": "running",
             "relations": {"requires": [{"name": "MCserver", "min": "", "for": ""}]}},
            {"name": "jcoin", "version": "1.7.0-beta.2", "state": "failed"}]           # an old shell: no relations
        app.disabled_modules = lambda: [{"origin": "--fake", "name": "fake", "version": "1.1.0", "description": "",
                                         "relations": {"replaces": [{"name": "MCserver", "min": "", "for": ""}]}}]

        async def catalog():
            return [{"name": "MCwebsite", "version": "2.11.0-beta.9", "url": "u1", "relations": {}},
                    {"name": "jcoin", "version": "1.7.0", "url": "u2", "relations": relations.KNOWN["jcoin"]},
                    {"name": "social", "version": "1.8.1-beta.1", "url": "u3", "description": "社交",
                     "relations": relations.KNOWN["social"]}]
        app.module_catalog = catalog
        data = await self.api(steve, "GET", "/api/feedback/modules")
        found = {m["name"]: m for m in data["modules"]}
        self.assertEqual((True, ""), (data["catalog"], data["catalogError"]))
        self.assertEqual(["MCserver", "MCwebsite", "jcoin", "fake", "social"], list(found))
        self.assertEqual(("available", "", "1.8.1-beta.1"), (found["social"]["state"], found["social"]["version"], found["social"]["latest"]))
        self.assertEqual(("failed", "1.7.0", relations.KNOWN["jcoin"]),
                         (found["jcoin"]["state"], found["jcoin"]["latest"], found["jcoin"]["relations"]))
        self.assertEqual("disabled", found["fake"]["state"])

        async def broken():
            raise OSError("GitHub 不可用")
        app.module_catalog = broken
        data = await self.api(steve, "GET", "/api/feedback/modules")
        self.assertEqual((True, "GitHub 不可用"), (bool(data["catalogError"]), data["catalogError"]))
        self.assertNotIn("social", [m["name"] for m in data["modules"]])
        app.module_catalog = None                                                 # a shell before 2.12.0-beta.9
        self.assertFalse((await self.api(steve, "GET", "/api/feedback/modules"))["catalog"])
        anonymous = self.client()
        self.sessions.append(anonymous)
        await self.api(anonymous, "GET", "/api/feedback/modules", expect=401)


if __name__ == "__main__":
    unittest.main()
