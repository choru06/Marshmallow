#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise real catalog, icon state and launch plans in an isolated XDG tree."""
from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch, Mock, call
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.lab import catalog
from apps.lab.file_io import read_regular
from apps.lab.manager import Manager, normalize_profile
from apps.lab.storage import LabError, Store, atomic_write, json_bytes, too_deep

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="24" fill="#b42b39"/></svg>'


class RegularReadTests(unittest.TestCase):
    def test_small_file_read_requests_actual_size(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample'
            path.write_bytes(b'hello')
            sizes = []
            fdopen = os.fdopen
            @contextmanager
            def observe(fd, mode, **kwargs):
                with fdopen(fd, mode, **kwargs) as source:
                    wrapper = Mock(wraps=source)
                    def read(size):
                        sizes.append(size)
                        return source.read(size)
                    wrapper.read.side_effect = read
                    yield wrapper
            with patch('apps.lab.file_io.os.fdopen', side_effect=observe):
                self.assertEqual(read_regular(path, 4 * 1024 * 1024), b'hello')
            self.assertEqual(sizes, [6])

    def test_underreported_size_keeps_original_limit_and_reads_all(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample'
            for length in (0, 1, 63, 64, 65):
                with self.subTest(length=length):
                    data = b'x' * length
                    path.write_bytes(data)
                    real = path.stat()
                    reported = SimpleNamespace(
                        st_dev=real.st_dev, st_ino=real.st_ino, st_mode=real.st_mode,
                        st_size=0, st_mtime_ns=real.st_mtime_ns, st_ctime_ns=real.st_ctime_ns,
                    )
                    with (patch('apps.lab.file_io.os.fstat', return_value=reported),
                          patch('apps.lab.file_io.os.stat', return_value=reported)):
                        if length > 64:
                            with self.assertRaisesRegex(ValueError, 'size limit'):
                                read_regular(path, 64)
                        else:
                            self.assertEqual(read_regular(path, 64), data)

    def test_regular_symlink_fifo_and_mutation_contract(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample'
            path.write_bytes(b'abc')
            link = path.with_name('link')
            link.symlink_to(path)
            with self.assertRaises(OSError):
                read_regular(link, 8)
            self.assertEqual(read_regular(link, 8, follow_symlinks=True), b'abc')
            fifo = path.with_name('fifo')
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                read_regular(fifo, 8)
            before = path.stat()
            path.write_bytes(b'abcde')
            after = path.stat()
            with patch('apps.lab.file_io.os.fstat', side_effect=[before, after]):
                with self.assertRaisesRegex(ValueError, 'changed while reading'):
                    read_regular(path, 8)


class AppLabTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="marshmallow-app-lab-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.env = {"HOME": str(self.root), "XDG_DATA_HOME": str(self.root / "share"),
                    "XDG_DATA_DIRS": str(self.root / "system"), "XDG_CACHE_HOME": str(self.root / "cache"),
                    "PATH": str(self.root / "bin") + os.pathsep + os.defpath, "LANG": "ko_KR.UTF-8", "XDG_CURRENT_DESKTOP": "KDE"}
        (self.root / "bin").mkdir()
        self.executable = self.root / "bin" / "lab-fixture"
        self.executable.write_text("#!/bin/sh\nexit 0\n")
        self.executable.chmod(0o755)
        self.icon = self.root / "source.svg"
        self.icon.write_bytes(SVG)
        self.desktop = self.write_entry("paint", "Name=Paint\nName[ko]=드로잉 도구\nExec=lab-fixture %F\nIcon=" + str(self.icon))
        self.write_entry("other", "Name=Other\nExec=lab-fixture %U\nIcon=" + str(self.icon))
        self.launched = []
        self.manager = self.fresh()

    def write_entry(self, name, body, *, system=False):
        directory = self.root / ("system" if system else "share") / "applications"
        path = directory / (name + ".desktop")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[Desktop Entry]\nType=Application\n" + body + "\n", encoding="utf-8")
        return path

    def fresh(self):
        return Manager(self.env, entries=catalog.applications(self.env), icons={},
                       spawn=lambda argv, **kwargs: self.launched.append((argv, kwargs)))

    def request(self, op, app="paint", **values):
        return self.manager.dispatch({"op": op, **({"appId": app} if app is not None else {}), **values})

    def preview(self):
        return self.request("preview-icons", profile={"engine": "qt", "flavour": "Mint", "accent": "#334455", "radius": 28})

    def cli(self, request):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "apps/lab/cli.py"), "--request",
                                 request if isinstance(request, str) else json.dumps(request)],
                                env=self.env, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.stdout.splitlines()), 1)
        return result.returncode, json.loads(result.stdout)

    def test_desktop_launch_routes_only_the_selected_live_entry_to_gio(self):
        executable = self.root / "bin" / "gio"
        log = self.root / "launched"
        executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$HOME/launched"\nexit "$GIO_EXIT"\n')
        executable.chmod(0o700)
        self.env.update(GIO_EXIT="0", PATH=str(self.root / "bin"))
        raw = 'lab-fixture "two words" %i %c %U'
        body = f"Name=Editor\nExec={raw}\nTerminal=true"
        self.write_entry("org.Editor", body, system=True)
        selected = self.write_entry("org.Editor", body)
        request = {"op": "launch-desktop", "appId": "org.Editor", "terminal": True,
                   "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()}
        self.assertEqual(self.cli(request), (0, {"ok": True}))
        self.assertEqual(log.read_text().splitlines(), ["launch", str(selected)])
        log.unlink()
        for change in ({"appId": "org.editor"}, {"appId": "../org.Editor"}, {"terminal": 1},
                       {"terminal": False}, {"execFingerprint": "0" * 32}, {"command": ["other"]}):
            self.assertNotEqual(self.cli({**request, **change})[0], 0)
            self.assertFalse(log.exists())
        for blocked in (body + "\nHidden=true", body + "\nNoDisplay=true",
                        body + "\nTryExec=absent", body.replace("two words", "changed")):
            self.write_entry("org.Editor", blocked)
            self.assertNotEqual(self.cli(request)[0], 0)
            self.assertFalse(log.exists(), "a rejected override must not reveal a lower desktop entry")
        selected.unlink()
        self.env["GIO_EXIT"] = "1"
        self.assertEqual(self.cli(request)[1]["code"], "launch-failed")
        self.assertEqual(log.read_text().splitlines(), ["launch", str(self.root / "system/applications/org.Editor.desktop")])
        executable.unlink()
        self.assertEqual(self.cli(request)[1]["code"], "missing-launcher")

    def test_desktop_location_reaches_the_app_as_one_argument(self):
        # The selected entry is a symlink in an XDG directory with spaces.
        # Neither its target nor an escaped URL is the installed desktop name.
        data = self.root / "개인 앱 %c"
        self.env.update(XDG_DATA_HOME=str(data), PATH=str(self.root / "bin"),
                        DBUS_SESSION_BUS_ADDRESS="disabled:")
        selected = data / "applications/org.example.Locator.desktop"
        selected.parent.mkdir(parents=True)
        target = self.root / "package.desktop"
        selected.symlink_to(target)
        folder = self.root / "작업 폴더"
        folder.mkdir()
        log = self.root / "receipt"
        self.executable.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@" done >> "$HOME/receipt"\n')
        for fields, expected in (
                ("%k", [str(selected)]),
                ('--desktop=%k %i %c "two words" %U %%', [
                    "--desktop=" + str(selected), "--icon", "locator", "문서 보기", "two words", "%"])):
            with self.subTest(fields=fields):
                log.unlink(missing_ok=True)
                raw = "lab-fixture " + fields
                target.write_text("[Desktop Entry]\nType=Application\nName=문서 보기\nIcon=locator\n"
                                  f"Exec={raw}\nPath={folder}\n", encoding="utf-8")
                request = {"op": "launch-desktop", "appId": selected.stem, "terminal": False,
                           "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()}
                self.assertEqual(self.cli(request), (0, {"ok": True}))
                deadline = time.monotonic() + 3
                while not (log.is_file() and log.read_bytes().endswith(b"done\n")) and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(log.read_text().splitlines(), [str(folder), *expected, "done"])

    def test_desktop_location_rechecks_the_winner_and_never_retries(self):
        app = "suite-org.example.Locator"
        raw = "lab-fixture %k"
        body = f"Name=Locator\nExec={raw}"
        selected = self.write_entry("suite/org.example.Locator", body)
        request = {"op": "launch-desktop", "appId": app, "terminal": False,
                   "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()}
        spawn = Mock()

        def dispatch(**changes):
            return Manager(self.env, spawn=spawn).dispatch({**request, **changes})

        def refused(code, **changes):
            with self.assertRaises(LabError) as failure:
                dispatch(**changes)
            self.assertEqual(failure.exception.code, code)

        refused("changed-app", execFingerprint="0" * 32)
        refused("invalid-request", desktopFile=str(selected))
        conflict = self.write_entry(app, body)
        refused("changed-app")
        conflict.unlink()
        self.write_entry(app, body, system=True)
        self.write_entry("suite/org.example.Locator", body + "\nHidden=true")
        refused("missing-app")
        spawn.assert_not_called()
        self.write_entry("suite/org.example.Locator", body)
        spawn.side_effect = OSError("fixture unavailable")
        refused("launch-failed")
        spawn.assert_called_once()
        self.assertEqual(spawn.call_args.args[0][1:], [str(selected)])
        # This child is the app, not an activation tool waiting for a reply.
        spawn.reset_mock()
        spawn.side_effect = None
        self.assertEqual(dispatch(), {"ok": True})
        spawn.assert_called_once()
        self.assertEqual(spawn.return_value.mock_calls, [])

    def test_desktop_helper_does_not_take_over_plain_launches(self):
        # The drawer already opens ordinary entries, including file-less placeholders.
        for suffix in ("", " %f", " %F", " %u", " %U"):
            with self.subTest(suffix=suffix):
                raw = "lab-fixture" + suffix
                self.write_entry("org.example.Plain", f"Name=Plain\nExec={raw}\nDBusActivatable=false")
                spawn = Mock()
                with self.assertRaises(LabError) as failure:
                    Manager(self.env, spawn=spawn).dispatch({
                        "op": "launch-desktop", "appId": "org.example.Plain", "terminal": False,
                        "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()})
                self.assertEqual(failure.exception.code, "changed-app")
                spawn.assert_not_called()

    def test_terminal_and_individual_metadata_codes_keep_the_gio_route(self):
        tools = self.root / "bin"
        self.env.update(PATH=str(tools), DBUS_SESSION_BUS_ADDRESS="disabled:", SESSION_TAG="isolated")
        log = self.root / "argv"
        for name in ("gio", "gapplication", "lab-fixture"):
            tool = tools / name
            tool.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@" "$SESSION_TAG" >> "$HOME/argv"\n'
                            'exit "$LAUNCH_STATUS"\n')
            tool.chmod(0o700)
        for terminal, field in ((True, "%F"), (True, "%k"), (False, "%i"), (False, "%c"),
                                (False, "%%"), (False, "%%k")):
            with self.subTest(terminal=terminal, field=field):
                raw = f'lab-fixture "two words" {field}'
                app = "org.example.Viewer"
                selected = self.write_entry(app, f"Name=Viewer\nExec={raw}\nTerminal={str(terminal).lower()}")
                request = {"op": "launch-desktop", "appId": app, "terminal": terminal,
                           "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()}
                for status in ("0", "1"):
                    log.unlink(missing_ok=True)
                    self.env["LAUNCH_STATUS"] = status
                    code, reply = self.cli(request)
                    if status == "0":
                        self.assertEqual((code, reply), (0, {"ok": True}))
                    else:
                        self.assertEqual((code, reply["code"]), (1, "launch-failed"))
                    self.assertEqual(log.read_text().splitlines(),
                                     [str(tools / "gio"), "launch", str(selected), "isolated"])
                log.unlink()
                self.assertEqual(self.cli({**request, "desktopFile": str(selected)})[1]["code"], "invalid-request")
                self.assertFalse(log.exists())

    def test_desktop_sources_require_explicit_opt_in_even_for_an_empty_mapping(self):
        original = {"ok": True, "icons": {}, "profiles": {}}
        with patch("apps.lab.catalog.data_dirs", return_value=[self.root / "share"]):
            self.assertEqual(self.request("overrides", None), original)
            self.assertEqual(self.request("overrides", None, includeDesktopSources=False), original)
            self.assertEqual(self.request("overrides", None, includeDesktopSources=True),
                             {**original, "desktopSources": {}})
            for value in (1, "true", None):
                with self.subTest(value=value):
                    with self.assertRaises(LabError) as failure:
                        self.request("overrides", None, includeDesktopSources=value)
                    self.assertEqual(failure.exception.code, "invalid-request")

    def test_dbus_activation_accepts_no_exec_and_rechecks_entry_mode(self):
        self.env.update(PATH=str(self.root / "bin"), DBUS_SESSION_BUS_ADDRESS="disabled:")
        launcher = self.root / "bin" / "gapplication"
        launcher.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$HOME/activation"\n')
        launcher.chmod(0o700)
        log = self.root / "activation"
        app = "org.example.Activation"
        selected = self.write_entry(app, "Name=Activation\nDBusActivatable=true")
        request = {"op": "launch-desktop", "appId": app, "terminal": False, "dbus": True,
                   "desktopFile": str(selected),
                   "execFingerprint": hashlib.md5(b"", usedforsecurity=False).hexdigest()}
        self.assertEqual(self.cli(request), (0, {"ok": True}))
        self.assertEqual(log.read_text().splitlines(), ["launch", app])
        log.unlink()
        for dbus in (False, "true", 1, None):
            with self.subTest(dbus=dbus):
                self.assertEqual(self.cli({**request, "dbus": dbus})[1]["code"], "changed-app")
        launcher.unlink()
        self.assertEqual(self.cli(request)[1]["code"], "missing-launcher")
        self.write_entry(app, "Name=Activation\nDBusActivatable=false")
        self.assertEqual(self.cli(request)[1]["code"], "changed-app")
        self.assertFalse(log.exists())

    def test_nested_bus_activation_uses_selected_basename_not_flat_menu_id(self):
        self.env.update(PATH=str(self.root / "bin"), DBUS_SESSION_BUS_ADDRESS="disabled:")
        tool = self.root / "bin" / "gapplication"
        tool.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@" >> "$HOME/activation"\n')
        tool.chmod(0o700)
        log = self.root / "activation"
        bus = "org.example.Reader"
        app = "suite-" + bus
        raw = "lab-fixture %U"
        body = f"Name=Reader\nExec={raw}\nDBusActivatable=true"
        other = self.write_entry(app, body, system=True)
        selected = self.write_entry("suite/" + bus, body)
        # The installed name, not the symlink target, identifies the service.
        target = selected.rename(self.root / "package.desktop")
        selected.symlink_to(target)
        query = {"op": "overrides", "includeDesktopSources": True}
        code, reply = self.cli(query)
        self.assertEqual(code, 0, reply)
        source = {"desktopFile": str(selected), "terminal": False, "dbus": True,
                  "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()}
        self.assertEqual(reply["desktopSources"].get(app), source)
        request = {"op": "launch-desktop", "appId": app, **source}
        self.assertEqual(self.cli(request), (0, {"ok": True}))
        self.assertEqual(log.read_text().splitlines(), [str(tool), "launch", bus])
        log.unlink()
        self.assertEqual(self.cli({**request, "desktopFile": str(other)})[1]["code"], "changed-app")
        conflict = self.write_entry(app, body)
        self.assertNotIn(app, self.cli(query)[1]["desktopSources"])
        code, reply = self.cli(request)
        self.assertEqual((code, reply.get("code")), (1, "changed-app"))
        conflict.unlink()
        selected.unlink()
        self.assertEqual(self.cli(query)[1]["desktopSources"][app], {**source, "desktopFile": str(other)})
        self.assertEqual(self.cli(request)[1]["code"], "changed-app")
        self.assertFalse(log.exists())

    def test_desktop_launch_timeout_only_stops_the_bus_helper_and_never_retries(self):
        self.env["PATH"] = str(self.root / "bin")
        raw = "lab-fixture %c"
        app = "org.example.Memo"
        for dbus, name in ((False, "gio"), (True, "gapplication")):
            with self.subTest(dbus=dbus):
                tool = self.root / "bin" / name
                tool.symlink_to(self.executable)
                selected = self.write_entry(app, f"Name=Memo\nExec={raw}\nDBusActivatable={str(dbus).lower()}")
                request = {"op": "launch-desktop", "appId": app, "terminal": False, "dbus": dbus,
                           "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()}
                if dbus:
                    request["desktopFile"] = str(selected)
                spawn = Mock()
                child = spawn.return_value
                child.wait.side_effect = [subprocess.TimeoutExpired(name, 8), -9]
                reply = Manager(self.env, spawn=spawn).dispatch(request)
                self.assertEqual(reply, {"ok": False, "outcomeUnknown": True})
                spawn.assert_called_once()
                self.assertEqual(spawn.call_args.args[0], [str(tool), "launch", app if dbus else str(selected)])
                self.assertEqual(spawn.call_args.kwargs["env"], self.env)
                self.assertEqual(child.mock_calls, [call.wait(timeout=8)] +
                                 ([call.kill(), call.wait(timeout=1)] if dbus else []))

    @unittest.skipUnless(shutil.which("gio"), "GIO is optional on the test host")
    def test_gio_expands_desktop_metadata_and_wraps_only_terminal_apps(self):
        tools = self.root / "bin"
        (tools / "gio").symlink_to(Path(shutil.which("gio")).resolve())
        # GIO chooses the terminal. Every candidate and the app are inert
        # recorders, and the host PATH and desktop bus are never inherited.
        self.env.update(PATH=str(tools), LANG="C.UTF-8", XDG_CURRENT_DESKTOP="marshmallow",
                        GIO_USE_VFS="local", DBUS_SESSION_BUS_ADDRESS="disabled:")
        log = self.root / "record"
        folder = self.root / "working #한"
        folder.mkdir()
        for name in ("lab-fixture", "xdg-terminal-exec", "gnome-terminal", "x-terminal-emulator", "xterm"):
            tool = tools / name
            tool.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$PWD" "$@" > "$HOME/record"\n')
            tool.chmod(0o700)
        raw = 'lab-fixture %i %c "two words" %U %%'
        for terminal in (True, False):
            with self.subTest(terminal=terminal):
                log.unlink(missing_ok=True)
                self.write_entry("org.Viewer", f"Name=Test Viewer\nExec={raw}\nIcon=viewer-icon\n"
                                               f"Path={folder}\nTerminal={str(terminal).lower()}")
                code, reply = self.cli({"op": "launch-desktop", "appId": "org.Viewer", "terminal": terminal,
                                        "execFingerprint": hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()})
                self.assertEqual((code, reply), (0, {"ok": True}))
                deadline = time.monotonic() + 3
                while not (log.is_file() and log.read_bytes().endswith(b"%\n")) and time.monotonic() < deadline:
                    time.sleep(0.01)
                program, cwd, *args = log.read_text().splitlines()
                self.assertEqual(Path(program).name != "lab-fixture", terminal)
                self.assertEqual(cwd, str(folder))
                if terminal:
                    self.assertIn("lab-fixture", args)
                self.assertEqual(args[-5:], ["--icon", "viewer-icon", "Test Viewer", "two words", "%"])

    def test_disposable_preview_skips_sync_but_apply_keeps_durable_writes(self):
        kinds = []
        original_sync = os.fsync
        def record(fd):
            kinds.append('dir' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
            original_sync(fd)
        with patch("apps.lab.storage.os.fsync", side_effect=record) as sync:
            preview = self.preview()
            available = [item for item in preview["previews"] if item["available"]]
            self.assertEqual(len(available), 3)
            sync.assert_not_called()
            token = available[0]["token"]
            folder = self.manager.store.cache / "previews"
            self.assertTrue((folder / (token + ".svg")).is_file())
            self.assertTrue((folder / (token + ".json")).is_file())
            result = self.request("apply-icon", token=token)
            self.assertTrue(result["ok"])
            self.assertEqual(kinds.count('file'), 2)
            self.assertGreaterEqual(kinds.count('dir'), 2)
        self.assertTrue(self.manager.store.icon_path(token).is_file())
        self.assertEqual(self.manager.store.read()["icons"]["paint"]["token"], token)

    def test_catalog_priority_localization_visibility_and_tombstones(self):
        self.write_entry("hidden", "Name=Hidden\nExec=lab-fixture", system=True)
        self.write_entry("hidden", "Hidden=true")
        self.write_entry("foreign", "Name=Foreign\nExec=lab-fixture\nOnlyShowIn=GNOME;")
        self.write_entry("private", "Name=Private\nExec=lab-fixture\nNoDisplay=true")
        self.write_entry("missing", "Name=Missing\nExec=lab-fixture\nTryExec=never-installed-328ab")
        self.write_entry("tools/nested", "Name=Nested\nExec=lab-fixture")
        entries = catalog.applications(self.env)
        self.assertEqual(entries["paint"]["name"], "드로잉 도구")
        self.assertTrue({"paint", "other", "tools-nested"}.issubset(entries))
        self.assertFalse({"hidden", "foreign", "private", "missing"}.intersection(entries))
        self.assertEqual(entries["paint"]["rawExec"], "lab-fixture %F")

    def test_locale_modifier_survives_encoding_and_uses_fallbacks(self):
        keys = {"Name": "Default", "Name[sr]": "Language",
                "Name[sr@latin]": "Language modifier", "Name[sr_RS]": "Country",
                "Name[sr_RS@latin]": "Exact"}
        env = {"LANG": "sr_RS.UTF-8@latin"}
        self.assertEqual(catalog.localized(keys, "Name", env), "Exact")
        del keys["Name[sr_RS@latin]"]
        self.assertEqual(catalog.localized(keys, "Name", env), "Country")
        del keys["Name[sr_RS]"]
        self.assertEqual(catalog.localized(keys, "Name", env), "Language modifier")

    def test_invalid_icon_uri_does_not_break_catalog(self):
        self.assertIsNone(catalog.icon_file({"icon": "broken"}, {"broken": "file://["}))
        self.assertIsNone(catalog.icon_file({"icon": "broken"}, {"broken": "file:///bad%00.png"}))

    def test_desktop_entry_semantics_not_ini_semantics(self):
        # Generated Wine/Steam/AppImage entries repeat keys; KConfig and GLib keep the last.
        self.write_entry("wine", "Name=Wine App\nKeywords=one;\nExec=lab-fixture\nKeywords=two;")
        self.write_entry("indented", "Name=Indented\nComment=First line\n  Exec=lab-fixture\n"
                         "[Desktop Action New]\nName=New Window\nExec=other")
        self.write_entry("grouped", "Name=Grouped\nExec=lab-fixture\n[Desktop Action A]\nName=A\n"
                         "[Desktop Action A]\nName=B\n[Desktop Entry]\nComment=again")
        entries = catalog.applications(self.env)
        self.assertEqual(entries["wine"]["keys"]["Keywords"], "two;")
        self.assertEqual(entries["indented"]["keys"]["Comment"], "First line")
        self.assertEqual(entries["indented"]["rawExec"], "lab-fixture")
        self.assertEqual(entries["indented"]["name"], "Indented")
        self.assertEqual(entries["grouped"]["keys"]["Comment"], "again")
        self.assertIsNone(catalog.desktop_entry_keys("[Desktop Action A]\nName=A\n"))

    def test_non_regular_desktop_entry_does_not_stall_catalog_or_original_icon_scan(self):
        path = self.root / "share/applications/broken.desktop"
        os.mkfifo(path)
        code, result = self.cli({"op": "list"})
        self.assertEqual(code, 0)
        self.assertEqual({app["id"] for app in result["apps"]}, {"paint", "other"})
        self.assertTrue(stat.S_ISFIFO(path.stat().st_mode))

    def test_icon_catalog_uses_the_explicit_environment_of_its_manager(self):
        icon = self.root / "share/icons/hicolor/scalable/apps/marshmallow-private-fixture.svg"
        icon.parent.mkdir(parents=True)
        icon.write_bytes(SVG)
        self.write_entry("named", "Name=Named\nExec=lab-fixture\nIcon=marshmallow-private-fixture")
        manager = Manager(self.env, entries=catalog.applications(self.env))
        result = manager.dispatch({"op": "detail", "appId": "named"})
        self.assertEqual(result["app"]["icon"], icon.as_uri())

    def test_theme_only_icon_names_reach_the_shell_for_lookup(self):
        # Icon=network-wired lives only in a desktop icon theme, not hicolor.
        self.write_entry("themed", "Name=Themed\nExec=lab-fixture\nIcon=network-wired")
        self.write_entry("pathed", "Name=Pathed\nExec=lab-fixture\nIcon=/nonexistent/icon.png")
        manager = Manager(self.env, entries=catalog.applications(self.env))
        themed = manager.dispatch({"op": "detail", "appId": "themed"})["app"]
        self.assertEqual(themed["icon"], "")
        self.assertEqual(themed["iconName"], "network-wired")
        pathed = manager.dispatch({"op": "detail", "appId": "pathed"})["app"]
        self.assertEqual(pathed["iconName"], "", "paths are never handed to the theme lookup")

    def test_read_size_is_bounded_even_if_the_file_grows_after_stat(self):
        path = self.root / "growing.json"
        path.write_bytes(b"x" * 65)
        real = os.stat(path)
        reported = os.stat_result((*real[:6], 0, *real[7:]))
        with patch("apps.lab.file_io.os.fstat", return_value=reported):
            with self.assertRaises(ValueError):
                read_regular(path, 64)

    def test_non_regular_saved_state_and_lock_fail_without_waiting_or_overwriting(self):
        self.manager.store.root.mkdir(parents=True)
        os.mkfifo(self.manager.store.path)
        code, result = self.cli({"op": "overrides"})
        self.assertEqual((code, result["code"]), (1, "state-invalid"))
        self.assertTrue(stat.S_ISFIFO(self.manager.store.path.stat().st_mode))
        self.manager.store.path.unlink()
        self.request("save-profile", profile={"engine": "qt", "radius": 12})
        before = self.manager.store.path.read_bytes()
        lock = self.manager.store.root / "state.lock"
        lock.unlink()
        os.mkfifo(lock)
        code, result = self.cli({"op": "save-profile", "appId": "paint", "profile": {"engine": "qt", "radius": 20}})
        self.assertEqual((code, result["code"]), (1, "storage-path"))
        self.assertEqual(self.manager.store.path.read_bytes(), before)

    def test_non_regular_preview_and_applied_icon_fail_without_waiting(self):
        token = self.preview()["previews"][0]["token"]
        for suffix in (".json", ".svg"):
            path = self.manager.store.cache / "previews" / (token + suffix)
            before = path.read_bytes()
            path.unlink()
            os.mkfifo(path)
            code, result = self.cli({"op": "apply-icon", "appId": "paint", "token": token})
            self.assertEqual((code, result["code"]), (1, "invalid-preview"))
            self.assertFalse(self.manager.store.path.exists())
            path.unlink()
            path.write_bytes(before)
        self.request("apply-icon", token=token)
        durable = self.manager.store.icon_path(token)
        durable.unlink()
        os.mkfifo(durable)
        before = self.manager.store.path.read_bytes()
        code, result = self.cli({"op": "overrides"})
        self.assertEqual(code, 0)
        self.assertEqual(result["icons"], {})
        self.assertEqual(self.manager.store.path.read_bytes(), before)

    def test_preview_is_local_side_effect_free_for_apps_and_durable_state(self):
        before = (self.icon.read_bytes(), self.desktop.read_bytes())
        result = self.preview()
        self.assertEqual([p["style"] for p in result["previews"]], ["badge", "engraved", "monogram"])
        self.assertTrue(all(p["available"] for p in result["previews"]))
        self.assertFalse(self.manager.store.path.exists())
        self.assertEqual(before, (self.icon.read_bytes(), self.desktop.read_bytes()))
        self.assertEqual(self.launched, [])

    def test_apply_survives_cache_removal_then_reset_preserves_original(self):
        preview = self.preview()["previews"][0]
        result = self.request("apply-icon", token=preview["token"])
        self.assertTrue(result["iconOverride"].startswith("file:///"))
        for path in (self.manager.store.cache / "previews").iterdir():
            path.unlink()
        overrides = self.fresh().dispatch({"op": "overrides"})
        self.assertEqual(overrides["icons"]["paint"], result["iconOverride"])
        self.request("reset-icon")
        self.assertEqual(self.request("overrides", None)["icons"], {})
        self.assertEqual(self.icon.read_bytes(), SVG)
        self.assertEqual(self.manager.store.path.stat().st_mode & 0o777, 0o600)

    def test_ambiguous_preview_manifest_never_applies(self):
        token = self.preview()["previews"][0]["token"]
        manifest = self.manager.store.cache / "previews" / (token + ".json")
        raw = manifest.read_bytes().rstrip()
        for extra in (b',"appId":"paint"', b',"extra":NaN', b',"extra":1e999',
                      br',"extra":"\ud800"'):
            with self.subTest(extra=extra):
                manifest.write_bytes(raw[:-1] + extra + b'}')
                with self.assertRaises(LabError) as error:
                    self.request("apply-icon", token=token)
                self.assertEqual(error.exception.code, "invalid-preview")
                self.assertFalse(self.manager.store.path.exists())
                self.assertFalse(self.manager.store.icon_path(token).exists())
        manifest.write_bytes(raw)
        self.assertTrue(self.request("apply-icon", token=token)["ok"])

    def test_token_cannot_cross_apps_paths_or_modified_previews(self):
        token = self.preview()["previews"][0]["token"]
        for bad in ("../source", "file:///tmp/source.svg", "", None):
            with self.assertRaises(LabError):
                self.request("apply-icon", token=bad)
        with self.assertRaises(LabError):
            self.request("apply-icon", "other", token=token)
        path = self.manager.store.cache / "previews" / (token + ".svg")
        path.write_bytes(SVG)
        with self.assertRaises(LabError):
            self.request("apply-icon", token=token)
        self.assertFalse(self.manager.store.path.exists())

    def test_self_consistent_cache_hashes_cannot_bypass_svg_validation(self):
        good = self.preview()["previews"][0]["token"]
        self.request("apply-icon", token=good)
        before = self.manager.store.path.read_bytes()
        payloads = (
            b'<script>bad()</script>',
            b'<image href="file:///private-document.png" width="32" height="32"/>',
            b'<metadata><script>bad()</script></metadata>',
        )
        for body in payloads:
            svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 64 64">' + body + b'</svg>'
            token = hashlib.sha256(b"paint\0badge\0" + svg).hexdigest()
            folder = self.manager.store.cache / "previews"
            atomic_write(folder / (token + ".svg"), svg)
            atomic_write(folder / (token + ".json"), json_bytes({
                "appId": "paint", "style": "badge", "sha256": hashlib.sha256(svg).hexdigest()}))
            with self.subTest(body=body), self.assertRaises(LabError):
                self.request("apply-icon", token=token)
            self.assertEqual(self.manager.store.path.read_bytes(), before)
            self.assertFalse(self.manager.store.icon_path(token).exists())
        self.assertTrue(self.manager.store.icon_url(self.manager.store.read()["icons"]["paint"]))

    def test_unsafe_durable_icon_is_not_returned_even_with_a_matching_state_hash(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 64 64"><script>bad()</script></svg>'
        token = hashlib.sha256(b"paint\0badge\0" + svg).hexdigest()
        atomic_write(self.manager.store.icon_path(token), svg)
        state = {"version": 1, "icons": {"paint": {
            "token": token, "sha256": hashlib.sha256(svg).hexdigest(), "style": "badge"}}, "profiles": {}}
        self.manager.store.write(state)
        before = self.manager.store.path.read_bytes()
        self.assertEqual(self.request("overrides", None)["icons"], {})
        self.assertEqual(self.manager.store.path.read_bytes(), before)
        self.assertEqual(self.icon.read_bytes(), SVG)

    def test_generated_icon_collection_preserves_other_apps_and_unknown_files(self):
        for flavour in ("Cream", "Mint", "Lavender"):
            token = self.request("preview-icons", profile={"flavour": flavour})["previews"][0]["token"]
            self.request("apply-icon", token=token)
        folder = self.manager.store.root / "icons"
        self.assertEqual(len(list(folder.glob("*.svg"))), 1)
        token = self.request("preview-icons", "other", profile={})["previews"][0]["token"]
        self.request("apply-icon", "other", token=token)
        (folder / "keep.svg").write_bytes(SVG)
        self.request("reset-icon")
        self.assertTrue((folder / (token + ".svg")).exists())
        self.assertEqual(len(list(folder.glob("*.svg"))), 2)
        self.assertEqual((folder / "keep.svg").read_bytes(), SVG)

    def test_owned_directory_symlink_cannot_redirect_reads_or_writes(self):
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        (self.root / "share" / "marshmallow").symlink_to(unrelated, target_is_directory=True)
        with self.assertRaises(LabError):
            self.request("save-profile", profile={"engine": "qt"})
        with self.assertRaises(LabError):
            self.request("overrides", None)
        self.assertEqual(list(unrelated.iterdir()), [])

    def test_explicit_xdg_anchor_can_itself_be_a_symlink(self):
        real = self.root / "real-data"
        real.mkdir()
        link = self.root / "linked-data"
        link.symlink_to(real, target_is_directory=True)
        manager = Manager({**self.env, "XDG_DATA_HOME": str(link)}, entries=self.manager.entries, icons={})
        manager.dispatch({"op": "save-profile", "appId": "paint", "profile": {"engine": "qt"}})
        self.assertTrue((real / "marshmallow/app-lab/state.json").exists())

    def test_unsafe_or_missing_source_offers_only_monogram(self):
        self.icon.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>bad()</script></svg>')
        values = self.preview()["previews"]
        self.assertEqual([p["available"] for p in values], [False, False, True])
        self.icon.unlink()
        self.assertEqual([p["available"] for p in self.preview()["previews"]], [False, False, True])

    def test_profile_save_never_launches_and_next_launch_uses_committed_settings(self):
        result = self.request("save-profile", profile={"engine": "qt", "flavour": "Cream", "appearance": "dark", "radius": 22})
        self.assertEqual(self.launched, [])
        self.assertEqual(result["profile"]["radius"], 22)
        self.assertFalse((self.manager.store.cache / "themes").exists())
        self.manager = self.fresh()
        self.request("launch", dark=False)
        argv, options = self.launched[0]
        self.assertEqual(argv[0], str(self.executable))
        self.assertEqual(argv[1], "-stylesheet")
        self.assertNotIn("%F", argv)
        self.assertEqual(options["env"], self.env)
        self.assertTrue(options["start_new_session"])
        style = Path(argv[2]).read_text()
        dark = json.loads((ROOT / "source/dark-palettes.json").read_text())["Cream"]
        self.assertIn(dark["window"].upper(), style)
        self.assertIn("22px", style)

    def test_theme_cache_is_pruned_without_removing_recent_or_current_themes(self):
        themes = self.manager.store.cache / "themes"
        self.request("launch", profile={"engine": "qt"})
        current = Path(self.launched[0][0][2]).parent
        old = time.time() - 30 * 24 * 3600
        for index in range(200):
            folder = themes / f"theme-{index:024x}"
            folder.mkdir()
            (folder / "qt.qss").write_text("old")
            os.utime(folder, (old + index, old + index))
        recent = themes / ("theme-" + "f" * 24)
        recent.mkdir()
        keep = themes / "personal-notes"
        keep.mkdir()
        os.utime(current, (old - 1, old - 1))
        self.request("launch", profile={"engine": "qt"})
        remaining = {path.name for path in themes.iterdir()}
        self.assertIn(current.name, remaining, "the theme just launched is kept")
        self.assertIn(recent.name, remaining, "a theme used today may still be in use")
        self.assertIn(keep.name, remaining)
        self.assertLessEqual(len([name for name in remaining if name.startswith("theme-")]), 65)
        self.assertIn(f"theme-{199:024x}", remaining, "the newest old themes are kept")

    def test_launch_metadata_failure_cannot_start_an_app_then_report_failure(self):
        self.manager._icons = None
        with patch("apps.lab.catalog.original_icons", side_effect=OSError("unreadable icon catalog")):
            with self.assertRaises(OSError):
                self.request("launch", profile={"engine": "qt"})
        self.assertEqual(self.launched, [])
        self.assertFalse((self.manager.store.cache / "themes").exists())

    def test_gtk_environment_is_child_only_and_one_off_launch_does_not_save(self):
        self.request("launch", profile={"engine": "gtk3", "appearance": "light", "accent": "#ffffff"}, dark=True)
        argv, options = self.launched[0]
        self.assertEqual(argv, [str(self.executable)])
        self.assertTrue(options["env"]["GTK_THEME"].startswith("MarshmallowLab-"))
        self.assertFalse(options["env"]["GTK_THEME"].endswith(":dark"))
        self.assertNotIn("GTK_THEME", self.env)
        self.assertFalse(self.manager.store.path.exists())

    def test_reset_profiles_and_original_save_keep_other_apps(self):
        self.request("save-profile", profile={"engine": "qt"})
        self.request("save-profile", "other", profile={"engine": "gtk3"})
        self.request("save-profile", profile={"engine": "original"})
        self.assertEqual(self.request("overrides", None)["profiles"], {"other": "other"})
        self.request("reset-profile", "other")
        self.assertEqual(self.request("overrides", None)["profiles"], {})

    def test_atomic_save_failure_keeps_previous_profile(self):
        self.request("save-profile", profile={"engine": "qt", "radius": 12})
        before = self.manager.store.path.read_bytes()
        with patch("apps.lab.storage.os.replace", side_effect=OSError("read-only fixture")):
            with self.assertRaises(OSError):
                self.request("save-profile", profile={"engine": "qt", "radius": 28})
        self.assertEqual(self.manager.store.path.read_bytes(), before)
        self.assertEqual(list(self.manager.store.root.glob(".pending-*")), [])

    def test_two_manager_writes_merge_latest_state(self):
        second = self.fresh()
        self.request("save-profile", profile={"engine": "qt"})
        second.dispatch({"op": "save-profile", "appId": "other", "profile": {"engine": "gtk3"}})
        self.assertEqual(set(self.manager.store.read()["profiles"]), {"paint", "other"})

    def test_case_distinct_ids_remain_distinct_in_override_manifest(self):
        self.write_entry("Paint", "Name=Upper\nExec=lab-fixture --upper\nIcon=" + str(self.icon))
        self.manager = self.fresh()
        self.request("save-profile", "Paint", profile={"engine": "qt"})
        token = self.request("preview-icons", "Paint", profile={})["previews"][0]["token"]
        self.request("apply-icon", "Paint", token=token)
        values = self.request("overrides", None)
        self.assertEqual(values["profiles"], {"Paint": "Paint"})
        self.assertEqual(list(values["icons"]), ["Paint"])
        self.assertIsNone(self.request("detail", "paint")["profile"])

    def test_future_or_malformed_state_is_not_overwritten(self):
        for raw in (b'{"version":999,"icons":{},"profiles":{}}', b'{bad-json'):
            atomic_write(self.manager.store.path, raw)
            with self.assertRaises(LabError):
                self.request("save-profile", profile={"engine": "qt"})
            self.assertEqual(self.manager.store.path.read_bytes(), raw)

    def test_invalid_request_and_profile_values(self):
        for request in ({"op": "erase-all"}, {"op": "list", "command": "bad"},
                        {"op": "detail", "appId": "../paint"}, {"op": "launch", "appId": "paint", "dark": 1}):
            with self.assertRaises(ValueError):
                self.manager.dispatch(request)
        for profile in ({"engine": "qt", "command": "bad"}, {"radius": True}, {"accent": "red"}, {"radius": 41}):
            with self.assertRaises(ValueError):
                normalize_profile(profile)
        self.assertEqual(self.launched, [])

    def test_wrapped_or_dbus_apps_cannot_receive_profile(self):
        for body in ("Exec=sh -c bad", "Exec=lab-fixture\nDBusActivatable=true", "Exec=lab-fixture\nTerminal=true"):
            self.write_entry("blocked", "Name=Blocked\n" + body)
            manager = self.fresh()
            self.assertEqual(manager.dispatch({"op": "detail", "appId": "blocked"})["app"]["allowedEngines"], ["original"])
            with self.assertRaises(ValueError):
                manager.dispatch({"op": "save-profile", "appId": "blocked", "profile": {"engine": "qt"}})

    def test_cli_has_one_json_error_and_no_traceback(self):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "apps/lab/cli.py"), "--request", "{"],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["ok"])
        self.assertEqual(result.stderr, "")

    def test_json_depth_boundaries(self):
        for limit in (0, 1, 2, 64):
            for leaf in (None, [], {}, "text", 1):
                value = leaf
                for depth in range(1, 67):
                    self.assertEqual(too_deep(value, limit), depth > limit)
                    value = [value] if depth % 2 else {"child": value}

    def test_wide_json_depth_check_has_bounded_working_memory(self):
        import tracemalloc
        values = [0] * 200000
        obj = {str(i): 0 for i in range(200000)}
        for value in (values, obj):
            with self.subTest(kind=type(value).__name__):
                # Measure only traversal allocations, not the input object.
                tracemalloc.start()
                try:
                    self.assertFalse(too_deep(value))
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                self.assertLess(peak, 128 * 1024)

    def test_wide_state_remains_readable_without_mutation(self):
        state = {"version": 1, "icons": {}, "profiles": {}, "extra": [0] * 200000}
        raw = json_bytes(state)
        atomic_write(self.manager.store.path, raw)
        self.assertEqual(self.manager.store.read(), state)
        self.assertEqual(self.request("overrides", app=None), {"ok": True, "icons": {}, "profiles": {}})
        self.assertEqual(self.manager.store.path.read_bytes(), raw)

    def test_deep_json_returns_one_error_and_preserves_saved_state(self):
        nested = "[" * 30000 + "0" + "]" * 30000
        code, result = self.cli(nested)
        self.assertEqual((code, result["code"]), (1, "invalid-json"))
        raw = ('{"version":1,"icons":{},"profiles":{},"extra":' + nested + '}').encode()
        atomic_write(self.manager.store.path, raw)
        code, result = self.cli({"op": "overrides"})
        self.assertEqual((code, result["code"]), (1, "state-invalid"))
        self.assertEqual(self.manager.store.path.read_bytes(), raw)


class DurableStorageTests(unittest.TestCase):
    def test_replace_is_synced_before_success(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state.json'
            path.write_bytes(b'old')
            events = []
            sync, replace = os.fsync, os.replace
            def record_sync(fd):
                events.append('dir' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
                sync(fd)
            def record_replace(*args, **kwargs):
                events.append('replace')
                replace(*args, **kwargs)
            with patch('apps.lab.storage.os.fsync', side_effect=record_sync), \
                    patch('apps.lab.storage.os.replace', side_effect=record_replace):
                atomic_write(path, b'new')
                self.assertEqual(events, ['file', 'replace', 'dir'])
                events.clear()
                atomic_write(path, b'preview', durable=False)
                self.assertEqual(events, ['replace'])
            self.assertEqual(path.read_bytes(), b'preview')

    def test_new_directory_entries_are_synced(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = Store({'HOME': folder, 'XDG_DATA_HOME': str(root / 'data')})
            seen = []
            sync = os.fsync
            def record(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    seen.append(Path(os.readlink(f'/proc/self/fd/{fd}')))
                sync(fd)
            with patch('apps.lab.storage.os.fsync', side_effect=record):
                with store.locked():
                    atomic_write(store.root / 'icons' / 'sample.svg', b'icon')
                    store.write({'version': 1, 'icons': {}, 'profiles': {}})
            for path in (root, root / 'data', store.root.parent, store.root, store.root / 'icons'):
                self.assertIn(path, seen)
            self.assertEqual(seen[-1], store.root)

    def test_directory_sync_failure_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state.json'
            atomic_write(path, b'old')
            sync = os.fsync
            def fail(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError('directory sync failed')
                sync(fd)
            with patch('apps.lab.storage.os.fsync', side_effect=fail):
                with self.assertRaisesRegex(OSError, 'directory sync failed'):
                    atomic_write(path, b'new')
            # Publication may already have happened; never roll back blindly.
            self.assertEqual(path.read_bytes(), b'new')
            self.assertEqual(list(path.parent.glob('.pending-*')), [])

    def test_ambiguous_state_is_rejected_without_modification(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store({'HOME': folder, 'XDG_DATA_HOME': folder})
            for raw in (b'{"version":2,"version":1,"icons":{},"profiles":{}}',
                        b'{"version":1,"icons":{"a":{"token":"old","token":"new"}},"profiles":{}}',
                        b'{"version":1,"icons":{},"profiles":{"a":{},"a":{}}}'):
                atomic_write(store.path, raw)
                with self.assertRaisesRegex(LabError, '저장된 실험실 설정'):
                    store.read()
                self.assertEqual(store.path.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
