#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Guard controls; there is no real X server, pointer, or session here."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import test_output_panel as panel
import test_panel_retirement as retirement


class PanelGuardTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.session.compositor.poll.return_value = None
        self.session.compositor.pid = 21
        self.session.wait.side_effect = lambda label, probe: probe()
        self.session.display._used = True
        self.output = dict(name="winit", make="Marshmallow", model="Nested", width=800, height=640,
                           primary=True, scale=1)
        self.session.msg.return_value = dict(ok=True, outputs=[self.output])
        self.replies = {"search": "37", "getwindowpid": "21", "getwindowfocus": "37",
                        "getwindowgeometry": "X=4\nY=6\nWIDTH=800\nHEIGHT=640",
                        "getmouselocation": "WINDOW=37\nX=24\nY=33"}
        self.sent = []

        def run(command, *args):
            if command in ("click", "mousemove"):
                self.sent.append((command, *args))
            return self.replies.get(command)

        self.session.display._run.side_effect = run

    def click(self, again="[0,800,640,20,27]"):
        with patch.object(panel, "ipc", side_effect=["[0,800,640,20,27]", again]), \
                patch.object(panel, "check_pair"):
            panel.click(self.session, (), 0)

    def test_one_private_click_uses_measured_position_and_window(self):
        self.click()
        self.assertEqual(self.sent, [("mousemove", "--window", "37", "20", "27"), ("click", "1")])

    def test_no_input_on_wrong_backend_focus_pid_or_output(self):
        for prop, value in (("getwindowpid", "33"), ("getwindowfocus", "81"), ("search", "37\n40")):
            with patch.dict(self.replies, {prop: value}), self.assertRaises(AssertionError):
                self.click()
        self.output["scale"] = 1.25
        with self.assertRaises(AssertionError):
            self.click()
        self.assertEqual(self.sent, [])

    def test_no_click_on_changed_target_or_missed_pointer(self):
        for reply in ("waiting", "[0,800,640,40,27]", "[1,800,640,20,27]"):
            with self.assertRaises(AssertionError):
                self.click(reply)
        self.replies["getmouselocation"] = "WINDOW=81\nX=24\nY=33"
        with self.assertRaises(AssertionError):
            self.click()
        self.assertNotIn(("click", "1"), self.sent)

    def test_old_chip_observation_can_only_delay_initial_card_lookup(self):
        old = "[0,800,640,20,27]"
        self.assertIsNone(panel.point(old, 1, waiting=True))
        with self.assertRaises(AssertionError):
            panel.point(old, 1)

    def test_reject_malformed_or_outside_coordinates(self):
        for reply in ("[false,800,640,20,27]", "[0,800,640,20,640]", "[0,800,640,-1,27]", "{}"):
            with self.assertRaises(AssertionError):
                panel.point(reply, 0)

    def test_observer_staged_once_does_not_issue_actions(self):
        with TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            source = Path(panel.__file__).resolve().parents[1] / "companion-shell/ScreenShell.qml"
            target = work / source.name
            target.write_bytes(source.read_bytes())
            with patch.object(panel, "prepare", return_value=({}, None, work / "shell.qml")):
                panel.stage(work, {}, False)
                self.assertEqual(target.read_text().count("function panelProbe("), 1)
                for verb in ("openPage(", "closeSheet(", "runAction(", ".click("):
                    self.assertNotIn(verb, panel.PROBE + panel.WITNESS)
                with self.assertRaises(AssertionError):
                    panel.stage(work, {}, False)


class RetirementGuardTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock(display=None)
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.session.work = root = Path(work.name)
        self.session.env = dict(XDG_RUNTIME_DIR=str(root / "runtime"),
                                DBUS_SESSION_BUS_ADDRESS=f"unix:path={root}/bus", WAYLAND_DISPLAY="mm-recovery")
        self.screens = [dict(name=f"HEADLESS-{i + 1}", x=i * 800, y=0, width=800, height=600)
                        for i in range(2)]
        self.rows = [dict(screen, primary=i == 0, scale=1, make="Marshmallow", model="Headless")
                     for i, screen in enumerate(self.screens)]
        self.session.msg.return_value = dict(ok=True, outputs=self.rows)
        self.session.wait.side_effect = lambda label, probe: probe()

    def test_wrong_primary_offset_scale_or_backend_rejected(self):
        self.assertEqual(retirement.outputs(self.session, 2), self.screens)
        for key, value in (("name", "HEADLESS-1"), ("x", 0), ("scale", 1.25),
                           ("primary", True), ("model", "Native KMS")):
            with patch.dict(self.rows[1], {key: value}), self.assertRaises(AssertionError):
                retirement.outputs(self.session, 2)

    def test_retirement_needs_positive_survivor_and_correct_editor_output(self):
        name = "HEADLESS-1"
        current = [name, self.screens[:1], [[panel.EDITOR_ID, name]]]
        with patch.object(retirement, "ipc", return_value=json.dumps(current)):
            self.assertTrue(retirement.shell_screens(self.session, self.screens[:1], 0))
        for reply in (None, ["HEADLESS-2", *current[1:]], [name, self.screens, current[2]],
                      [name, current[1], [[panel.EDITOR_ID, "HEADLESS-2"]]], [name, current[1], []]):
            with patch.object(retirement, "ipc", return_value=json.dumps(reply) if reply else None):
                self.assertFalse(retirement.shell_screens(self.session, self.screens[:1], 0))

    def test_both_panels_must_report_the_same_topology(self):
        screens = self.screens
        replies = [json.dumps([screen["name"], screens, [[panel.EDITOR_ID, "HEADLESS-2"]]])
                   for screen in screens]
        for second, expected in ((None, False), (replies[0], False), (replies[1], True)):
            with patch.object(retirement, "ipc", side_effect=[replies[0], second]):
                self.assertEqual(retirement.shell_screens(self.session, screens, 1), expected)

    def test_wrong_draft_or_straddling_window_cannot_pass(self):
        draft = Mock(edits=1)
        draft.proc.pid = 23
        draft.proc.poll.return_value = None
        row = dict(app_id=panel.EDITOR_ID, title="Draft/23/1/ready;", minimized=False,
                   scratchpad=False, x=820, width=220, y=20, height=200)
        self.session.msg.side_effect = lambda verb: (dict(ok=True, windows=[row]) if verb == "windows"
                                                     else dict(ok=True, outputs=self.rows))
        with patch.object(retirement, "check_pair"), patch.object(retirement, "shell_screens", return_value=True):
            self.assertEqual(retirement.observe(self.session, (), draft, 2, 1), self.screens)
            for key, value in (("title", "Draft/23/0/ready;"), ("x", 790), ("minimized", True), ("height", 0)):
                with patch.dict(row, {key: value}), self.assertRaises(AssertionError):
                    retirement.observe(self.session, (), draft, 2, 1)

    def test_lost_ack_is_not_replayed_and_other_sessions_are_rejected(self):
        with patch.object(retirement, "check_pair"):
            for key in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
                with patch.dict(self.session.env, {key: "other"}), self.assertRaises(AssertionError):
                    retirement.advance(self.session, (), 5, (18, 20))
            self.assertFalse(list(self.session.work.iterdir()))
            self.session.wait.side_effect = RuntimeError("timeout")
            with self.assertRaises(RuntimeError):
                retirement.advance(self.session, (), 5, (18, 20))
            gate = self.session.work / "panel-5"
            self.assertEqual(gate.read_text(), "18 20")
            with self.assertRaises(AssertionError):
                retirement.advance(self.session, (), 5, (18, 20))
            gate.rename(gate.with_suffix(".done"))
            with self.assertRaises(AssertionError):
                retirement.advance(self.session, (), 5, (18, 20))

    def test_measured_motion_must_be_rechecked_before_button(self):
        self.rows.pop()
        old = "[0,800,600,19,27]"
        for reply in (old, "waiting", "[0,800,600,19,28]"):
            with patch.object(retirement, "advance") as events, patch.object(retirement, "ipc", side_effect=[old, reply]), \
                    patch.object(retirement, "shell_screens", return_value=True):
                if reply == old:
                    retirement.click(self.session, (), 0, self.screens[:1])
                else:
                    with self.assertRaises(AssertionError):
                        retirement.click(self.session, (), 0, self.screens[:1])
                self.assertEqual([call.args[2:] for call in events.call_args_list],
                                 [(4, (19, 27)), (5, (19, 27))] if reply == old else [(4, (19, 27))])

    def card(self, events, samples, *, after_motion=True):
        screens = self.screens[:1]
        name = screens[0]["name"]
        fresh = json.dumps([name, screens, [[panel.EDITOR_ID, name]]])
        roster = iter([fresh, fresh if after_motion is True else after_motion])
        points = iter(samples)
        self.session.msg.return_value = dict(ok=True, outputs=self.rows[:1])

        def wait(label, probe):
            for _ in samples:
                value = probe()
                if value:
                    return value
            raise RuntimeError("never settled")

        def ipc(session, method, *, target):
            self.assertEqual(target, "dock-HEADLESS-1")
            return next({"panelProbe": points, "panelScreens": roster}[method])

        self.session.wait.side_effect = wait
        with patch.object(retirement, "advance", side_effect=lambda *args: events.append(args[2:])), \
                patch.object(retirement, "ipc", side_effect=ipc):
            retirement.click(self.session, (), 1, screens)

    def test_only_consecutive_ready_card_samples_allow_motion(self):
        first, final = "[1,800,600,24,40]", "[1,800,600,30,46]"
        for transient in ("waiting", None, "[0,800,600,10,10]"):
            events = []
            self.card(events, [first, transient, first, final, final, final])
            self.assertEqual(events, [(6, (30, 46)), (7, (30, 46))])
        events = []
        with self.assertRaisesRegex(RuntimeError, "never settled"):
            self.card(events, [first, final] * 3)
        self.assertEqual(events, [])

    def test_card_after_motion_never_retries_or_clicks_a_replacement(self):
        current = "[1,800,600,24,40]"
        for changed, reason in ((None, "missing panelProbe"), ("waiting", "no longer ready"),
                                ("[1,800,600,25,40]", "measured point changed"),
                                ("[0,800,600,24,40]", "unexpected panel target")):
            events = []
            with self.assertRaisesRegex(AssertionError, reason):
                self.card(events, [current, current, changed, current])
            self.assertEqual(events, [(6, (24, 40))])

    def test_card_after_motion_rejects_missing_or_stale_survivor(self):
        current = "[1,800,600,24,40]"
        name = self.screens[0]["name"]
        editor = [[panel.EDITOR_ID, name]]
        for changed, reason in ((None, "missing panelScreens"),
                                (["HEADLESS-2", self.screens[:1], editor], "wrong panel owner"),
                                ([name, self.screens, editor], "screen roster"),
                                ([name, self.screens[:1], []], "editor row")):
            events = []
            with self.assertRaisesRegex(AssertionError, "editor card before click: .*" + reason):
                self.card(events, [current] * 3, after_motion=json.dumps(changed) if changed else None)
            self.assertEqual(events, [(6, (24, 40))])


if __name__ == "__main__":
    unittest.main()
