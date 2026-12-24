#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One disposable install, real Wayland logins, launch, file receipts and rollback."""
import os
from pathlib import Path
import tempfile
import unittest

import candidate_files
import candidate_install
import candidate_launch
import candidate_session

ROOT = Path(__file__).resolve().parents[1]


class InstalledCandidateTests(unittest.TestCase):
    def test_login_refocus_file_choice_and_rollback(self):
        self.assertNotEqual(os.geteuid(), 0, "run as an ordinary user")
        phase = "setup"
        try:
            with tempfile.TemporaryDirectory(prefix="mm-candidate-", dir="/tmp") as temp:
                home = Path(temp).resolve()
                daemon = Path(os.environ.get("MARSHMALLOW_DAEMON")
                              or ROOT / "companion-shell/standalone/rust/target/debug/marshmallow-daemon")
                compositor = Path(os.environ.get("MARSHMALLOW_COMPOSITOR_BIN")
                                  or ROOT / "compositor/target/debug/marshmallow-compositor")
                phase = "install/update"
                bundle = candidate_install.install(home, daemon.resolve(), compositor.resolve())
                phase = "generate installed profile"
                candidate_session.prepare(home, bundle)
                phase = "configure receipts"
                candidate_launch.prepare(home, bundle)
                candidate_files.prepare(home, bundle)
                phase = "login"
                candidate_session.login(home, recovered=False)
                phase = "rollback"
                candidate_install.rollback(home, bundle)
                phase = "relogin"
                candidate_session.login(home, recovered=True)
                phase = "preserve user state"
                candidate_install.verify(home, bundle)
        except candidate_session.MissingWitness as error:
            raise AssertionError(phase + ": missing " + str(error)) from None
        except Exception:
            # Never export ambient output, profile contents or fixture paths.
            raise AssertionError("installed candidate failed: " + phase) from None


if __name__ == "__main__":
    unittest.main()
