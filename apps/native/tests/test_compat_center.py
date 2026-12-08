# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import make_plan
from apps.compat.experience import History
from apps.native.compat_center import add_app, prepare_app, catalog_payload, run_catalog_approved


class CompatCenterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = self.root / "engine"
        self.engine.write_bytes(b"fixture")
        self.engine.chmod(0o700)
        self.store = Catalog(self.root / "registry",
                             planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(self.engine)))

    def file(self, name):
        path = self.root / name
        path.write_bytes(b"fixture")
        return path

    def test_register_distinct_app_types_without_execution(self):
        with patch("apps.compat.core.subprocess.run") as run:
            java = add_app(self.store, "Java", "java", str(self.file("app.jar")), "")
            android = add_app(self.store, "Android", "android", "com.example.app", "")
            flatpak = add_app(self.store, "Linux", "flatpak", "org.kde.krita", "")
            self.assertEqual(len(self.store.list()["apps"]), 3)
            for row in (java, android, flatpak):
                self.assertEqual(prepare_app(self.store, row["id"]).engine, row["engine"])
            run.assert_not_called()

    def test_reject_install_and_relative_file_registration(self):
        for engine, target in (("apk", str(self.file("app.apk"))),
                               ("java", "relative.jar"), ("auto", str(self.file("app.jar")))):
            with self.subTest(engine=engine), self.assertRaises(ValueError):
                add_app(self.store, "App", engine, target, "")
        self.assertFalse(self.store.root.exists())

    def test_approval_rejects_changed_record_or_binary(self):
        app = add_app(self.store, "App", "java", str(self.file("app.jar")), "")
        plan = prepare_app(self.store, app["id"])
        payload = catalog_payload(app["id"], plan)
        with patch("apps.native.compat_center.execute", return_value=8) as run, patch(
                "apps.compat.experience.os.geteuid", return_value=1000):
            self.assertEqual(run_catalog_approved(payload, self.store), 8)
            self.assertEqual(run.call_args.args[0], plan)
            rows = History(self.store).view(app["id"])["runs"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["returncode"], 8)
            self.assertEqual(rows[0]["verdict"], "untested")
            run.reset_mock()
            self.engine.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                run_catalog_approved(payload, self.store)
            run.assert_not_called()
            self.assertEqual(len(History(self.store).view(app["id"])["runs"]), 1)
            self.store.remove(app["id"])
            self.assertFalse((self.store.root / ".experience" / (app["id"] + ".json")).exists())

    def test_profile_approval_binds_arguments_cwd_and_registry(self):
        target = self.file("app.jar")
        work = self.root / "work"
        work.mkdir()
        profile = {"args": ["--flag", "space value", ""], "cwd": str(work), "venv": None}
        app = add_app(self.store, "App", "java", str(target), "", profile=profile)
        plan = prepare_app(self.store, app["id"])
        payload = catalog_payload(app["id"], plan)
        with patch("apps.native.compat_center.execute", return_value=0) as run, patch(
                "os.geteuid", return_value=1000):
            self.assertEqual(run_catalog_approved(payload, self.store), 0)
            run.assert_called_once_with(plan)
            run.reset_mock()
            for key, value in (("arguments", ["--other"]), ("cwd", str(self.root)), ("python_venv", str(self.root))):
                tampered = json.loads(payload)
                tampered["plan"][key] = value
                with self.assertRaises(ValueError):
                    run_catalog_approved(json.dumps(tampered), self.store)
            changed = dict(profile, args=["new"])
            review = self.store.preview_repair(app["id"], "java", str(target), profile=changed)
            self.store.apply_repair(app["id"], "java", str(target), profile=changed, digest=review["digest"])
            with self.assertRaises(ValueError):
                run_catalog_approved(payload, self.store)
            run.assert_not_called()
            self.assertFalse(History(self.store).view(app["id"])["runs"][0]["current_plan"])

    def test_tampered_argv_and_removed_record_rejected(self):
        target = self.file("app.jar")
        app = add_app(self.store, "App", "java", str(target), "")
        payload = catalog_payload(app["id"], prepare_app(self.store, app["id"]))
        changed = json.loads(payload)
        changed["plan"]["argv"].append("--unexpected")
        with patch("apps.native.compat_center.execute") as run:
            with self.assertRaises(ValueError):
                run_catalog_approved(json.dumps(changed), self.store)
            self.store.remove(app["id"])
            with self.assertRaises(ValueError):
                run_catalog_approved(payload, self.store)
            run.assert_not_called()
        self.assertTrue(target.exists())


if __name__ == "__main__":
    unittest.main()
