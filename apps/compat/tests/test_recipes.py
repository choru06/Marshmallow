# SPDX-License-Identifier: MIT
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.__main__ import main
from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, execute, make_plan
from apps.compat.recipes import WineRecipe, apply_recipe


class RecipeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.prefix = self.base / "prefix"
        self.prefix.mkdir(mode=0o700)
        self.target = self.base / "app.exe"
        self.target.write_bytes(b"test")
        self.engine = self.base / "wine"
        self.engine.write_bytes(b"mock")
        self.engine.chmod(0o700)
        self.store = Catalog(self.base / "catalog", planner=lambda engine, target, prefix:
                             make_plan(engine, target, prefix, lookup=lambda _: str(self.engine)))
        self.app_id = self.store.add("Test", "wine", str(self.target), str(self.prefix))["id"]
        self.record = self.store.root / (self.app_id + ".json")

    def configure(self, **kw):
        current = self.store.recipe(self.app_id)
        return self.store.configure(self.app_id, current["revision"], WineRecipe(**kw).public())

    def test_v1_no_migration_on_read(self):
        raw = self.record.read_bytes()
        current = self.store.recipe(self.app_id)
        self.assertEqual(current["revision"], self.app_id)
        self.assertEqual(current["recipe"], WineRecipe().public())
        self.assertEqual(self.record.read_bytes(), raw)
        self.assertEqual(dict(self.store.plan(self.app_id).environment), {"WINEPREFIX": str(self.prefix)})

    def test_typed_recipe_mapping(self):
        result = self.configure(graphics="native-first", debug="quiet", hud="device-fps", dxvk_fps=40)
        self.assertTrue(result["changed"])
        env = dict(self.store.plan(self.app_id).environment)
        self.assertEqual(env, {"WINEPREFIX": str(self.prefix), "WINEDLLOVERRIDES": "d3d9,d3d10core,d3d11,dxgi=n,b",
                               "WINEDEBUG": "-all", "DXVK_HUD": "devinfo,fps", "DXVK_CONFIG": "dxvk.maxFrameRate = 40"})
        self.assertNotIn("DXVK_FRAME_RATE", env)
        self.assertEqual(self.store.recipe(self.app_id)["recipe"], result["recipe"])

    def test_builtin_and_debug(self):
        env = WineRecipe(graphics="builtin", debug="dll-load", hud="fps").environment()
        self.assertEqual(env, {"WINEDLLOVERRIDES": "d3d9,d3d10core,d3d11,dxgi=b",
                               "WINEDEBUG": "+loaddll", "DXVK_HUD": "fps"})

    def test_invalid_values_rejected_before_write(self):
        before = self.record.read_bytes()
        for data in ({"graphics": "default"}, WineRecipe(dxvk_fps=True).public(),
                     WineRecipe(dxvk_fps=241).public(), WineRecipe(dxvk_fps=14).public(),
                     WineRecipe(graphics="native;evil").public(),
                     dict(WineRecipe().public(), command="sh"), WineRecipe(hud=["fps"]).public()):
            with self.subTest(data=data), self.assertRaises(CompatError):
                self.store.configure(self.app_id, self.app_id, data)
        self.assertEqual(self.record.read_bytes(), before)

    def test_conflict_and_noop_preserve_file(self):
        first = self.configure(debug="quiet")
        original = self.record.stat()
        with self.assertRaises(CompatError):
            self.store.configure(self.app_id, self.app_id, WineRecipe(hud="fps").public())
        noop = self.store.configure(self.app_id, first["revision"], first["recipe"])
        self.assertFalse(noop["changed"])
        self.assertEqual(noop["revision"], first["revision"])
        self.assertEqual(self.record.stat().st_ino, original.st_ino)

    def test_reset_preserves_target_and_registration(self):
        before = json.loads(self.record.read_text())
        self.configure(graphics="native-first", dxvk_fps=30)
        self.configure()
        after = json.loads(self.record.read_text())
        self.assertEqual(after["recipe"], WineRecipe().public())
        for key in ("id", "name", "engine", "target", "prefix", "file_identity", "prefix_identity"):
            self.assertEqual(before[key], after[key])
        self.assertTrue(self.target.exists())
        self.assertTrue(self.prefix.exists())

    def test_old_plan_refuses_changed_recipe_or_removed_record(self):
        old = self.store.plan(self.app_id)
        self.configure(debug="quiet")
        new = self.store.plan(self.app_id)
        with patch("apps.compat.core.os.geteuid", return_value=1000), patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(CompatError):
                execute(old)
            run.assert_not_called()
            self.store.remove(self.app_id)
            with self.assertRaises(CompatError):
                execute(new)
            run.assert_not_called()

    def test_config_does_not_reapprove_modified_file(self):
        self.target.write_bytes(b"replacement")
        self.configure(debug="quiet")
        with self.assertRaises(CompatError):
            self.store.plan(self.app_id)

    def test_nonwine_and_install_rejected(self):
        steam = self.store.add("Steam", "steam", "123")["id"]
        for fn in (lambda: self.store.recipe(steam),
                   lambda: self.store.configure(steam, steam, WineRecipe().public())):
            with self.assertRaises(CompatError):
                fn()
        installer = self.base / "setup.msi"
        installer.write_bytes(b"test")
        plan = make_plan("wine", str(installer), str(self.prefix), lookup=lambda _: str(self.engine))
        with self.assertRaises(CompatError):
            apply_recipe(plan, WineRecipe())

    def test_lock_conflict_and_write_failure_preserve_record(self):
        old = self.record.read_bytes()
        fd = self.store.open_dir()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(CompatError):
                self.configure(debug="quiet")
            with self.assertRaises(CompatError):
                self.store.remove(self.app_id)
        finally:
            os.close(fd)
        with patch("apps.compat.catalog.os.replace", side_effect=OSError("failure")):
            with self.assertRaises(CompatError):
                self.configure(debug="quiet")
        self.assertEqual(self.record.read_bytes(), old)
        self.assertEqual(list(self.store.root.iterdir()), [self.record])

    def test_corrupt_duplicate_json_fails_closed(self):
        self.configure(debug="quiet")
        original = self.record.read_text()
        self.record.write_text(original.replace('"debug": "quiet"', '"debug": "default", "debug": "quiet"'))
        self.assertEqual(self.store.list()["invalid_count"], 1)
        with self.assertRaises(CompatError):
            self.store.plan(self.app_id)

    def test_cli_configure_and_run_apply_only_to_child(self):
        original = os.environ.copy()
        with patch("apps.compat.__main__.Catalog", return_value=self.store), \
                patch("apps.compat.core.os.geteuid", return_value=1000), \
                patch("apps.compat.core.subprocess.run") as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["catalog", "recipe", self.app_id]), 0)
            self.assertEqual(main(["catalog", "configure", self.app_id, "--revision", self.app_id,
                                   "--graphics", "native-first", "--dxvk-fps", "60"]), 0)
            run.assert_not_called()
            run.return_value.returncode = 0
            self.assertEqual(main(["catalog", "run", self.app_id]), 0)
            self.assertEqual(run.call_args.kwargs["env"]["DXVK_CONFIG"], "dxvk.maxFrameRate = 60")
            self.assertEqual(run.call_args.kwargs["env"]["WINEPREFIX"], str(self.prefix))
            self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(dict(os.environ), original)


if __name__ == "__main__":
    unittest.main()
