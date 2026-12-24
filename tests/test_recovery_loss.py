# SPDX-License-Identifier: MIT
"""Negative controls for the nested recovery witnesses. No real signals."""
import contextlib
import io
import unittest
from unittest.mock import Mock, patch

import recovery_loss as recovery


def process(pid):
    child = Mock(pid=pid)
    child.poll.return_value = None
    return child


class RecoveryLossChecks(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.session.wait.side_effect = self.wait
        self.shell, self.daemon = process(1), process(2)
        self.pair = self.shell, self.daemon
        self.live = {"shell": self.shell, "daemon": self.daemon}
        self.session.find.side_effect = self.live.get

    @staticmethod
    def wait(label, probe, **kwargs):
        for _ in range(3):
            receipt = probe()
            if receipt:
                return receipt
        raise AssertionError("no witness: " + label)

    @patch("recovery_loss.ipc", return_value="nested")
    def test_orphan_daemon_or_shell_restart_during_daemon_repair_fails(self, _):
        def lost(*_):
            self.shell.poll.return_value = 0
            self.live.update(shell=process(3), daemon=process(4))

        self.session.crash.side_effect = lost
        with self.assertRaises(AssertionError):
            recovery.restart(self.session, self.pair, "shell")
        self.shell.poll.return_value = None
        self.live.update(shell=self.shell, daemon=self.daemon)
        def both_lost(*_):
            lost()
            self.daemon.poll.return_value = 0

        self.session.crash.side_effect = both_lost
        with self.assertRaisesRegex(AssertionError, "daemon loss replaced the shell"):
            recovery.restart(self.session, self.pair, "daemon")

    @patch("recovery_loss.ipc", return_value="nested")
    def test_loss_boundaries_and_callback_after_pinned_exit(self, ipc):
        def lost(role, child):
            self.assertIs(child, self.live[role])
            if role == "shell":
                self.shell.poll.return_value = 0
                self.live["shell"] = process(3)
            self.live["daemon"].poll.return_value = 0
            self.live["daemon"] = process(4 if role == "daemon" else 5)

        self.session.crash.side_effect = lost
        pair = recovery.restart(self.session, self.pair, "daemon")
        self.assertEqual([p.pid for p in pair], [1, 4])
        observed = []
        pair = recovery.restart(self.session, pair, "shell", after_crash=lambda:
                                observed.append((self.shell.poll(), ipc.call_count)))
        self.assertEqual(observed, [(0, 1)])
        self.assertEqual([p.pid for p in pair], [3, 5])

    def test_fallback_cannot_coexist_with_another_shell(self):
        def unexpected_restart(*_):
            self.shell.poll.return_value = self.daemon.poll.return_value = 0
            self.live.update(shell=process(3), daemon=process(4), fallback=process(5))

        self.session.crash.side_effect = unexpected_restart
        with self.assertRaises(AssertionError):
            recovery.fallback(self.session, self.pair)

    @patch("recovery_loss.ipc")
    def test_only_acknowledged_empty_switcher_allows_a_second_probe(self, ipc):
        ipc.side_effect = ("empty", "cancelled", "opened", "cancelled")
        recovery.window_feed(self.session, self.pair)
        self.assertEqual([call.args[-1] for call in ipc.call_args_list],
                         ["next", "cancel", "next", "cancel"])
        for replies in ((None,), ("moved",), ("opened", None), ("empty", None)):
            ipc.reset_mock()
            ipc.side_effect = replies
            with self.assertRaises(AssertionError):
                recovery.window_feed(self.session, self.pair)
            self.assertEqual(ipc.call_count, len(replies))

    def test_no_cases_or_skips_cannot_turn_the_ci_step_green(self):
        class NoCases(unittest.TestCase):
            pass

        class Skipped(unittest.TestCase):
            @unittest.skip("absent")
            def test_absent(self):
                pass

        for case in (NoCases, Skipped):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failure:
                recovery.run_required(case)
            self.assertNotEqual(failure.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
