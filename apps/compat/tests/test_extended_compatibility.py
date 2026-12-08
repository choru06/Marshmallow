# SPDX-License-Identifier: MIT
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import core
from apps.compat.catalog import Catalog
from apps.compat.inspect import inspect_file


class ExtendedCompatibilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binary = self.root / "engine"
        self.binary.write_bytes(b"engine")
        self.binary.chmod(0o700)
        self.store = Catalog(self.root / "catalog", planner=self.plan)

    def lookup(self, _):
        return str(self.binary)

    def plan(self, engine, target, prefix=None):
        return core.make_plan(engine, target, prefix, lookup=self.lookup)

    def elf(self, machine, bits, endian=1, appimage=False):
        path = self.root / "guest program"
        head = bytearray(64)
        head[:6] = b"\x7fELF" + bytes((bits, endian))
        struct.pack_into("<H" if endian == 1 else ">H", head, 18, machine)
        if appimage:
            head[8:11] = b"AI\x02"
        path.write_bytes(head)
        return str(path)

    def test_each_qemu_adapter_matches_elf_class_machine_and_byte_order(self):
        for engine, machine, bits in (("qemu-i386", 3, 1), ("qemu-x86_64", 62, 2),
                                      ("qemu-arm", 40, 1), ("qemu-aarch64", 183, 2),
                                      ("qemu-riscv64", 243, 2), ("qemu-riscv32", 243, 1)):
            with self.subTest(engine=engine):
                path = self.elf(machine, bits)
                plan = self.plan(engine, path)
                self.assertEqual(plan.argv, (str(self.binary), path))
                self.assertEqual(plan.operation, "launch")
                item = self.store.add(engine, engine, path)
                self.assertEqual(self.store.plan(item["id"]).argv, plan.argv)
                self.assertIn(engine, {x["engine"] for x in core.routes(path, self.lookup)["candidates"]})
                for wrong_bits, endian, appimage in ((3 - bits, 1, False),
                                                     (bits, 2, False),
                                                     (bits, 1, True)):
                    bad = self.elf(machine, wrong_bits, endian, appimage)
                    with self.assertRaises(core.CompatError):
                        self.plan(engine, bad)

    def test_fex_supports_x86_and_x86_64_only(self):
        for machine, bits in ((3, 1), (62, 2)):
            path = self.elf(machine, bits)
            self.assertEqual(self.plan("fex", path).argv[-1], path)
        with self.assertRaises(core.CompatError):
            self.plan("fex", self.elf(183, 2))
        with self.assertRaises(core.CompatError):
            self.plan("box64", self.elf(62, 1))

    def test_routes_distinguish_riscv_bitness_and_do_not_auto_execute(self):
        path = self.elf(243, 1)
        with patch("apps.compat.core.subprocess.run") as run:
            result = core.routes(path, self.lookup)
        run.assert_not_called()
        self.assertEqual([c["engine"] for c in result["candidates"]], ["qemu-riscv32"])
        self.assertIsNone(result["auto_engine"])
        self.assertEqual(inspect_file(path)["elf_class"], 32)
        self.assertEqual(inspect_file(path)["elf_byte_order"], "little")

    def test_configured_environment_launch_and_catalog_round_trip(self):
        cases = [
            ("bottles", "Creative Bottle/Krita", ("run", "-b", "Creative Bottle", "-p", "Krita")),
            ("bottles-flatpak", "Creative Bottle/Krita", ("run", "--command=bottles-cli", "com.usebottles.bottles", "run", "-b", "Creative Bottle", "-p", "Krita")),
            ("distrobox", "fedora-work/krita", ("enter", "--name", "fedora-work", "--no-tty", "--", "krita")),
        ]
        for engine, target, args in cases:
            with self.subTest(engine=engine):
                plan = self.plan(engine, target)
                self.assertEqual(plan.argv, (str(self.binary), *args))
                item = self.store.add(engine, engine, target)
                self.assertEqual(self.store.plan(item["id"]).argv, plan.argv)
        self.assertEqual(len(self.store.list()["apps"]), 3)

    def test_scoped_target_rejects_options_shell_syntax_and_wrong_arity(self):
        for engine in ("bottles", "bottles-flatpak", "distrobox"):
            for target in ("--root/app", "box/--help", "box/a;command", "box/a/b",
                           "box", "../app", "box/..", "box/", "box/ app", "box/a\n"):
                with self.subTest(engine=engine, target=target), self.assertRaises(core.CompatError):
                    self.plan(engine, target)
        with self.assertRaises(core.CompatError):
            self.plan("distrobox", "box/two words")

    def test_command_discovery_is_not_environment_readiness(self):
        with patch("apps.compat.core.subprocess.run") as run:
            info = core.probe(lambda _: None)
        run.assert_not_called()
        for engine in ("bottles", "bottles-flatpak", "distrobox", "fex", "qemu-riscv64"):
            self.assertEqual(info["engines"][engine]["status"], "command-missing")
        self.assertEqual(info["future"]["qemu"]["adapter"], "not-implemented")

    def test_cpu_plan_rejects_changed_target_before_execution(self):
        path = self.elf(183, 2)
        plan = self.plan("qemu-aarch64", path)
        self.elf(62, 2)
        with open(path, "ab") as stream:
            stream.write(b"\0")
        with patch("apps.compat.core.os.geteuid", return_value=1000), patch("apps.compat.core.subprocess.run") as run:
            with self.assertRaises(core.CompatError):
                core.execute(plan)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
