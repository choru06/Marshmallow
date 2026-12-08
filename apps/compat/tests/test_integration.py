# SPDX-License-Identifier: MIT
import contextlib
import fcntl
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from apps.compat import __main__ as cli, backup, graphics, scopes
from apps.compat.catalog import Catalog
from apps.compat.components import ComponentManager
from apps.compat.core import CompatError
from apps.compat.prefixes import PrefixManager
from apps.compat.recipes import WineRecipe


class UnifiedCLITests(unittest.TestCase):
    def test_features_delegate_exact_arguments_and_exit_codes(self):
        cases = {
            "graphics": ["plan", "dxvk", "--source", "/path with spaces"],
            "components": ["plan", "work", "saved", "vcrun2022"],
            "backup": ["create", "work", "saved", "--confirm-offline"],
            "pressure": ["--peak-mib", "1024", "--reserve-mib", "512"],
            "energy": ["measure", "--duration", "60"],
            "measurement": ["snapshot", "--pid", "123"],
            "scopes": ["run", "a" * 32],
        }
        self.assertEqual(set(cases), set(cli.FEATURES))
        for name, args in cases.items():
            with self.subTest(name=name), patch("apps.compat.__main__.import_module") as load:
                load.return_value.main.return_value = 7
                self.assertEqual(cli.main([name, *args]), 7)
                load.assert_called_once_with("." + name, "apps.compat")
                load.return_value.main.assert_called_once_with(args)

    def test_legacy_doctor_and_top_help_do_not_load_features(self):
        with patch("apps.compat.__main__.import_module") as load, \
                patch("apps.compat.__main__.probe", return_value={}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["doctor"]), 0)
            with self.assertRaises(SystemExit) as exc:
                cli.main(["--help"])
            self.assertEqual(exc.exception.code, 0)
            for name in cli.FEATURES:
                self.assertIn(name, out.getvalue())
            load.assert_not_called()

    def test_option_terminator_cannot_bypass_feature_dispatch(self):
        with patch("apps.compat.__main__.import_module") as load, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exc:
                cli.main(["--", "graphics"])
            self.assertEqual(exc.exception.code, 2)
            load.assert_not_called()

    def test_feature_help_and_invalid_input_use_original_parser(self):
        for name in cli.FEATURES:
            with self.subTest(name=name), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    cli.main([name, "--help"])
                self.assertEqual(exc.exception.code, 0)
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    cli.main([name, "--not-a-real-option"])
                self.assertEqual(exc.exception.code, 2)


class CrossFeatureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "prefixes"
        self.manager = PrefixManager(self.root, lookup=lambda _: None)
        self.store = Catalog(self.base / "catalog")
        self.backups = backup.BackupManager(self.manager, self.base / "backups")
        self.bin = self.base / "wine-bin"
        self.bin.mkdir()
        for name in ("wine", "wineboot", "wineserver"):
            binary = self.bin / name
            binary.write_bytes(b"mock")
            binary.chmod(0o700)
        self.target = self.base / "app.exe"
        self.target.write_bytes(b"mock")
        for patcher in (patch("apps.compat.prefixes.root_path", return_value=self.root),
                        patch("apps.compat.prefixes.os.geteuid", return_value=1000),
                        patch("apps.compat.scopes.require_user")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_prefix(self, name, bound=False):
        self.manager.create(name)
        if bound:
            self.manager.bind(name, str(self.bin))
        path = self.root / name
        (path / "drive_c" / "windows" / "system32").mkdir(parents=True)
        (path / "system.reg").write_text("system")
        (path / "user.reg").write_text("user")
        return path

    def test_real_binding_refused_by_backup_without_writing(self):
        path = self.make_prefix("bound", bound=True)
        before = (path / ".mallow-engine-required").stat()
        with self.assertRaises(CompatError):
            self.backups.create("bound", "saved", offline=True)
        self.assertFalse((self.base / "backups" / "saved").exists())
        self.assertEqual((path / ".mallow-engine-required").stat().st_ino, before.st_ino)
        self.assertEqual(self.manager.engine("bound")["bin_dir"], str(self.bin))

    def test_scope_digest_includes_engine_binding_and_recipe_revision(self):
        path = self.make_prefix("bound", bound=True)
        app = self.store.add("App", "wine", str(self.target), str(path))
        plan = scopes.eligible_plan(app["id"], self.store, self.manager)
        digest = scopes.plan_digest(plan)
        self.assertEqual(plan.wine_engine_dir, str(self.bin))
        self.store.configure(app["id"], app["id"], WineRecipe(dxvk_fps=40).public())
        updated = scopes.eligible_plan(app["id"], self.store, self.manager)
        self.assertNotEqual(digest, scopes.plan_digest(updated))
        self.assertEqual(dict(updated.environment)["DXVK_CONFIG"], "dxvk.maxFrameRate = 40")
        observer, executor = Mock(), Mock()
        with self.assertRaises(CompatError):
            scopes.in_scope(app["id"], "mallow-compat-" + "a" * 32 + ".scope", digest,
                            store=self.store, manager=self.manager, observer=observer, executor=executor)
        observer.assert_not_called()
        executor.assert_not_called()

    def test_shared_launch_lock_blocks_backup_and_graphics_inspection(self):
        path = self.make_prefix("plain")
        with self.manager.open_root() as root_fd, self.manager.open_prefix(root_fd, "plain") as fd:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaises(CompatError):
                self.backups.create("plain", "saved", offline=True)
            with self.assertRaises(CompatError):
                graphics.prefix_inventory("dxvk", "x86_64", str(path), "wow64")
        self.assertEqual(graphics.prefix_inventory("dxvk", "x86_64", str(path), "wow64")
                         ["files"]["dxgi.dll"]["status"], "missing")

    def test_component_transaction_real_backup_and_restore(self):
        path = self.make_prefix("plain")
        library = path / "drive_c" / "windows" / "system32" / "example.dll"
        library.write_bytes(b"before")
        manager = ComponentManager(self.manager, self.backups,
                                   resolve=lambda name: {"path": "/usr/bin/" + name, "identity": [name, 1]},
                                   wait=lambda *a, **k: ("ok", ""), terminal=lambda: True)
        plan = manager.plan("plain", "saved", ["vcrun2022"])
        def install(argv, **kwargs):
            self.assertEqual(argv, plan["argv"])
            self.assertEqual(kwargs["env"]["WINEPREFIX"], str(path))
            self.assertTrue((self.base / "backups" / "saved" / "manifest.json").is_file())
            library.write_bytes(b"after")
            (path / "winetricks.log").write_text("vcrun2022\n")
            return Mock(returncode=0)
        result = manager.apply("plain", "saved", ["vcrun2022"], plan["digest"],
                               offline=True, runner=install)
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(result["log"]["recorded"], ["vcrun2022"])
        self.assertEqual(library.read_bytes(), b"after")
        self.backups.restore("saved", "clone")
        self.assertEqual((self.root / "clone" / library.relative_to(path)).read_bytes(), b"before")
        self.assertFalse((self.root / "clone" / "winetricks.log").exists())

    def test_component_plan_refuses_cooperative_launch_lock(self):
        self.make_prefix("plain")
        manager = ComponentManager(self.manager, self.backups,
                                   resolve=lambda name: {"path": "/usr/bin/" + name, "identity": [name, 1]},
                                   wait=lambda *a, **k: ("ok", ""), terminal=lambda: True)
        with self.manager.open_root() as root_fd, self.manager.open_prefix(root_fd, "plain") as fd:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaises(CompatError):
                manager.plan("plain", "saved", ["dxvk"])
        self.assertFalse((self.base / "backups").exists())

    def test_backup_restores_new_prefix_without_engine_or_registration(self):
        original = self.make_prefix("plain")
        self.backups.create("plain", "saved", offline=True)
        self.backups.restore("saved", "clone")
        restored = self.root / "clone"
        self.assertEqual((restored / "user.reg").read_bytes(), (original / "user.reg").read_bytes())
        self.assertEqual(self.manager.engine("clone")["engine"], "system-path")
        self.assertFalse((restored / ".mallow-engine-required").exists())
        self.assertFalse(self.store.root.exists())


if __name__ == "__main__":
    unittest.main()
