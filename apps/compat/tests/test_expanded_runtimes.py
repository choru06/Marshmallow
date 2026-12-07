# SPDX-License-Identifier: MIT
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import core
from apps.compat.__main__ import main
from apps.compat.catalog import Catalog


class ExpandedRuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.binary = self.root / "engine"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.store = Catalog(self.root / "catalog", planner=self.plan)

    def file(self, name, data=b"fixture"):
        path = self.root / name
        path.write_bytes(data)
        return str(path)

    def elf(self, machine=62):
        head = bytearray(64)
        head[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<H", head, 18, machine)
        return self.file("linux binary", head)

    def plan(self, engine, target, prefix=None):
        return core.make_plan(engine, target, prefix, lookup=lambda _: str(self.binary))

    def test_file_adapters_use_literal_absolute_targets(self):
        cases = [
            ("java", "app ; 한글.jar", ("-jar",)),
            ("dotnet", "app.dll", ("exec",)),
            ("mono", "app.exe", ()),
            ("python", "app.py", ()),
            ("node", "app.mjs", ()),
            ("dosbox", "GAME.COM", ()),
        ]
        for engine, name, options in cases:
            with self.subTest(engine=engine):
                target = self.file(name)
                plan = self.plan(engine, target)
                self.assertEqual(plan.argv, (str(self.binary), *options, target))
                self.assertEqual(plan.operation, "launch")
                self.assertEqual(plan.environment, ())
                self.assertTrue(any(path == target and fp is not None
                                    for path, directory, fp in plan.identities if not directory))
                item = self.store.add(engine, engine, target)
                self.assertEqual(self.store.plan(item["id"]).argv, plan.argv)

    def test_java_auto_does_not_change_ambiguous_routes(self):
        self.assertEqual(self.plan("auto", self.file("app.JAR")).engine, "java")
        for name in ("app.dll", "app.py", "app.js", "game.com"):
            with self.subTest(name=name), self.assertRaises(core.CompatError):
                self.plan("auto", self.file(name))
        prefix = self.root / "prefix"
        prefix.mkdir(mode=0o700)
        self.assertEqual(self.plan("auto", self.file("app.exe"), str(prefix)).engine, "wine")

    def test_box64_requires_x86_64_elf_hint(self):
        target = self.elf()
        plan = self.plan("box64", target)
        self.assertEqual(plan.argv, (str(self.binary), target))
        item = self.store.add("Translated Linux app", "box64", target)
        self.assertEqual(self.store.plan(item["id"]).argv, plan.argv)
        for invalid in (self.elf(183), self.file("invalid.elf")):
            with self.assertRaises(core.CompatError):
                self.plan("box64", invalid)

    def test_scummvm_configured_target(self):
        plan = self.plan("scummvm", "monkey-1")
        self.assertEqual(plan.argv, (str(self.binary), "monkey-1"))
        item = self.store.add("Adventure", "scummvm", "monkey-1")
        self.assertEqual(self.store.plan(item["id"]).argv, plan.argv)
        for invalid in ("--help", "../outside", "game;command", "a b"):
            with self.assertRaises(core.CompatError):
                self.plan("scummvm", invalid)

    def test_reject_wrong_suffix_missing_engine_and_prefix(self):
        for engine in ("java", "dotnet", "mono", "python", "node", "dosbox"):
            with self.subTest(engine=engine), self.assertRaises(core.CompatError):
                self.plan(engine, self.file("wrong.txt"))
        with self.assertRaises(core.CompatError):
            self.plan("dosbox", self.file('bad"name.com'))
        with self.assertRaises(core.CompatError):
            core.make_plan("java", self.file("app.jar"), lookup=lambda _: None)
        with self.assertRaises(core.CompatError):
            self.plan("java", self.file("app.jar"), str(self.root))

    def test_mutation_rejected_before_process_start(self):
        target = self.file("app.jar")
        plan = self.plan("java", target)
        item = self.store.add("Java", "java", target)
        Path(target).write_bytes(b"changed")
        with patch("apps.compat.core.os.geteuid", return_value=1000), \
                patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(core.CompatError):
                core.execute(plan)
            run.assert_not_called()
        with self.assertRaises(core.CompatError):
            self.store.plan(item["id"])

    def test_routes_are_read_only_and_show_ambiguous_options(self):
        target = self.file("app.exe")
        with patch("apps.compat.core.subprocess.run") as run:
            result = core.routes(target, lookup=lambda name: str(self.binary) if name == "mono" else None)
        run.assert_not_called()
        self.assertEqual(result["auto_engine"], "wine")
        candidates = {item["engine"]: item for item in result["candidates"]}
        self.assertEqual(set(candidates), {"wine", "mono", "dosbox"})
        self.assertEqual(candidates["wine"]["status"], "command-missing")
        self.assertTrue(candidates["wine"]["requires_prefix"])
        self.assertEqual(candidates["mono"]["status"], "command-found")
        self.assertEqual(result["verification"], "hints-only")
        elf = core.routes(self.elf(), lookup=lambda _: str(self.binary))
        self.assertIsNone(elf["auto_engine"])
        self.assertEqual({x["engine"] for x in elf["candidates"]}, {"box64", "fex", "qemu-x86_64"})
        apk = core.routes(self.file("app.apk"), lookup=lambda _: None)
        self.assertEqual(apk["candidates"][0]["operation"], "install")
        self.assertEqual(core.routes(self.file("file.txt"))["candidates"], [])

    def test_cli_routes_never_executes(self):
        out = io.StringIO()
        with patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(out):
            self.assertEqual(main(["routes", self.file("app.jar")]), 0)
        run.assert_not_called()
        self.assertEqual(json.loads(out.getvalue())["auto_engine"], "java")

    def test_doctor_lists_real_adapters(self):
        with patch("apps.compat.core.subprocess.run") as run:
            info = core.probe(lambda _: str(self.binary))
        run.assert_not_called()
        for engine in ("java", "dotnet", "mono", "python", "node", "dosbox", "scummvm", "box64"):
            self.assertEqual(info["engines"][engine]["status"], "command-found")
        self.assertNotIn("box64", info["future"])


if __name__ == "__main__":
    unittest.main()
