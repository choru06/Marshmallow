# SPDX-License-Identifier: MIT
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, make_plan
from apps.compat.gui_model import ManagerModel
from apps.compat.recipes import WineRecipe


class GuiRecipeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        binary = root / "wine"
        binary.write_bytes(b"mock")
        binary.chmod(0o700)
        prefix = root / "prefix"
        prefix.mkdir(mode=0o700)
        target = root / "app.exe"
        target.write_bytes(b"mock")
        self.store = Catalog(root / "catalog", planner=lambda e,t,p: make_plan(e,t,p,lookup=lambda _: str(binary)))
        self.app = self.store.add("Test", "wine", str(target), str(prefix))
        self.app_id = self.app["id"]
        self.executor = Mock()
        self.model = ManagerModel(self.store, Mock(), executor=self.executor)

    def load(self):
        return self.model.load_recipe(self.app_id, "Test")

    def save(self, revision, fps=40):
        return self.model.save_recipe(self.app_id, revision, "native-first", "quiet", "fps", fps)

    def test_load_is_read_only_and_defaults(self):
        path = self.store.root / (self.app_id + ".json")
        before = path.read_bytes(), path.stat().st_mtime_ns
        editor = self.load()
        self.assertEqual(editor["recipe"], WineRecipe().public())
        self.assertEqual(editor["revision"], self.app_id)
        self.assertEqual(before, (path.read_bytes(), path.stat().st_mtime_ns))
        self.executor.assert_not_called()

    def test_save_affects_next_plan_and_preserves_registration(self):
        old = self.store.plan(self.app_id)
        result = self.save(self.load()["revision"])
        new = self.store.plan(self.app_id)
        self.assertTrue(result["changed"])
        self.assertEqual(new.argv, old.argv)
        self.assertEqual(dict(new.environment)["WINEPREFIX"], dict(old.environment)["WINEPREFIX"])
        self.assertEqual(dict(new.environment)["DXVK_CONFIG"], "dxvk.maxFrameRate = 40")
        self.assertEqual(self.load()["revision"], result["revision"])
        self.executor.assert_not_called()

    def test_concurrent_edit_fails_without_overwrite(self):
        first, second = self.load(), self.load()
        result = self.save(first["revision"], 40)
        with self.assertRaises(CompatError):
            self.save(second["revision"], 60)
        self.assertEqual(self.load()["revision"], result["revision"])
        self.assertEqual(self.load()["recipe"]["dxvk_fps"], 40)

    def test_noop_and_reset(self):
        result = self.save(self.load()["revision"])
        unchanged = self.save(result["revision"])
        self.assertFalse(unchanged["changed"])
        self.assertEqual(unchanged["revision"], result["revision"])
        self.model.save_recipe(self.app_id, result["revision"], "default", "default", "default", 0)
        self.assertEqual(self.load()["recipe"], WineRecipe().public())

    def test_invalid_values_do_not_write(self):
        revision = self.load()["revision"]
        for fps in (True, -1, 1, 14, 241, "60"):
            with self.assertRaises(CompatError):
                self.save(revision, fps)
        with self.assertRaises(CompatError):
            self.model.save_recipe(self.app_id, revision, "arbitrary", "quiet", "fps", 60)
        self.assertEqual(self.load()["revision"], revision)

    def test_stale_name_and_removed_registration(self):
        with self.assertRaises(CompatError):
            self.model.load_recipe(self.app_id, "Different")
        revision = self.load()["revision"]
        self.store.remove(self.app_id)
        with self.assertRaises(CompatError):
            self.save(revision)
        self.executor.assert_not_called()

    def test_nonwine_refused(self):
        fake = Mock()
        fake.list.return_value = {"apps": [{"id": self.app_id, "name": "Test", "engine": "appimage"}]}
        model = ManagerModel(fake, Mock())
        with self.assertRaises(CompatError):
            model.load_recipe(self.app_id, "Test")
        fake.recipe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
