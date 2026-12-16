#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run directly for all three managed Wayland trials, import for local controls."""
import fcntl
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import recovery_preview as preview


class PreviewUnitTests(unittest.TestCase):
    def setUp(self):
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
        self.session.wait.side_effect = lambda label, probe, **kwargs: self.assertTrue(probe())
        ipc.side_effect = ["opened", "original", "started", "pending"]
        with self.assertRaisesRegex(AssertionError, "not applied"):
            preview.exercise(self.session, (), decision="loss")
        restart.assert_not_called()
        self.assertEqual([call.args[-1] for call in ipc.call_args_list],
                         ["open", "state", "apply", "state"])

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
    def test_idle_needs_a_late_pending_sample_and_full_deadline(self, clock, busy, ipc, check):
        self.session.wait.side_effect = lambda label, probe, **kwargs: self.assertTrue(probe())
        changed = dict(self.row, scale=1.25)
        for early, second, held, ok in ((11, 16, True, False), (12, 14.9, True, False),
                                        (12, 16, False, False), (12, 16, True, True)):
            with self.subTest(early=early, second=second, held=held):
                clock.side_effect = [early, second]
                busy.side_effect = [held, False]
                ipc.side_effect = ["expiring", "reverted"]
                self.session.msg.side_effect = [dict(ok=True, outputs=[r]) for r in (changed, self.row)]
                if ok:
                    preview.unanswered(self.session, (), self.row, changed, 0)
                else:
                    with self.assertRaises(AssertionError):
                        preview.unanswered(self.session, (), self.row, changed, 0)


if __name__ == "__main__":
    from recovery_editor import editor
    from recovery_login import login
    from recovery_loss import check_pair, ready, run_required

    class PreviewTests(unittest.TestCase):
        def trial(self, decision):
            with login(headless=True, prepare_preview=preview.instrument) as session:
                pair = ready(session)
                with editor(session) as draft:  # first unsaved edit before Apply
                    current = preview.exercise(session, pair, decision=decision)
                    draft.verify()  # same document accepts fresh input, no focus repair
                    check_pair(session, current)

        def test_lost_owner_reverts(self):
            self.trial("loss")

        def test_explicit_keep_persists(self):
            self.trial("keep")

        def test_unanswered_preview_expires(self):
            self.trial("idle")

    run_required(PreviewTests)
