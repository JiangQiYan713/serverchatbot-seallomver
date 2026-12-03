"""message-format: the plugin lays out the whole line for Matrix."""
import unittest

from app.matrix.formatting import plugin_layout
from app.matrix.mentions import LAYOUT_AVATAR, LAYOUT_SERVER, MentionTarget, layout_content

A, S = LAYOUT_AVATAR, LAYOUT_SERVER


class LayoutTest(unittest.TestCase):
    def test_plugin_layout_is_sanitised_and_optional(self) -> None:
        self.assertIsNone(plugin_layout({"message": {"plain": "x"}}))
        plain, html = plugin_layout({"message": {"layout": {
            "plain": "**x**", "html": '<b>x</b><img src="https://evil">',
        }}})
        self.assertEqual(("**x**", "<b>x</b>"), (plain, html))
        self.assertEqual(("y", None), plugin_layout({"message": {"layout": {"plain": "y"}}}))

    def test_markers_are_filled_in(self) -> None:
        content = layout_content(
            f"{A}[{S}]**Steve**: hi", f"{A}[<span data-mx-color=\"#FFAA00\">{S}</span>]<b>Steve</b>: hi",
            "生存<服>", "Steve", "mxc://example.org/face", "emote",
        )
        self.assertEqual("[生存<服>]**Steve**: hi", content["body"])
        self.assertTrue(content["formatted_body"].startswith("<img data-mx-emoticon"))
        self.assertIn('<span data-mx-color="#FFAA00">生存&lt;服&gt;</span>', content["formatted_body"])

    def test_plain_only_without_avatar_or_styles(self) -> None:
        content = layout_content(f"{A}[{S}]<Steve> hi", None, "S1", "Steve", None, "text")
        self.assertEqual({"msgtype": "m.text", "body": "[S1]<Steve> hi", "m.mentions": {}}, content)

    def test_mentions_are_linked_in_text_only(self) -> None:
        target = MentionTarget("Alex", "@alex:example.org")
        content = layout_content(
            f"[{S}]Steve: hi @alex", f"[{S}]<b>Steve</b>: hi @alex",
            "S1", "Steve", None, "text", [target], "hi @alex",
        )
        self.assertEqual({"user_ids": ["@alex:example.org"]}, content["m.mentions"])
        self.assertIn('<a href="https://matrix.to/#/@alex:example.org">@alex</a>', content["formatted_body"])
        # Template text cannot trigger a mention on its own.
        content = layout_content(
            "@alex says", None, "S1", "Steve", None, "text", [target], "hello",
        )
        self.assertEqual({}, content["m.mentions"])


if __name__ == "__main__":
    unittest.main()
