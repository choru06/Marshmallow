#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Managed nested Wayland only: no host login, seat, settings or processes."""
import json
import subprocess
import unittest

from recovery_editor import editor
from recovery_login import login
from recovery_loss import check_fallback, check_pair, fallback, ready, restart, run_required, window_feed


class NestedRecoveryTests(unittest.TestCase):
    def test_daemon_then_shell_recover_editor_until_fallback(self):
        with login() as session:
            pair = ready(session)
            with editor(session) as draft:
                window_feed(session, pair)
                draft.verify()
                # An interactive daemon loss must not consume either shell
                # retry. After each restart prove typing BEFORE opening any
                # switcher which might inadvertently repair keyboard focus.
                for step, role in enumerate(("daemon", "shell", "shell"), 1):
                    pair = restart(session, pair, role)
                    draft.verify()
                    window_feed(session, pair)
                    draft.verify()
                    check_pair(session, pair)
                    print(f"PASS recovery {step}: {role}; editor input + live window list", flush=True)

                recovery = fallback(session, pair)
                draft.verify(recovery=True)
                # The guard must relinquish its session lock before opening
                # recovery. A slow first launch can exceed the early-failure
                # window, but cannot extend the per-launch restart budget.
                reply = subprocess.run(
                    ["/bin/sh", session.shell.parent / "standalone/start.sh", "--recovery-status"],
                    cwd=session.work, env=session.env, stdin=subprocess.DEVNULL,
                    capture_output=True, timeout=5, check=True)
                status = json.loads(reply.stdout)
                self.assertIn(status["state"], ("ready", "blocked"))
                count = status["earlyFailures"]
                self.assertIs(type(count), int)
                self.assertTrue(0 <= count <= status["limit"])
                self.assertEqual(status["state"] == "blocked", count == status["limit"])
                check_fallback(session, recovery)
                print("PASS retry budget: recovery window + editor input; guard released", flush=True)


if __name__ == "__main__":
    run_required(NestedRecoveryTests)
