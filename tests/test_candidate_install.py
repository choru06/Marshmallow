#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise candidate lifecycle without a seat; only the binaries are fixtures."""

import json
from pathlib import Path
import tempfile
import unittest

from candidate_install import install, rollback, verify


class CandidateInstallTests(unittest.TestCase):
    def test_update_and_rollback_preserve_launchers_and_profile(self):
        with tempfile.TemporaryDirectory(prefix="mm-candidate-") as directory:
            home = Path(directory).resolve()
            bundle = install(home, Path("/usr/bin/true"), Path("/usr/bin/false"))
            self.assertFalse((home / "profile").exists())
            config = home / "profile/config"
            config.mkdir(parents=True)
            (config / "mimeapps.list").write_bytes(b"[Default Applications]\n")
            settings = config / "marshmallow-touch.json"
            prefs = {"pinnedApps": ["org.example.MallowDock"], "dockAutoHide": False,
                     "recentAppsRecording": False}
            settings.write_text(json.dumps(prefs), encoding="utf-8")
            rollback(home, bundle)
            settings.write_text(json.dumps(dict(prefs, schemaVersion=5)), encoding="utf-8")
            verify(home, bundle)
            settings.write_text(json.dumps(dict(prefs, pinnedApps=[])), encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "session settings changed"):
                verify(home, bundle)


if __name__ == "__main__":
    unittest.main()
