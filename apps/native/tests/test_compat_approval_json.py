# SPDX-License-Identifier: MIT
"""Strict JSON comparison at both native compatibility approval boundaries."""
from functools import partial
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, make_plan
from apps.native import compat_center as center, files_compat as files
from apps.native.files_preview import file_identity


class ApprovalJsonTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("os.geteuid", return_value=1000))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        target = root / "한글 app.jar"
        target.write_bytes(b"fixture")
        engine = root / "java"
        engine.write_bytes(b"fixture")
        engine.chmod(0o700)

        def lookup(name):
            return str(engine) if name == "java" else None

        store = Catalog(root / "catalog", planner=partial(make_plan, lookup=lookup))
        app = center.add_app(store, "Java", "java", str(target), "")
        catalog_plan = center.prepare_app(store, app["id"])
        expected = file_identity(target.lstat())
        file_plan = files.prepare_compat(str(target), expected, "java", lookup=lookup)
        self.routes = (
            (center, "prepare_app", center.catalog_payload(app["id"], catalog_plan),
             partial(center.run_catalog_approved, store=store), catalog_plan),
            (files, "prepare_compat", files.approval_payload(str(target), expected, file_plan),
             partial(files.run_approved, lookup=lookup), file_plan),
        )

    def assert_rejected(self, module, prepare_name, run, raw, *, before_plan=False):
        with (patch.object(module, "execute") as execute,
              patch.object(module, prepare_name, wraps=getattr(module, prepare_name)) as prepare):
            with self.assertRaises(CompatError):
                run(raw)
            execute.assert_not_called()
            if before_plan:
                prepare.assert_not_called()

    def test_duplicate_top_level_and_nested_keys(self):
        for module, prepare_name, payload, run, _ in self.routes:
            top = '{"plan":{},' + payload[1:]
            nested = payload.replace('"engine":"java"', '"engine":"wine","engine":"java"')
            for position, raw in (("top level", top), ("plan", nested)):
                with self.subTest(route=module.__name__, position=position):
                    self.assert_rejected(module, prepare_name, run, raw, before_plan=True)

    def test_identity_numbers_and_booleans_are_distinct(self):
        for module, prepare_name, payload, run, _ in self.routes:
            decoded = json.loads(payload)
            mode = decoded["plan"]["identities"][0][2][4]
            for field, value in (("directory", 0), ("mode", float(mode))):
                request = json.loads(payload)
                identity = request["plan"]["identities"][0]
                if field == "directory":
                    identity[1] = value
                else:
                    identity[2][4] = value
                with self.subTest(route=module.__name__, field=field):
                    self.assert_rejected(module, prepare_name, run, json.dumps(request))

    def test_nonfinite_input_is_rejected_before_replanning(self):
        for module, prepare_name, payload, run, _ in self.routes:
            for number in ("NaN", "Infinity", "-Infinity", "1e999"):
                request = json.loads(payload)
                request["plan"]["identities"][0][2][4] = "NUMBER_PLACEHOLDER"
                raw = json.dumps(request).replace('"NUMBER_PLACEHOLDER"', number)
                with self.subTest(route=module.__name__, number=number):
                    self.assert_rejected(module, prepare_name, run, raw, before_plan=True)

    def test_reformatted_payload_still_launches_the_rebuilt_plan(self):
        for module, _, payload, run, plan in self.routes:
            reordered = dict(reversed(list(json.loads(payload).items())))
            reordered["plan"] = dict(reversed(list(reordered["plan"].items())))
            raw = json.dumps(reordered, ensure_ascii=False, indent=2)
            with self.subTest(route=module.__name__):
                with patch.object(module, "execute", return_value=7) as execute:
                    self.assertEqual(run(raw), 7)
                    execute.assert_called_once_with(plan)


if __name__ == "__main__":
    unittest.main()
