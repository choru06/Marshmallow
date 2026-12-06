"""Protocol logic tests without a session bus or input method."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion-shell"))
import kimpanel_bridge as panel


class KimpanelProtocolTests(unittest.TestCase):
    def test_bounded_rows_preserve_original_indices(self):
        self.assertEqual(panel.candidate_rows([""], []), [])
        rows = panel.candidate_rows(["", "1"] + ["2"] * 40, ["aux", "한글"] + ["x" * 300] * 40)
        self.assertEqual(len(rows), 32)
        self.assertEqual(rows[1], {"index": 1, "label": "1", "text": "한글"})
        self.assertEqual(len(rows[-1]["text"]), 256)

    def test_bounded_text_keeps_emoji_and_jamo_clusters_whole(self):
        family = "\U0001F468‍\U0001F469‍\U0001F467"
        self.assertEqual(panel.bounded("a" * 253 + family), "a" * 253)
        self.assertEqual(panel.bounded("a" * 254 + "❤️"), "a" * 254 + "❤️")
        self.assertEqual(panel.bounded("a" * 255 + "❤️"), "a" * 255)
        self.assertEqual(panel.bounded("a" * 255 + "한"), "a" * 255)
        self.assertEqual(panel.bounded("a" * 255 + "\U0001F44D\U0001F3FD"), "a" * 255)
        self.assertEqual(panel.bounded("한" * 300), "한" * 256)
        self.assertEqual(panel.bounded("한", 2), "")

    def test_only_visible_current_candidate_can_be_selected(self):
        rows = panel.candidate_rows(["", "1"], ["aux", "한"])
        payload = {"action": "select", "revision": 4, "index": 1}
        self.assertTrue(panel.valid_action(payload, 4, True, rows, False, False))
        self.assertFalse(panel.valid_action(payload, 5, True, rows, False, False))
        self.assertFalse(panel.valid_action(payload, 4, False, rows, False, False))
        self.assertFalse(panel.valid_action({**payload, "index": 0}, 4, True, rows, False, False))
        self.assertFalse(panel.valid_action({**payload, "index": True}, 4, True, rows, False, False))
        self.assertFalse(panel.valid_action({"action": "Exit", "revision": 4}, 4, True, rows, True, True))
        self.assertTrue(panel.valid_action({"action": "next", "revision": 4}, 4, True, rows, False, True))

    def test_page_and_selection_commands_consume_revision_before_dispatch(self):
        for action in ("prev", "next", "select"):
            with self.subTest(action=action):
                rows = panel.candidate_rows(["1"], ["한"])
                state = {"revision": 4, "lookup": True, "rows": rows, "cursor": 0,
                         "previous": True, "following": True}
                payload = {"action": action, "revision": 4, "index": 0}
                self.assertEqual(panel.consume_lookup_action(payload, state), action)
                self.assertEqual(state["revision"], 5)
                self.assertEqual(state["rows"], [])
                self.assertFalse(state["previous"])
                self.assertFalse(state["following"])
                self.assertEqual(state["lookup"], action != "select")
                self.assertIsNone(panel.consume_lookup_action(payload, state))
                self.assertIsNone(panel.consume_lookup_action({**payload, "revision": 5}, state))

    def test_status_label(self):
        self.assertEqual(panel.method_label("/Fcitx/im:Hangul:icon:description:menu,label=한"), "한")
        self.assertEqual(panel.method_label("/Fcitx/im:English:icon::menu"), "English")
        self.assertEqual(panel.method_label("/Fcitx/other:Other"), "")

    def test_utf16_budget_for_supplementary_characters(self):
        for char in ('😀', '𠀀'):
            with self.subTest(char=char):
                self.assertEqual(panel.bounded(char * 129), char * 128)
                self.assertEqual(panel.bounded('한' * 255 + char), '한' * 255)
                self.assertEqual(panel.bounded('한' * 254 + char), '한' * 254 + char)

    def test_utf16_boundary_preserves_existing_cluster_rules(self):
        for cluster in ('👨‍👩‍👧', '👍🏽', '❤️', '한'):
            with self.subTest(cluster=cluster):
                units = len(cluster.encode('utf-16-le')) // 2
                prefix = '한' * (256 - units)
                self.assertEqual(panel.bounded(prefix + cluster + 'x'), prefix + cluster)
                self.assertEqual(panel.bounded(prefix + '한' + cluster), prefix + '한')

    def test_candidate_fields_fit_qml_limits_without_losing_indices(self):
        rows = panel.candidate_rows(['😀' * 11, '2'], ['𠀀' * 129, '한글'])
        for row in rows:
            self.assertLessEqual(len(row['label'].encode('utf-16-le')) // 2, 20)
            self.assertLessEqual(len(row['text'].encode('utf-16-le')) // 2, 256)
        self.assertEqual(rows[0], {'index': 0, 'label': '😀' * 10, 'text': '𠀀' * 128})
        self.assertEqual(rows[1], {'index': 1, 'label': '2', 'text': '한글'})
        self.assertTrue(panel.valid_action({'action': 'select', 'revision': 1, 'index': 1}, 1, True, rows, False, False))

    def test_method_label_fits_qml_limit(self):
        self.assertEqual(panel.method_label('/Fcitx/im:Emoji:icon:description:menu,label=' + '😀' * 13), '😀' * 12)


if __name__ == "__main__":
    unittest.main()
