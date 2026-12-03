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

    def test_status_label(self):
        self.assertEqual(panel.method_label("/Fcitx/im:Hangul:icon:description:menu,label=한"), "한")
        self.assertEqual(panel.method_label("/Fcitx/im:English:icon::menu"), "English")
        self.assertEqual(panel.method_label("/Fcitx/other:Other"), "")


if __name__ == "__main__":
    unittest.main()
