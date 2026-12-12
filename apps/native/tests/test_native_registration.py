"""User desktop registration contracts, confined to temporary XDG data."""
from contextlib import redirect_stderr
import io
import os
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from apps.native.native_package import bundle_lock, managed_entry, native_sources
from apps.native.task_launcher import desktop_entry as task_entry

ROOT = Path(__file__).resolve().parents[3]


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="mallow registration ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.bundle = self.data / "marshmallow-standalone/1.0"
        self.applications = self.data / "applications"
        self.env = {**os.environ, "HOME": str(self.root), "XDG_DATA_HOME": str(self.data),
                    "XDG_CONFIG_HOME": str(self.root / "config"), "XDG_CACHE_HOME": str(self.root / "cache")}

    def cli(self, *args, cwd=ROOT):
        return subprocess.run(
            [sys.executable, "-S", "-B", "-m", "apps.native.launcher", *args],
            cwd=cwd, env=self.env, capture_output=True, text=True, timeout=10,
        )

    def test_batch_round_trip_preserves_conflicting_bytes_and_legacy_compat(self):
        listed = self.cli("list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("PySide6-Addons", listed.stdout)
        ids = {line.split()[0] for line in listed.stdout.splitlines()}
        self.assertIn("files", ids)
        self.assertFalse({"gallery", "compat"} & ids)
        self.assertTrue({"photos", "pdf", "fonts"} <= ids)
        self.assertEqual(self.cli("status").returncode, 0)
        self.assertFalse(self.data.exists())
        self.applications.mkdir(parents=True)
        notes = self.applications / "org.marshmallow.notes.desktop"
        notes.write_bytes(b"edited by user")
        from apps.native.compat_launcher import desktop_entry as compat_entry, manage_launcher
        self.assertEqual(manage_launcher(self.data, compat_entry(ROOT, sys.executable), "register"), "registered")
        result = self.cli("register", "all")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(notes.read_bytes(), b"edited by user")
        self.assertEqual({p.name for p in self.applications.iterdir()},
                         {f"org.marshmallow.{name}.desktop" for name in ids | {"compat"}})
        processes = self.applications / "org.marshmallow.processes.desktop"
        self.assertEqual(processes.read_bytes(), task_entry(ROOT, sys.executable))
        files = self.applications / "org.marshmallow.files.desktop"
        self.assertIn(b" -E -s -B -m apps.native files -- %f\n", files.read_bytes())
        self.assertIn(b"MimeType=inode/directory;\n", files.read_bytes())
        result = self.cli("remove", "all")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual({p.name for p in self.applications.iterdir()},
                         {"org.marshmallow.notes.desktop", "org.marshmallow.compat.desktop"})

    def test_files_registration_upgrades_only_our_old_entry_and_keeps_defaults(self):
        from apps.native.launcher import manage_apps

        self.applications.mkdir(parents=True)
        entry = self.applications / "org.marshmallow.files.desktop"
        config = self.root / "config"
        config.mkdir()
        defaults = b"[Default Applications]\ninode/directory=org.example.Folders.desktop;\n"
        for directory in (config, self.applications):
            (directory / "mimeapps.list").write_bytes(defaults)
        repo = self.root / "bundle"
        qml = repo / "apps/native/qml"
        qml.mkdir(parents=True)
        (qml / "Files.qml").touch()
        legacy = ("[Desktop Entry]\nType=Application\nName=Marshmallow Files\n"
                  "Name[ko]=마시멜로 파일\nGenericName=File Manager\n"
                  "Exec=/usr/bin/python3 -E -s -B -m apps.native files\n"
                  "TryExec=/usr/bin/python3\nPath=" + str(repo).replace(" ", r"\s") + "\n"
                  "Icon=system-file-manager\nTerminal=false\nCategories=System;FileTools;FileManager;\n"
                  "Keywords=File;Folder;Explorer;파일;폴더;\n").encode()

        def action(name):
            return manage_apps(self.data, repo, "/usr/bin/python3", ["files"], name)["files"]

        entry.write_bytes(legacy)
        with patch.dict(os.environ, self.env):
            self.assertEqual(action("status"), "legacy")
            self.assertEqual(entry.read_bytes(), legacy)
            self.assertEqual(action("register"), "registered")
            self.assertIn(b"apps.native files -- %f\n", entry.read_bytes())
            self.assertIn(b"MimeType=inode/directory;\n", entry.read_bytes())
            for original in (entry.read_bytes(), legacy):
                custom = original + b"NoDisplay=true\n"
                entry.write_bytes(custom)
                for operation in ("register", "remove"):
                    self.assertEqual(action(operation), "conflict")
                    self.assertEqual(entry.read_bytes(), custom)
        for directory in (config, self.applications):
            self.assertEqual((directory / "mimeapps.list").read_bytes(), defaults)

    def photos_fixture(self):
        temp = TemporaryDirectory(prefix="mallow-photos-legacy-")
        self.addCleanup(temp.cleanup)
        checkout = Path(temp.name)
        python = checkout / "python"
        python.symlink_to(sys.executable)
        qml = checkout / "apps/native/qml"
        qml.mkdir(parents=True)
        (qml / "Photos.qml").touch()
        self.applications.mkdir(exist_ok=True, parents=True)
        return checkout, python, self.applications / "org.marshmallow.photos.desktop"

    @staticmethod
    def legacy_photos(checkout, python):
        # Byte-for-byte templates from #516 (97997365) and the prior catalog.
        header = ("[Desktop Entry]\nType=Application\nName=Marshmallow Photos\n"
                  "Name[ko]=마시멜로 사진\nGenericName=Photo Viewer\n")
        launch = f"Exec={python} -E -s -B -m apps.native photos"
        paths = f"TryExec={python}\nPath={checkout}\n"
        return (
            (header + "GenericName[ko]=사진 뷰어\nComment=Browse and edit local photos\n"
             "Comment[ko]=사진 보기와 편집\n" + launch + " -- %f\n" + paths
             + "Icon=applications-graphics\nTerminal=false\nCategories=Graphics;Viewer;Photography;\n"
             "MimeType=image/png;image/jpeg;image/webp;image/bmp;\n"
             "Keywords=Photo;Image;Picture;\nKeywords[ko]=사진;이미지;그림;\n").encode(),
            (header + launch + "\n" + paths + "Icon=image-x-generic\nTerminal=false\n"
             "Categories=Graphics;Photography;\nKeywords=Photo;Image;사진;이미지;\n").encode(),
        )

    def test_photos_register_upgrades_exact_legacy_entries_and_keeps_default_apps(self):
        from apps.native.launcher import manage_apps

        checkout, python, entry = self.photos_fixture()
        config = self.root / "config"
        config.mkdir()
        mimeapps = config / "mimeapps.list"
        defaults = b"[Default Applications]\nimage/png=org.example.Override.desktop;\n"
        mimeapps.write_bytes(defaults)
        user_mimeapps = self.applications / "mimeapps.list"
        user_mimeapps.write_bytes(defaults)

        def action(name):
            return manage_apps(self.data, checkout, python, ["photos"], name)["photos"]

        with patch.dict(os.environ, self.env):
            for label, legacy in zip(("#516", "catalog"), self.legacy_photos(checkout, python)):
                with self.subTest(template=label):
                    entry.write_bytes(legacy)
                    identity = entry.stat().st_ino
                    self.assertEqual(action("status"), "legacy")
                    self.assertEqual((entry.stat().st_ino, entry.read_bytes()), (identity, legacy))
                    self.assertEqual(action("register"), "registered")
                    upgraded = entry.read_bytes()
                    self.assertIn(b"-m apps.native photos -- %f\n", upgraded)
                    self.assertIn(b"MimeType=image/png;image/jpeg;image/webp;image/bmp;\n", upgraded)
                    self.assertIn(b"X-Marshmallow-Managed=launcher\n", upgraded)
                    self.assertEqual(action("status"), "registered")
                    identity = entry.stat().st_ino
                    self.assertEqual(action("register"), "registered")
                    self.assertEqual((entry.stat().st_ino, entry.read_bytes()), (identity, upgraded))
                    self.assertEqual(action("remove"), "absent")
                    self.assertFalse(entry.exists())
            self.assertEqual(mimeapps.read_bytes(), defaults)
            self.assertEqual(user_mimeapps.read_bytes(), defaults)

    def test_photos_registration_preserves_overrides_and_foreign_legacy_entries(self):
        from apps.native.launcher import desktop_entry, manage_apps

        checkout, python, entry = self.photos_fixture()
        legacy, _ = self.legacy_photos(checkout, python)
        current = desktop_entry("photos", checkout, python)
        for contender in (legacy + b"NoDisplay=true\n",
                          current + b"NoDisplay=true\n",
                          self.legacy_photos(checkout / "other", python)[0],
                          self.legacy_photos(checkout, checkout / "other-python")[0]):
            with self.subTest(entry=contender):
                entry.write_bytes(contender)
                identity = entry.stat().st_ino
                for action in ("status", "register", "remove"):
                    result = manage_apps(self.data, checkout, python, ["photos"], action)
                    self.assertEqual(result, {"photos": "conflict"})
                    self.assertEqual((entry.stat().st_ino, entry.read_bytes()), (identity, contender))

    def test_photos_upgrade_retains_entry_replaced_at_publication(self):
        from apps.native import task_launcher
        from apps.native.launcher import manage_apps

        checkout, python, entry = self.photos_fixture()
        entry.write_bytes(self.legacy_photos(checkout, python)[0])
        override = self.applications / "external-save"
        user_bytes = b"edited in another desktop process"
        override.write_bytes(user_bytes)
        identity = override.stat().st_ino
        exchange = task_launcher._exchange_entries

        def replace_before_first_exchange(directory, staged_name, desktop_id):
            if override.exists():
                os.replace(override, entry)
            exchange(directory, staged_name, desktop_id)

        with patch.object(task_launcher, "_exchange_entries", side_effect=replace_before_first_exchange):
            result = manage_apps(self.data, checkout, python, ["photos"], "register")
        self.assertEqual(result, {"photos": "conflict"})
        self.assertEqual((entry.stat().st_ino, entry.read_bytes()), (identity, user_bytes))
        self.assertEqual(list(self.applications.iterdir()), [entry])

    def test_photos_upgrade_keeps_later_override_and_preserves_old_entry(self):
        import stat
        from apps.native import task_launcher
        from apps.native.launcher import manage_apps

        checkout, python, entry = self.photos_fixture()
        legacy = self.legacy_photos(checkout, python)[0]
        entry.write_bytes(legacy)
        sync = os.fsync
        user_bytes = b"later replacement"
        replaced = False

        def replace_after_durable_exchange(fd):
            nonlocal replaced
            sync(fd)
            if not replaced and stat.S_ISDIR(os.fstat(fd).st_mode):
                replacement = self.applications / "external-save"
                replacement.write_bytes(user_bytes)
                replacement.replace(entry)
                replaced = True

        with patch.object(task_launcher.os, "fsync", side_effect=replace_after_durable_exchange):
            result = manage_apps(self.data, checkout, python, ["photos"], "register")
        self.assertTrue(replaced)
        self.assertEqual(entry.read_bytes(), user_bytes)
        backups = list(self.applications.glob(".mallow-upgrade-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), legacy)
        self.assertIn(backups[0].name, result["photos"])

    def test_same_bundle_installer_entry_remains_managed(self):
        from apps.native.launcher import manage_apps
        qml = self.bundle / "apps/native/qml"
        qml.mkdir(parents=True)
        (qml / "Processes.qml").touch()
        self.applications.mkdir()
        entry = self.applications / "org.marshmallow.processes.desktop"
        raw = managed_entry(self.bundle)
        entry.write_bytes(raw)
        identity = entry.stat().st_ino
        for action in ("status", "register", "remove"):
            with self.subTest(action=action):
                self.assertEqual(manage_apps(self.data, self.bundle, sys.executable, ["processes"], action),
                                 {"processes": "managed"})
                self.assertEqual((entry.stat().st_ino, entry.read_bytes()), (identity, raw))
        wrong_bundle = self.bundle.with_name("other-install")
        self.assertEqual(manage_apps(self.data, wrong_bundle, sys.executable, ["processes"], "remove"),
                         {"processes": "conflict"})

    def test_missing_app_blocks_publication_even_with_valid_interpreter(self):
        from apps.native.launcher import manage_apps
        self.assertTrue(manage_apps(self.data, self.root, sys.executable, ["notes"], "register")["notes"]
                        .startswith("error: "))
        self.assertFalse(self.data.exists())

    def test_launcher_enforces_desktop_user_authorization(self):
        from apps.native import launcher
        with patch.object(launcher.os, "getuid", return_value=0), redirect_stderr(io.StringIO()):
            self.assertEqual(launcher.main(["register", "files"]), 1)
        with patch.object(launcher.os, "geteuid", return_value=os.getuid() + 1), redirect_stderr(io.StringIO()):
            self.assertEqual(launcher.main(["register", "files"]), 1)
        self.assertFalse(self.data.exists())
        self.assertFalse(self.applications.exists())

    def test_installed_launcher_uses_real_payload_and_preserves_managed_status(self):
        for relative, source in native_sources(ROOT).items():
            target = self.bundle / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        self.applications.mkdir()
        entry = self.applications / "org.marshmallow.processes.desktop"
        raw = managed_entry(self.bundle)
        entry.write_bytes(raw)
        with bundle_lock(self.bundle.parent, exclusive=True):
            blocked = self.cli("register", "files", cwd=self.bundle)
        self.assertEqual(blocked.returncode, 1, blocked.stdout + blocked.stderr)
        self.assertIn("설치를 확인할 수 없습니다", blocked.stderr)
        self.assertFalse((self.applications / "org.marshmallow.files.desktop").exists())

        for action, code in (("status", 0), ("register", 0), ("remove", 1)):
            result = self.cli(action, "processes", cwd=self.bundle)
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            self.assertIn("설치 관리자가 등록했습니다", result.stdout)
            self.assertEqual(entry.read_bytes(), raw)

        published = self.cli("register", "files", cwd=self.bundle)
        self.assertEqual(published.returncode, 0, published.stdout + published.stderr)
        files = self.applications / "org.marshmallow.files.desktop"
        self.assertIn(b"Path=" + str(self.bundle).replace(" ", r"\s").encode(), files.read_bytes())

    def test_doctor_with_missing_qt_is_read_only(self):
        result = self.cli("doctor", "files")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("기본 Qt 런타임", result.stderr)
        self.assertFalse(self.data.exists())
