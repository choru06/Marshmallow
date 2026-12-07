# SPDX-License-Identifier: MIT
import contextlib
import fcntl
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.__main__ import main
from apps.compat.core import CompatError, execute, make_plan
from apps.compat.prefixes import PrefixManager


class PrefixTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "prefixes"
        self.binary = self.base / "wineboot"
        self.binary.write_bytes(b"mock")
        self.binary.chmod(0o700)
        self.manager = PrefixManager(self.root, lookup=lambda _: str(self.binary))

    def create(self, name="work"):
        with patch("apps.compat.prefixes.os.geteuid", return_value=1000):
            return self.manager.create(name)

    def test_missing_list_is_read_only(self):
        self.assertEqual(self.manager.list()["prefixes"], [])
        self.assertFalse(self.root.exists())

    def test_create_private_without_wine_or_subprocess(self):
        manager = PrefixManager(self.root, lookup=lambda _: None)
        with patch("apps.compat.prefixes.os.geteuid", return_value=1000), \
                patch("apps.compat.prefixes.subprocess.run") as run:
            result = manager.create("work")
        run.assert_not_called()
        self.assertEqual(result["state"], "empty")
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / "work").stat().st_mode & 0o777, 0o700)
        self.assertEqual(manager.list()["prefixes"], [{"name": "work", "state": "empty"}])

    def test_invalid_name_no_write(self):
        for name in ("", "../escape", "a/b", ".hidden", "-arg", "a\nb", "a"*65):
            with self.subTest(name=name), self.assertRaises(CompatError):
                self.create(name)
        self.assertFalse(self.root.exists())

    def test_duplicate_preserves_data(self):
        self.create()
        existing = self.root / "work" / "user.reg"
        existing.write_text("preserve")
        with self.assertRaises(CompatError):
            self.create()
        self.assertEqual(existing.read_text(), "preserve")
        self.assertEqual(self.manager.detail("work")["state"], "partial-or-unknown")

    def test_shared_and_linked_paths_rejected(self):
        self.root.mkdir(mode=0o755)
        self.root.chmod(0o755)
        with self.assertRaises(CompatError):
            self.manager.list()
        self.root.rmdir()
        self.root.symlink_to(self.base)
        with self.assertRaises(CompatError):
            self.create()
        self.root.unlink()
        self.create()
        (self.root / "link").symlink_to(self.root / "work")
        (self.root / "shared").mkdir(mode=0o755)
        self.assertEqual(self.manager.list()["invalid_count"], 2)
        with self.assertRaises(CompatError):
            self.manager.detail("link")

    def test_layout_hints_and_no_reinitialize(self):
        self.create()
        prefix = self.root / "work"
        (prefix / "drive_c").mkdir()
        (prefix / "user.reg").write_text("test")
        (prefix / "system.reg").write_text("test")
        self.assertEqual(self.manager.detail("work")["state"], "layout-present")
        with self.assertRaises(CompatError):
            self.manager.plan_init("work")
        (prefix / "system.reg").unlink()
        (prefix / "system.reg").symlink_to(self.binary)
        self.assertEqual(self.manager.detail("work")["state"], "partial-or-unknown")

    def test_plan_no_execution_or_initialization(self):
        self.create()
        with patch("apps.compat.prefixes.subprocess.run") as run:
            plan = self.manager.plan_init("work")
        self.assertEqual(plan.argv, (str(self.binary), "--init"))
        self.assertEqual(plan.operation, "initialize-prefix")
        self.assertEqual(dict(plan.environment), {"WINEPREFIX": str(self.root / "work")})
        self.assertEqual(list((self.root / "work").iterdir()), [])
        run.assert_not_called()

    def test_explicit_init_scoped_and_honest(self):
        self.create()
        with patch("apps.compat.prefixes.os.geteuid", return_value=1000), \
                patch.dict(os.environ, {"WINEPREFIX": "/wrong", "WINEARCH": "win32",
                                       "WINELOADER": "/wrong", "WINESERVER": "/wrong"}), \
                patch("apps.compat.prefixes.subprocess.run") as run:
            run.return_value.returncode = 7
            result = self.manager.initialize("work")
        self.assertEqual(result["returncode"], 7)
        self.assertEqual(result["verification"], "invocation-returned")
        self.assertEqual(result["state"], "empty")
        self.assertEqual(run.call_args.args[0], (str(self.binary), "--init"))
        self.assertEqual(run.call_args.kwargs["env"]["WINEPREFIX"], str(self.root / "work"))
        self.assertNotIn("WINEARCH", run.call_args.kwargs["env"])
        self.assertNotIn("WINESERVER", run.call_args.kwargs["env"])
        self.assertFalse(run.call_args.kwargs["shell"])

    def test_missing_engine_and_nonempty_never_execute(self):
        self.create()
        with patch("apps.compat.prefixes.os.geteuid", return_value=1000), \
                patch("apps.compat.prefixes.subprocess.run") as run:
            with self.assertRaises(CompatError):
                PrefixManager(self.root, lookup=lambda _: None).initialize("work")
            (self.root / "work" / "data").write_text("partial")
            with self.assertRaises(CompatError):
                self.manager.initialize("work")
        run.assert_not_called()

    def test_cooperating_init_lock(self):
        self.create()
        with self.manager.open_root() as root_fd, self.manager.open_prefix(root_fd, "work") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch("apps.compat.prefixes.os.geteuid", return_value=1000), \
                    patch("apps.compat.prefixes.subprocess.run") as run:
                with self.assertRaises(CompatError):
                    self.manager.initialize("work")
            run.assert_not_called()

    def test_managed_launch_requires_layout_and_excludes_init(self):
        self.create()
        target = self.base / "app.exe"
        target.write_bytes(b"test")
        path = self.root / "work"
        plan = make_plan("wine", str(target), str(path), lookup=lambda _: str(self.binary))
        with patch("apps.compat.prefixes.root_path", return_value=self.root), \
                patch("apps.compat.core.os.geteuid", return_value=1000), \
                patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(CompatError):
                execute(plan)
            run.assert_not_called()
            (path / "drive_c").mkdir()
            (path / "system.reg").write_text("test")
            (path / "user.reg").write_text("test")
            with self.manager.open_root() as root_fd, self.manager.open_prefix(root_fd, "work") as fd:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(CompatError):
                    execute(plan)
                run.assert_not_called()
            run.return_value.returncode = 0
            with patch.dict(os.environ, {"WINEARCH": "win32", "WINESERVER": "/wrong", "WINEDLLOVERRIDES": "custom"}):
                self.assertEqual(execute(plan), 0)
            run.assert_called_once()
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["WINEPREFIX"], str(path))
            self.assertNotIn("WINEARCH", env)
            self.assertNotIn("WINESERVER", env)
            self.assertNotIn("WINEDLLOVERRIDES", env)

    def test_external_prefix_unchanged_and_nested_managed_rejected(self):
        self.create()
        target = self.base / "app.exe"
        target.write_bytes(b"test")
        outside = self.base / "external"
        outside.mkdir(mode=0o700)
        nested = self.root / "work" / "nested"
        nested.mkdir(mode=0o700)
        with patch("apps.compat.prefixes.root_path", return_value=self.root), \
                patch("apps.compat.core.os.geteuid", return_value=1000), \
                patch("apps.compat.core.subprocess.run") as run:
            run.return_value.returncode = 0
            with patch.dict(os.environ, {"WINEDLLOVERRIDES": "custom"}):
                self.assertEqual(execute(make_plan("wine", str(target), str(outside),
                                                  lookup=lambda _: str(self.binary))), 0)
            self.assertEqual(run.call_args.kwargs["env"]["WINEDLLOVERRIDES"], "custom")
            with self.assertRaises(CompatError):
                execute(make_plan("wine", str(target), str(nested), lookup=lambda _: str(self.binary)))
            with self.assertRaises(CompatError):
                execute(make_plan("wine", str(target), str(self.root), lookup=lambda _: str(self.binary)))
            self.assertEqual(run.call_count, 1)

    def test_root_refusal(self):
        with patch("apps.compat.prefixes.os.geteuid", return_value=0):
            with self.assertRaises(CompatError):
                self.manager.create("work")
            with self.assertRaises(CompatError):
                self.manager.initialize("work")
        self.assertFalse(self.root.exists())

    def test_cli_and_exit_code(self):
        output = io.StringIO()
        with patch("apps.compat.__main__.PrefixManager", return_value=self.manager), \
                patch("apps.compat.prefixes.os.geteuid", return_value=1000), \
                patch("apps.compat.prefixes.subprocess.run") as run, contextlib.redirect_stdout(output):
            self.assertEqual(main(["prefix", "create", "work"]), 0)
            self.assertEqual(main(["prefix", "plan-init", "work"]), 0)
            run.assert_not_called()
            run.return_value.returncode = 5
            self.assertEqual(main(["prefix", "init", "work"]), 5)
        self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
