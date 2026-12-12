# SPDX-License-Identifier: MIT
import contextlib
import fcntl
import io
import json
import shutil
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.__main__ import main
from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, execute, make_plan
from apps.compat.engines import capture_bundle
from apps.compat.prefixes import PrefixManager
from apps.compat.recipes import WineRecipe


class EngineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "prefixes"
        self.bin = self.base / "Wine 10" / "bin"
        self.bin.mkdir(parents=True)
        for name in ("wine", "wineboot", "wineserver"):
            binary = self.bin / name
            binary.write_bytes(b"test")
            binary.chmod(0o700)
        self.manager = PrefixManager(self.root, lookup=lambda _: None)
        self.path = self.root / "work"
        self.target = self.base / "app.exe"
        self.target.write_bytes(b"test")
        for patcher in (patch("apps.compat.prefixes.root_path", return_value=self.root),
                        patch("apps.compat.prefixes.os.geteuid", return_value=1000)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.manager.create("work")

    def bind(self):
        return self.manager.bind("work", str(self.bin))

    def layout(self):
        (self.path / "drive_c").mkdir()
        (self.path / "system.reg").write_text("test")
        (self.path / "user.reg").write_text("test")

    def plan(self):
        return make_plan("wine", str(self.target), str(self.path), lookup=lambda _: None)

    def test_bind_no_process_and_empty_layout(self):
        with patch("apps.compat.prefixes.subprocess.run") as run:
            result = self.bind()
            run.assert_not_called()
        self.assertEqual(result["bin_dir"], str(self.bin))
        self.assertEqual(self.manager.detail("work")["state"], "empty")
        self.assertEqual(self.manager.engine("work")["engine"], "explicit-bundle")
        self.assertEqual([p.name for p in self.path.iterdir()], [".mallow-engine-required"])
        self.assertEqual((self.root / ".engine-work.json").stat().st_mode & 0o777, 0o600)

    def test_missing_or_unsafe_bundle(self):
        for path in ("relative", str(self.base / "missing"), str(self.bin) + ":other"):
            with self.assertRaises(CompatError):
                capture_bundle(path)
        (self.bin / "wineboot").chmod(0o777)
        with self.assertRaises(CompatError):
            self.bind()
        self.assertFalse((self.root / ".engine-work.json").exists())

    def test_links_confined_to_bundle(self):
        wine = self.bin / "wine"
        wine.rename(self.bin / "wine64")
        wine.symlink_to("wine64")
        self.bind()
        self.assertEqual(self.plan().argv[0], str(wine))
        wine.unlink()
        wine.symlink_to(self.target)
        with self.assertRaises(CompatError):
            self.plan()

    def during_bundle_access(self, name, mutate):
        access = os.access

        def inject(path, mode):
            if Path(path).name == name and mode == os.X_OK:
                mutate()
            return access(path, mode)

        return patch.object(os, "access", side_effect=inject)

    def test_bundle_rejects_outside_link_after_metadata_check(self):
        outside = self.base / "outside"
        outside.write_bytes(b"outside")
        outside.chmod(0o700)
        wine = self.bin / "wine"

        def swap():
            wine.rename(self.bin / "saved-wine")
            wine.symlink_to(outside)

        with self.during_bundle_access("wine", swap), self.assertRaises(CompatError):
            capture_bundle(str(self.bin))
        self.assertFalse((self.root / ".engine-work.json").exists())

    def test_bundle_rejects_unsafe_mode_after_metadata_check(self):
        def change_mode():
            (self.bin / "wine").chmod(0o777)

        with self.during_bundle_access("wine", change_mode), self.assertRaises(CompatError):
            capture_bundle(str(self.bin))

    def test_bundle_rechecks_earlier_entry_after_later_check(self):
        def edit():
            (self.bin / "wine").write_bytes(b"changed")

        with self.during_bundle_access("wineserver", edit), self.assertRaises(CompatError):
            capture_bundle(str(self.bin))

    def test_bundle_rejects_directory_replaced_during_checks(self):
        retired = self.base / "retired"

        def swap():
            self.bin.rename(retired)
            shutil.copytree(retired, self.bin)

        with self.during_bundle_access("wine", swap), self.assertRaises(CompatError):
            capture_bundle(str(self.bin))

    def test_binding_immutable_and_nonempty_rejected(self):
        self.bind()
        record = self.root / ".engine-work.json"
        old = record.read_bytes()
        with self.assertRaises(CompatError):
            self.bind()
        self.assertEqual(record.read_bytes(), old)
        self.manager.create("other")
        (self.root / "other" / "data").write_text("existing")
        with self.assertRaises(CompatError):
            self.manager.bind("other", str(self.bin))

    def test_init_uses_bundle_and_clean_env(self):
        self.bind()
        plan = self.manager.plan_init("work")
        self.assertEqual(plan.argv, (str(self.bin / "wineboot"), "--init"))
        self.assertEqual(plan.wine_engine_dir, str(self.bin))
        with patch.dict(os.environ, {"WINELOADER": "/wrong", "WINESERVER": "/wrong", "PATH": "/usr/bin"}), \
                patch("apps.compat.prefixes.subprocess.run") as run:
            run.return_value.returncode = 0
            self.manager.initialize("work")
            env = run.call_args.kwargs["env"]
        self.assertEqual(env["WINELOADER"], str(self.bin / "wine"))
        self.assertEqual(env["WINESERVER"], str(self.bin / "wineserver"))
        self.assertEqual(env["PATH"], str(self.bin) + ":/usr/bin")
        self.assertEqual(env["WINEPREFIX"], str(self.path))

    def test_launch_and_wait_same_bundle(self):
        self.bind()
        self.layout()
        with patch("apps.compat.core.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(execute(self.plan()), 0)
            self.assertEqual(run.call_args.args[0][0], str(self.bin / "wine"))
            self.assertEqual(run.call_args.kwargs["env"]["WINESERVER"], str(self.bin / "wineserver"))
        calls = []
        def runner(argv, **kw):
            calls.append((argv, kw))
            return "ok", ""
        result = self.manager.wait("work", runner=runner)
        self.assertEqual(calls[0][0], (str(self.bin / "wineserver"), "--wait"))
        self.assertEqual(calls[0][1]["env"]["WINELOADER"], str(self.bin / "wine"))
        self.assertFalse(result["safe_to_backup"])

    def test_engine_change_blocks_all_paths(self):
        self.bind()
        plan = self.plan()
        self.layout()
        (self.bin / "wineboot").write_bytes(b"updated")
        with patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(CompatError):
                execute(plan)
            run.assert_not_called()
        with self.assertRaises(CompatError):
            self.plan()
        with self.assertRaises(CompatError):
            self.manager.wait("work", runner=lambda *a, **k: self.fail("no call"))

    def test_removed_record_invalidates_existing_plan(self):
        self.bind()
        self.layout()
        plan = self.plan()
        (self.root / ".engine-work.json").unlink()
        with patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(CompatError):
                execute(plan)
            run.assert_not_called()

    def test_missing_binding_refuses_fresh_plan_and_init(self):
        self.bind()
        (self.root / ".engine-work.json").unlink()
        with self.assertRaises(CompatError):
            self.plan()
        with self.assertRaises(CompatError):
            self.manager.plan_init("work")
        with self.assertRaises(CompatError):
            self.manager.engine("work")

    def test_missing_marker_refuses_binding(self):
        self.bind()
        (self.path / ".mallow-engine-required").unlink()
        with self.assertRaises(CompatError):
            self.plan()

    def test_failed_publish_stays_fail_closed(self):
        with patch("apps.compat.engines.os.link", side_effect=OSError("failure")):
            with self.assertRaises(CompatError):
                self.bind()
        self.assertTrue((self.path / ".mallow-engine-required").exists())
        with self.assertRaises(CompatError):
            self.manager.plan_init("work")

    def replacement_binding(self, original):
        other = self.base / "Other Wine" / "bin"
        shutil.copytree(self.bin, other)
        folder, entries = capture_bundle(str(other))
        value = json.loads(original)
        value["bundle"] = folder
        value["identities"] = [[p, d, list(fp)] for p, d, fp in entries]
        return json.dumps(value).encode("utf-8"), folder

    def test_link_boundary_never_publishes_a_different_valid_bundle(self):
        link = os.link
        retired = self.root / "retired-engine"
        replacements = []
        def swap(*args, **kwargs):
            stage = next(self.root.glob(".tmp-engine-*"))
            stage.rename(retired)
            raw, folder = self.replacement_binding(retired.read_bytes())
            stage.write_bytes(raw)
            stage.chmod(0o600)
            replacements.append((stage, folder))
            return link(*args, **kwargs)
        with patch("apps.compat.engines.os.link", side_effect=swap):
            with self.assertRaises(CompatError):
                self.bind()
        record = self.root / ".engine-work.json"
        self.assertEqual(json.loads(record.read_bytes())["bundle"], str(self.bin))
        self.assertTrue(os.path.samefile(record, retired))
        stage, folder = replacements[0]
        self.assertEqual(json.loads(stage.read_bytes())["bundle"], folder)
        self.assertTrue((self.path / ".mallow-engine-required").exists())

    def test_postpublication_swap_of_valid_bundle_is_not_success(self):
        sync = os.fsync
        record = self.root / ".engine-work.json"
        retired = self.root / "retired-engine"
        def swap(fd):
            sync(fd)
            if record.exists() and not retired.exists():
                record.rename(retired)
                raw, _ = self.replacement_binding(retired.read_bytes())
                record.write_bytes(raw)
                record.chmod(0o600)
        with patch("apps.compat.engines.os.fsync", side_effect=swap):
            with self.assertRaises(CompatError):
                self.bind()
        self.assertEqual(json.loads(retired.read_bytes())["bundle"], str(self.bin))
        self.assertNotEqual(json.loads(record.read_bytes())["bundle"], str(self.bin))
        self.assertTrue((self.path / ".mallow-engine-required").exists())

    def test_version_query_scoped_and_bounded(self):
        self.bind()
        calls = []
        def runner(argv, **kw):
            calls.append((argv, kw))
            return "ok", "wine-10.0 (Staging)\n"
        result = self.manager.version("work", runner=runner)
        self.assertEqual(result["version"], "wine-10.0 (Staging)")
        self.assertEqual(result["verification"], "reported-version-only")
        self.assertEqual(calls[0][0], (str(self.bin / "wine"), "--version"))
        self.assertEqual(calls[0][1]["timeout"], 4)
        self.assertEqual(calls[0][1]["limit"], 4096)
        self.assertEqual(calls[0][1]["env"]["WINESERVER"], str(self.bin / "wineserver"))
        for status, output in (("ok", "wine-10.0\nunexpected"), ("timeout", "")):
            self.assertIsNone(self.manager.version("work", runner=lambda *a, **k: (status, output))["version"])

    def test_prefix_replacement_and_malformed_record(self):
        self.bind()
        self.path.rename(self.root / "old")
        self.path.mkdir(mode=0o700)
        with self.assertRaises(CompatError):
            self.manager.engine("work")
        record = self.root / ".engine-work.json"
        record.write_text('{"version":1,"version":1}')
        with self.assertRaises(CompatError):
            self.plan()

    def test_lock_conflict_no_binding(self):
        with self.manager.open_root() as root_fd, self.manager.open_prefix(root_fd, "work") as fd:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaises(CompatError):
                self.bind()
        self.assertFalse((self.root / ".engine-work.json").exists())

    def test_catalog_recipe_preserves_engine(self):
        self.bind()
        self.layout()
        store = Catalog(self.base / "catalog")
        app = store.add("App", "wine", str(self.target), str(self.path))
        store.configure(app["id"], app["id"], WineRecipe(dxvk_fps=40).public())
        plan = store.plan(app["id"])
        self.assertEqual(plan.wine_engine_dir, str(self.bin))
        self.assertEqual(dict(plan.environment)["DXVK_CONFIG"], "dxvk.maxFrameRate = 40")

    def test_system_default_and_cli(self):
        self.assertEqual(self.manager.engine("work")["engine"], "system-path")
        with patch("apps.compat.__main__.PrefixManager", return_value=self.manager), \
                contextlib.redirect_stdout(io.StringIO()), patch("apps.compat.prefixes.subprocess.run") as run:
            self.assertEqual(main(["prefix", "bind", "work", str(self.bin)]), 0)
            self.assertEqual(main(["prefix", "engine", "work"]), 0)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
