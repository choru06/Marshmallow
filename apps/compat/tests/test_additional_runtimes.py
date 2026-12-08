# SPDX-License-Identifier: MIT
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import core
from apps.compat.catalog import Catalog
from apps.compat.setup import setup_report


class AdditionalRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binary = self.root / "engine"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.catalog = Catalog(self.root / "catalog", planner=self.plan)

    def lookup(self, _):
        return str(self.binary)

    def plan(self, engine, target, prefix=None):
        return core.make_plan(engine, str(target), prefix, lookup=self.lookup)

    def file(self, name, data=b"fixture"):
        path = self.root / name
        path.write_bytes(data)
        return path

    def elf(self, machine, bits, endian, appimage=False):
        header = bytearray(64)
        header[:6] = b"\x7fELF" + bytes((bits, endian))
        struct.pack_into("<H" if endian == 1 else ">H", header, 18, machine)
        if appimage:
            header[8:11] = b"AI\x02"
        return self.file("guest", header)

    def test_file_adapters_catalog_and_routes_without_execution(self):
        cases = (
            ("ruby", "rb", ()), ("perl", "pl", ()), ("lua", "lua", ()),
            ("php", "php", ("-f",)), ("tcl", "tcl", ()), ("r", "r", ()),
            ("ruffle", "swf", ()), ("love", "love", ()),
            ("wasmtime", "wasm", ("run",)),
        )
        with patch("apps.compat.core.subprocess.run") as run:
            for engine, suffix, options in cases:
                with self.subTest(engine=engine):
                    target = self.file("한글 ; file." + suffix.upper())
                    plan = self.plan(engine, target)
                    self.assertEqual(plan.argv, (str(self.binary), *options, str(target)))
                    self.assertEqual(plan.operation, "launch")
                    routes = core.routes(str(target), self.lookup)
                    self.assertIsNone(routes["auto_engine"])
                    self.assertIn(engine, {row["engine"] for row in routes["candidates"]})
                    item = self.catalog.add(engine, engine, str(target))
                    self.assertEqual(self.catalog.plan(item["id"]).argv, plan.argv)
                    with self.assertRaises(core.CompatError):
                        self.plan(engine, self.file("wrong.txt"))
                    with self.assertRaises(core.CompatError):
                        self.plan("auto", target)
            run.assert_not_called()

    def test_cpu_adapters_select_exact_machine_class_and_endian(self):
        cases = (
            ("qemu-ppc", 20, 1, 2), ("qemu-ppc64", 21, 2, 2),
            ("qemu-ppc64le", 21, 2, 1), ("qemu-s390x", 22, 2, 2),
            ("qemu-m68k", 4, 1, 2), ("qemu-sparc64", 43, 2, 2),
            ("qemu-loongarch64", 258, 2, 1),
        )
        for engine, machine, bits, endian in cases:
            with self.subTest(engine=engine):
                target = self.elf(machine, bits, endian)
                plan = self.plan(engine, target)
                self.assertEqual(plan.argv, (str(self.binary), str(target)))
                routes = core.routes(str(target), self.lookup)
                self.assertIsNone(routes["auto_engine"])
                self.assertEqual([row["engine"] for row in routes["candidates"]], [engine])
                item = self.catalog.add(engine, engine, str(target))
                self.assertEqual(self.catalog.plan(item["id"]).argv, plan.argv)
                for bad in ((machine, 3 - bits, endian, False),
                            (machine, bits, 3 - endian, False),
                            (62, bits, endian, False),
                            (machine, bits, endian, True)):
                    with self.assertRaises(core.CompatError):
                        self.plan(engine, self.elf(*bad))

    def test_setup_includes_new_engines_and_missing_commands(self):
        report = setup_report(distro={"id": "unknown"}, machine="x86_64",
                              lookup=lambda _: None, immutable=False)
        rows = {row["engine"]: row for row in report["engines"]}
        for engine in ("ruby", "perl", "lua", "php", "tcl", "r", "ruffle",
                       "love", "wasmtime", "qemu-ppc", "qemu-ppc64",
                       "qemu-ppc64le", "qemu-s390x", "qemu-m68k",
                       "qemu-sparc64", "qemu-loongarch64"):
            self.assertEqual(rows[engine]["status"], "command-missing")
            self.assertTrue(rows[engine]["documentation"].startswith("https://"))
            self.assertEqual(rows[engine]["install_argv"], [])

    def test_changed_target_refused_before_execution(self):
        path = self.file("app.lua")
        plan = self.plan("lua", path)
        path.write_bytes(b"changed fixture")
        with patch("apps.compat.core.os.geteuid", return_value=1000), \
                patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(core.CompatError):
                core.execute(plan)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
