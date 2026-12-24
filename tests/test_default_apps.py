#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare the standalone daemon with real GIO in a disposable XDG profile."""
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from test_folder_activation import DAEMON, RECORDER

HTTP, HTTPS = "x-scheme-handler/http", "x-scheme-handler/https"
JPEG, PNG = "image/jpeg", "image/png"
A, B = "org.example.One.desktop", "org.example.Two.desktop"
HTTPS_ONLY, PNG_ONLY = "org.example.Secure.desktop", "org.example.Png.desktop"

# Use a fresh process so GLib cannot reuse a cached profile or association.
READ_DEFAULTS = """import json, sys
from gi.repository import Gio
def current(mime):
    app = Gio.AppInfo.get_default_for_type(mime, mime.startswith("x-scheme-handler/"))
    return app.get_id() if app else None
print(json.dumps([current(mime) for mime in sys.argv[1:]]))
"""


class DefaultAppsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mallow-defaults-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        config, data = self.home / "설정", self.home / "data"
        apps, tools, runtime = data / "applications", self.home / "bin", self.home / "run"
        for path in (config, apps, tools, runtime):
            path.mkdir(mode=0o700, parents=True)
        self.gio = tools / "gio"
        self.gio.symlink_to("/usr/bin/gio")
        self.env = {
            "HOME": str(self.home), "LANG": "C.UTF-8", "PATH": str(tools),
            "XDG_CONFIG_HOME": str(config), "XDG_CONFIG_DIRS": str(self.home / "etc"),
            "XDG_DATA_HOME": str(data), "XDG_DATA_DIRS": str(self.home / "share"),
            "XDG_RUNTIME_DIR": str(runtime), "XDG_CURRENT_DESKTOP": "Marshmallow",
            "DBUS_SESSION_BUS_ADDRESS": "disabled:", "GIO_USE_VFS": "local",
        }
        recorder = tools / "record"
        recorder.write_text(RECORDER)
        recorder.chmod(0o700)
        (data / "mime").mkdir()
        (data / "mime/globs2").write_text("50:image/png:*.png\n")
        both = (HTTP, HTTPS, JPEG, PNG, "text/plain")
        entries = {A: both, B: both, HTTPS_ONLY: (HTTPS,), PNG_ONLY: (PNG,)}
        for app, types in entries.items():
            (apps / app).write_text(f"[Desktop Entry]\nType=Application\nName={app}\n"
                                    f"Exec=record {app} %U\nMimeType={';'.join(types)};\n")
        # An installed app directory has a MIME cache. Keep it private too.
        cache = {mime: [app for app, types in entries.items() if mime in types] for mime in both}
        (apps / "mimeinfo.cache").write_text("[MIME Cache]\n" + "".join(
            f"{mime}={';'.join(ids)};\n" for mime, ids in cache.items()))
        self.prefs = config / "mimeapps.list"
        self.prefs.write_text(f"# keep\n[Default Applications]\n{HTTP}={A};\n{HTTPS}={B};\n"
                              f"{JPEG}={B};\n{PNG}={A};\ntext/plain={B};\n")
        self.assert_defaults(A, B, B, A)

    def invoke(self, *command, code=0):
        result = subprocess.run(command, cwd=self.home, env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def assert_defaults(self, *expected):
        actual = self.invoke("/usr/bin/python3", "-B", "-c", READ_DEFAULTS, HTTP, HTTPS, JPEG, PNG, "text/plain")
        self.assertEqual(actual, [*expected, B])

    def helper(self, *args, error=None):
        reply = self.invoke(DAEMON, "--helper", *args, code=1 if error else 0)
        self.assertIs(reply["ok"], not error, reply)
        if error:
            self.assertEqual(reply["error"], error)
        else:
            return reply["value"]

    def assert_pair(self, group, types, expected, *, applied=False):
        self.assertEqual(group["types"], types)
        self.assertIs(group["truncated"], False)
        self.assertIs(group["mismatch"], expected[0] != expected[1])
        self.assertEqual([row["mime"] for row in group["byType"]], types)
        self.assertEqual([row["current"]["id"] for row in group["byType"]], expected)
        self.assertEqual(group["current"], group["byType"][0]["current"])
        self.assertCountEqual([app["id"] for app in group["apps"]], [A, B])
        if applied:
            self.assertEqual([row["current"]["source"] for row in group["byType"]], ["default", "default"])

    def assert_dispatch(self, target, app):
        # gio can hand off before Exec finishes. Only our private recorder is
        # on the app path; neither a browser nor a remote service is involved.
        subprocess.run([self.gio, "open", target], cwd=self.home, env=self.env, check=True, timeout=5)
        events = self.home / "events"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if events.exists() and events.read_text().endswith("\n"):
                break
            time.sleep(0.02)
        self.assertTrue(events.exists(), f"No delivery for {target}")
        program, selected, received = json.loads(events.read_text())
        self.assertEqual((program, selected), ("record", app))
        if isinstance(target, Path):
            self.assertIn(received, [str(target), target.as_uri()])
        else:
            self.assertEqual(received, target)

    def test_web_group_then_individual_https_exception(self):
        group = self.helper("default-apps", "web")
        self.assert_pair(group, [HTTP, HTTPS], [A, B])
        # Selecting the first type's existing app must still update the other.
        applied = self.helper("set-default-app", "web", A, "--confirm", A, B)
        self.assert_pair(applied, [HTTP, HTTPS], [A, A], applied=True)
        self.assertTrue(self.prefs.read_text().startswith("# keep\n"))
        self.assert_defaults(A, A, B, A)
        self.helper("set-default-app", HTTPS, HTTPS_ONLY, A)
        self.assert_defaults(A, HTTPS_ONLY, B, A)
        self.assert_dispatch("https://example.invalid/link", HTTPS_ONLY)
        again = self.helper("default-apps", "web")
        self.assert_pair(again, [HTTP, HTTPS], [A, HTTPS_ONLY])

    def test_image_group_rejects_partial_candidate_and_stale_second_format(self):
        group = self.helper("default-apps", "image")
        self.assert_pair(group, [JPEG, PNG], [B, A])
        before = self.prefs.read_bytes()
        self.helper("set-default-app", "image", PNG_ONLY, "--confirm", B, A, error="association-id")
        self.assertEqual(self.prefs.read_bytes(), before)
        self.helper("set-default-app", PNG, PNG_ONLY, A)
        before = self.prefs.read_bytes()
        self.helper("set-default-app", "image", A, "--confirm", B, A, error="association-changed")
        self.assertEqual(self.prefs.read_bytes(), before)
        self.assert_defaults(A, B, B, PNG_ONLY)
        applied = self.helper("set-default-app", "image", A, "--confirm", B, PNG_ONLY)
        self.assert_pair(applied, [JPEG, PNG], [A, A], applied=True)
        self.assert_defaults(A, B, A, A)
        picture = self.home / "한 장.png"
        picture.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.assert_dispatch(picture, A)

    def test_desktop_override_stops_both_writes(self):
        override = self.prefs.with_name("marshmallow-mimeapps.list")
        override.write_text(f"[Default Applications]\n{HTTPS}={A};\n")
        self.assert_defaults(A, A, B, A)
        before = self.prefs.read_bytes(), override.read_bytes()
        self.helper("set-default-app", "web", B, "--confirm", A, A, error="association-shadowed")
        self.assertEqual((self.prefs.read_bytes(), override.read_bytes()), before)

    def test_missing_gio_cannot_silently_write(self):
        self.gio.unlink()
        before = self.prefs.read_bytes()
        self.helper("set-default-app", "web", A, "--confirm", A, B, error="association-unavailable")
        self.assertEqual(self.prefs.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
