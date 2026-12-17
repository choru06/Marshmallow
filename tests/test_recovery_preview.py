#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run directly for all five managed Wayland trials, import for local controls."""
from contextlib import redirect_stdout
import fcntl
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import recovery_preview as preview


class PreviewUnitTests(unittest.TestCase):
    def setUp(self):
        # Simulated receipts must not resemble a live trial in the CI log.
        capture = redirect_stdout(io.StringIO())
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.session = Mock(display=None, control=self.work / "control")
        self.lock = self.work / "output.lock"
        self.lock.touch()
        self.row = dict(name="HEADLESS-1", make="Marshmallow", model="Headless",
                        transform="Normal", width=1200, height=800, x=0, y=0,
                        refresh_mhz=60000, scale=1, primary=True)
        self.session.msg.return_value = dict(ok=True, outputs=[self.row])

        def once(label, probe, **kwargs):
            result = probe()
            if not result:
                raise TimeoutError(label)
            return result

        self.session.wait.side_effect = once
        self.window = ("window",)
        self.layer = self.window + ("layer",)
        self.returned = self.layer + ("window",)

    def test_only_one_hook_in_a_staged_copy(self):
        source = Path(__file__).resolve().parents[1] / "companion-shell/shell.qml"
        staged = self.work / "shell.qml"
        original = source.read_text()
        staged.write_text(original)
        preview.instrument(staged)
        self.assertEqual(staged.read_text().count("function previewTest("), 1)
        self.assertEqual(staged.read_text().replace(preview.HOOK, ""), original)
        with self.assertRaises(AssertionError):
            preview.instrument(staged)
        staged.write_text(original * 2)
        with self.assertRaises(AssertionError):
            preview.instrument(staged)
        self.assertEqual(staged.read_text(), original * 2)

    @patch("recovery_preview.ipc")
    def test_no_mutation_on_wrong_output_or_display(self, ipc):
        for rows in ([], [self.row, self.row], [dict(self.row, name="eDP-1")],
                     [dict(self.row, scale=1.25)], [dict(self.row, scale=True)]):
            self.session.msg.return_value["outputs"] = rows
            with self.assertRaises(AssertionError):
                preview.exercise(self.session, (), decision="loss")
        self.session.display = Mock()
        self.session.msg.return_value["outputs"] = [self.row]
        with self.assertRaises(AssertionError):
            preview.exercise(self.session, (), decision="keep")
        ipc.assert_not_called()

    def test_detached_worker_must_release_private_transaction_lock(self):
        with self.lock.open("rb") as lease:
            fcntl.flock(lease, fcntl.LOCK_EX)
            self.assertTrue(preview.busy(self.session))
        self.assertFalse(preview.busy(self.session))

    @patch("recovery_preview.restart")
    @patch("recovery_preview.check_pair")
    @patch("recovery_preview.ipc")
    def test_pending_without_real_change_never_triggers_shell_loss(self, ipc, check, restart):
        self.session.focus_trace.side_effect = [self.window, self.layer]
        ipc.side_effect = ["opened", "original", "owned", "started", "pending"]
        with self.assertRaisesRegex(AssertionError, "not applied"):
            preview.exercise(self.session, (), decision="loss")
        restart.assert_not_called()
        self.assertEqual([call.args[-1] for call in ipc.call_args_list],
                         ["open", "state", "focus", "apply", "state"])

    @patch("recovery_preview.ipc")
    def test_untouched_has_no_sheet_or_output_request(self, ipc):
        self.session.focus_trace.return_value = self.window
        pair = object()
        self.assertIs(preview.exercise(self.session, pair, decision="untouched"), pair)
        ipc.assert_not_called()

    @patch("recovery_preview.check_pair")
    @patch("recovery_preview.ipc")
    def test_unchanged_close_needs_new_layer_then_new_window_without_apply(self, ipc, check):
        for end, ok in ((self.returned, True), (self.layer, False), (self.window, False),
                        (self.layer + ("none",), False)):
            with self.subTest(end=end):
                ipc.reset_mock()
                ipc.side_effect = ["opened", "original", "owned", "owned", "closed"]
                self.session.focus_trace.side_effect = [self.window, self.layer, self.layer, end]
                if ok:
                    self.assertEqual(preview.exercise(self.session, (), decision="baseline"), ())
                else:
                    with self.assertRaises((TimeoutError, AssertionError)):
                        preview.exercise(self.session, (), decision="baseline")
                self.assertEqual([call.args[-1] for call in ipc.call_args_list],
                                 ["open", "state", "focus", "focus", "closeBaseline"])

    @patch("recovery_preview.check_pair")
    @patch("recovery_preview.ipc")
    def test_unowned_or_inactive_sheet_never_authorizes_apply(self, ipc, check):
        for trace in (self.window, self.window + ("none",), self.layer):
            with self.subTest(trace=trace):
                ipc.reset_mock()
                ipc.side_effect = ["opened", "original", "waiting"]
                self.session.focus_trace.side_effect = [self.window, trace]
                with self.assertRaises(TimeoutError):
                    preview.exercise(self.session, (), decision="loss")
                self.assertNotIn("apply", [call.args[-1] for call in ipc.call_args_list])

    @patch("recovery_preview.check_pair")
    @patch("recovery_preview.ipc")
    def test_unacknowledged_close_cannot_retry_or_pass(self, ipc, check):
        ipc.side_effect = ["opened", "original", "owned", "owned", None]
        self.session.focus_trace.side_effect = [self.window, self.layer, self.layer]
        with self.assertRaisesRegex(AssertionError, "no acknowledgement"):
            preview.exercise(self.session, (), decision="baseline")
        self.assertEqual([call.args[-1] for call in ipc.call_args_list].count("closeBaseline"), 1)

    @patch("recovery_preview.check_pair")
    @patch("recovery_preview.ipc")
    def test_close_ack_alone_cannot_pass_on_scale_change_or_lost_focus(self, ipc, check):
        for focus in ("owned", "waiting"):
            with self.subTest(focus=focus):
                ipc.reset_mock()
                ipc.side_effect = ["opened", "original", "owned", focus, "closed"]
                self.session.focus_trace.side_effect = [self.window, self.layer, self.layer, self.returned]
                self.session.msg.side_effect = [dict(ok=True, outputs=[r]) for r in
                                                (self.row, dict(self.row, scale=1.25))]
                with self.assertRaisesRegex(AssertionError, "display changed|lost focus"):
                    preview.exercise(self.session, (), decision="baseline")
                self.assertEqual(ipc.call_args.args[-1], "closeBaseline" if focus == "owned" else "focus")

    def test_natural_timeout_or_different_mode_is_not_recovery(self):
        self.session.wait.side_effect = lambda label, probe, **kwargs: self.assertTrue(probe())
        with patch("recovery_preview.now", return_value=15):
            with self.assertRaises(AssertionError):
                preview.restored(self.session, self.row, 0)
        with patch("recovery_preview.now", return_value=2):
            with self.assertRaises(AssertionError):
                preview.restored(self.session, dict(self.row, width=720), 0)
            preview.restored(self.session, self.row, 0)

    @patch("recovery_preview.check_pair")
    @patch("recovery_preview.ipc")
    @patch("recovery_preview.busy")
    @patch("recovery_preview.now")
    @patch("recovery_preview.time.sleep")
    def test_idle_observes_the_live_preview_until_its_final_three_seconds(self, nap, clock, busy, ipc, check):
        changed = dict(self.row, scale=1.25)
        clock.side_effect = [5, 5.2, 12.1, 12.5, 15.5, 16]
        ipc.side_effect = ["pending", "expiring", "reverted"]
        busy.side_effect = [True, True, False]
        self.session.msg.side_effect = [dict(ok=True, outputs=[row])
                                        for row in (changed, changed, self.row)]

        def wait(label, probe, **kwargs):
            if "final three" in label:
                self.assertFalse(probe())
                self.session.msg.assert_called_once_with("outputs")
                busy.assert_called_once_with(self.session)
            self.assertTrue(probe())

        self.session.wait.side_effect = wait
        preview.unanswered(self.session, (), self.row, changed, 0)
        self.assertEqual(self.session.msg.call_count, 3)
        self.assertEqual(busy.call_count, 3)
        self.assertEqual(check.call_count, 3)
        nap.assert_called_once_with(.5)
        self.assertTrue(all(call.args[-1] == "state" for call in ipc.call_args_list))

    @patch("recovery_preview.check_pair")
    @patch("recovery_preview.ipc")
    @patch("recovery_preview.busy")
    @patch("recovery_preview.now")
    def test_idle_rejects_late_receipts_wrong_display_and_unconfirmed_rollback(self, clock, busy, ipc, check):
        changed = dict(self.row, scale=1.25)
        for times, held, rows, states in (
            ((15,), [True], [changed], ["expiring"]),
            ((14.9, 15), [True], [changed], ["expiring"]),
            ((11, 11.9), [True], [changed], ["expiring"]),
            ((12,), [True], [self.row], ["expiring"]),
            ((12,), [False], [changed], ["expiring"]),
            ((12, 13, 14.9), [True, False], [changed, self.row], ["expiring", "reverted"]),
            ((12, 13), [True], [changed], ["expiring", "waiting"]),
            ((12, 13, 16), [True, True], [changed, self.row], ["expiring", "reverted"]),
            ((12, 13, 16, 25), [True, False], [changed, self.row], ["expiring", "reverted"]),
        ):
            with self.subTest(times=times, held=held, rows=rows, states=states):
                clock.side_effect = times
                busy.side_effect = held
                ipc.side_effect = states
                self.session.msg.side_effect = [dict(ok=True, outputs=[row]) for row in rows]
                with self.assertRaises((AssertionError, TimeoutError)):
                    preview.unanswered(self.session, (), self.row, changed, 0)


if __name__ == "__main__":
    from recovery_editor import editor
    from recovery_login import login
    from recovery_loss import check_pair, ready, run_required

    class PreviewTests(unittest.TestCase):
        def trial(self, decision):
            hook = None if decision == "untouched" else preview.instrument
            with login(headless=True, prepare_preview=hook) as session:
                pair = ready(session)
                print(f"preview {decision}: awaiting first edit", flush=True)
                with editor(session) as draft:
                    print(f"preview {decision}: first edit verified", flush=True)
                    current = preview.exercise(session, pair, decision=decision)
                    draft.verify()  # same document accepts fresh input, no focus repair
                    check_pair(session, current)
                    expected = 1.25 if decision == "keep" else 1
                    if preview.output(session)["scale"] != expected:
                        self.fail("unexpected display scale after fresh editor input")
            print(f"\nPASS headless: {self._testMethodName}", flush=True)

        def test_untouched_first_keys(self):
            self.trial("untouched")

        def test_settings_close_without_apply(self):
            self.trial("baseline")

        def test_lost_owner_reverts(self):
            self.trial("loss")

        def test_explicit_keep_persists(self):
            self.trial("keep")

        def test_unanswered_preview_expires(self):
            self.trial("idle")

    run_required(PreviewTests)
