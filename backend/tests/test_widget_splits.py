"""2.12.0-beta.4 (module_MCwebsite): a widget split into several: saved layouts get the new widgets once, below the old."""
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcwebsite.widgets.catalog import Widget, merge_saved, normalise_settings

OLD = Widget("social_team_admin", "团队-设置", "player", min_w=3, min_h=3, w=5, h=5)
NEW = [Widget("social_team_notice", "团队-公告", "player", min_w=3, min_h=3, w=5, h=5, split_from="social_team_admin"),
       Widget("social_team_pool", "团队-贡献库", "player", min_w=3, min_h=3, w=4, h=4, split_from="social_team_admin")]
OTHER = Widget("server", "服务器概况", "guest", min_w=3, min_h=2, w=4, h=3)


def layout(*items, order=None):
    tab = {"id": "home", "name": "首页", "hidden": False, "widgets": list(items)}
    if order:
        tab["order"] = order
    return {"tabs": [tab], "gap": True, "share": {"hidden": False}}


class WidgetSplitTest(unittest.TestCase):
    def test_placed_once_below_the_old_widget(self) -> None:
        visible = [OLD, *NEW, OTHER]
        raw = {"sessionsPlaced": True, "layout": layout(
            {"id": "social_team_admin", "x": 2, "y": 0, "w": 6, "h": 5, "gap": None},
            {"id": "server", "x": 2, "y": 5, "w": 4, "h": 3, "gap": None}, order=["social_team_admin", "server"])}
        tab = normalise_settings(raw, visible)["layout"]["tabs"][0]
        at = {w["id"]: (w["x"], w["y"], w["w"], w["h"]) for w in tab["widgets"]}
        self.assertEqual((2, 5, 6, 5), at["social_team_notice"])       # right below, as wide as the old one
        self.assertEqual((2, 10, 6, 4), at["social_team_pool"])         # then the next one, in their order
        self.assertEqual(14, at["server"][1])                           # what was below moved down
        self.assertEqual(["social_team_admin", "social_team_notice", "social_team_pool", "server"], tab["order"])
        # saved: offered once; removing one afterwards is the player's choice
        saved = merge_saved(raw, {"layout": layout({"id": "social_team_admin", "x": 0, "y": 0, "w": 5, "h": 5, "gap": None})}, visible)
        self.assertEqual(["social_team_admin>social_team_notice", "social_team_admin>social_team_pool"], saved["splitsPlaced"])
        again = normalise_settings(saved, visible)["layout"]["tabs"][0]
        self.assertEqual(["social_team_admin"], [w["id"] for w in again["widgets"]])

    def test_nothing_without_the_old_widget_or_when_already_there(self) -> None:
        visible = [OLD, *NEW, OTHER]
        raw = {"sessionsPlaced": True, "layout": layout({"id": "server", "x": 0, "y": 0, "w": 4, "h": 3, "gap": None})}
        self.assertEqual(["server"], [w["id"] for w in normalise_settings(raw, visible)["layout"]["tabs"][0]["widgets"]])
        raw = {"sessionsPlaced": True, "layout": layout(
            {"id": "social_team_admin", "x": 0, "y": 0, "w": 5, "h": 5, "gap": None},
            {"id": "social_team_pool", "x": 5, "y": 0, "w": 4, "h": 4, "gap": None})}
        ids = [w["id"] for w in normalise_settings(raw, visible)["layout"]["tabs"][0]["widgets"]]
        self.assertEqual(1, ids.count("social_team_pool"))
        self.assertIn("social_team_notice", ids)


if __name__ == "__main__":
    unittest.main()
