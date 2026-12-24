#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A keyring secret travels on stdin only and never reaches a diagnostic report.

A fake secret-tool stands in for libsecret, so the user's real keyring is never
touched. The Rust helpers (keyring-store and friends) are checked the same way:
keyring_items_tests.rs with a fake Secret Service, and keyring_tests.rs with a
fake secret-tool that records its argv, environment and stdin (the daemon hands
the secret to secret-tool on stdin only, never over a plain bus session).
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "companion-shell/standalone"
sys.dont_write_bytecode = True
sys.path.insert(0, str(STANDALONE))

# A value that must never appear outside the keyring's own stdin.
MARKER = "mm-leak-marker-7f3a9c1e-do-not-print"

FAKE_TOOL = """#!/bin/sh
# Records how it was called; never talks to a real keyring.
printf '%s\\n' "$@" > "$FAKE_DIR/argv"
env > "$FAKE_DIR/env"
cat > "$FAKE_DIR/stdin"
if [ -n "$FAKE_FAIL" ]; then
    echo "secret-tool: Cannot create an item in a locked collection" >&2
    exit 1
fi
exit 0
"""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


remote = load("remote", ROOT / "companion-shell/remote.py")
report = load("diagnostic_report", STANDALONE / "diagnostic_report.py")


class KeyringSecretLeakTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="mm-keyring-leak-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.record = self.root / "record"
        self.record.mkdir()
        tool = self.bin / "secret-tool"
        tool.write_text(FAKE_TOOL)
        tool.chmod(0o755)
        self.path = "%s:%s" % (self.bin, os.environ.get("PATH", "/usr/bin:/bin"))

    def recorded(self, name):
        return (self.record / name).read_text(encoding="utf-8", errors="replace")

    def store(self, **extra):
        environ = {"PATH": self.path, "FAKE_DIR": str(self.record), **extra}
        with patch.dict(os.environ, environ):
            remote.secret_store("rdp.example", "alice", MARKER)

    def test_the_secret_goes_to_the_keyring_on_stdin_only(self):
        self.store()
        argv, env = self.recorded("argv"), self.recorded("env")
        self.assertIn("store", argv.splitlines())
        self.assertNotIn(MARKER, argv)
        self.assertNotIn(MARKER, env)
        self.assertEqual(json.loads(self.recorded("stdin"))["password"], MARKER)

    def test_a_refused_store_does_not_repeat_the_secret(self):
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            self.store(FAKE_FAIL="1")
        error = raised.exception
        for text in (str(error), repr(error), repr(error.cmd), repr(error.output), repr(error.stderr)):
            self.assertNotIn(MARKER, text)

    def test_a_diagnostic_report_never_collects_or_prints_the_secret(self):
        home = self.root / "home/tester"
        state = home / ".local/state/marshmallow"
        state.mkdir(parents=True)
        # What a log could hold around a keyring request: the request itself
        # (no secret), a helper reply, and secrets a careless line might print.
        (state / "compositor.log").write_text("\n".join([
            'bridge: --helper keyring-store rdp-login "원격 데스크톱" --confirm',
            '{"ok":false,"error":"keyring-unlock-dismissed","message":"잠금 해제를 취소했습니다. 아무것도 바꾸지 않았습니다."}',
            "keyring: password=%s" % MARKER,
            'keyring: {"secret": "%s"}' % MARKER,
            "keyring: token: %s" % MARKER,
            "keyring: careless-tool --password %s --confirm" % MARKER,
        ]) + "\n", encoding="utf-8")
        environ = {"HOME": str(home), "PATH": self.path, "FAKE_DIR": str(self.record), "LANG": "C.UTF-8",
                   "XDG_SESSION_TYPE": "wayland", "MARSHMALLOW_KEYRING_SECRET": MARKER}
        observed, advice = report.collect(environ, data_home=self.root / "data", now=time.time())
        self.assertFalse((self.record / "argv").exists(), "the report never asks the keyring")
        self.assertNotIn(MARKER, json.dumps(observed["session"], ensure_ascii=False))
        redactor = report.Redactor(home=str(home), user="tester", hostname="tester-box")
        text = report.render(observed, advice, redactor, generated="2026-12-24 10:00")
        self.assertNotIn(MARKER, text)
        self.assertNotIn("MARSHMALLOW_KEYRING_SECRET", text)
        # The request and the reply stay readable: only the secrets were masked.
        self.assertIn("--helper keyring-store rdp-login", text)
        self.assertIn("keyring-unlock-dismissed", text)
        self.assertRegex(text, r"비밀값\(토큰·비밀번호·쿠키 등\) 4건")


if __name__ == "__main__":
    unittest.main()
