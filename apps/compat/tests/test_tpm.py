# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.tpm import create_state, state_fd, tpm_session, SOCKET_OPTION
from apps.compat.vm import VMRequest, make_vm_plan
from apps.compat.vm_profiles import VMProfiles


class TPMTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "state"
        with patch("apps.compat.tpm.os.geteuid", return_value=1000):
            create_state(str(self.state))
        self.binary = self.root / "binary"
        self.binary.write_bytes(b"fixture")
        self.binary.chmod(0o700)
        self.iso = self.root / "boot.iso"
        self.iso.write_bytes(bytes(4096))
        self.code = self.root / "code.fd"
        self.vars = self.root / "vars.fd"
        self.code.write_bytes(bytes(1966080))
        self.vars.write_bytes(bytes(128 * 1024))
        self.vars.chmod(0o600)

    def request(self):
        return VMRequest("", str(self.iso), 2048, 2, "tcg", False,
                         "uefi", str(self.code), str(self.vars), str(self.state))

    def plan(self, request):
        return make_vm_plan(request, lookup=lambda _: str(self.binary),
                            machine="x86_64", kvm_check=lambda: False)

    def test_state_creation_is_private_and_never_overwrites(self):
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        with patch("apps.compat.tpm.os.geteuid", return_value=1000), self.assertRaises(ValueError):
            create_state(str(self.state))

    def test_no_follow_and_exclusive_lock(self):
        with state_fd(str(self.state), exclusive=True):
            with self.assertRaises(ValueError):
                with state_fd(str(self.state)):
                    pass
        alias = self.root / "alias"
        alias.symlink_to(self.state, target_is_directory=True)
        with self.assertRaises(ValueError):
            with state_fd(str(alias)):
                pass
        (self.state / "tpm2-00.permall").symlink_to(self.iso)
        with self.assertRaises(ValueError):
            with state_fd(str(self.state)):
                pass

    def test_plan_is_read_only_and_uefi_only(self):
        with patch("apps.compat.tpm.subprocess.Popen") as spawn:
            plan = self.plan(self.request())
            self.assertIn(SOCKET_OPTION, plan.argv)
            self.assertIn("tpm-tis,tpmdev=tpm0", plan.argv)
            self.assertEqual(list(self.state.iterdir()), [])
            spawn.assert_not_called()
        with self.assertRaises(ValueError):
            self.plan(replace(self.request(), firmware="bios", firmware_code="", firmware_vars=""))
        with self.assertRaises(ValueError):
            make_vm_plan(self.request(), lookup=lambda name: str(self.binary) if name != "swtpm" else None)

    def test_saved_profile_allows_tpm_writes_but_rejects_state_replacement(self):
        store = VMProfiles(self.root / "profiles", planner=self.plan)
        row = store.add("Guest", self.request())
        original = store.plan(row["id"])
        (self.state / "tpm2-00.permall").write_bytes(b"guest state")
        self.assertNotEqual(original.identities, store.plan(row["id"]).identities)
        old = self.root / "old"
        self.state.rename(old)
        self.state.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            store.plan(row["id"])
        store.remove(row["id"])
        self.assertTrue(old.exists())

    def test_failed_sidecar_does_not_yield_socket(self):
        with state_fd(str(self.state)) as (_, snapshot):
            pass
        with patch("apps.compat.tpm.os.geteuid", return_value=1000), patch(
                "apps.compat.tpm.subprocess.Popen", side_effect=OSError("fixture")):
            with self.assertRaises(ValueError):
                with tpm_session(str(self.binary), str(self.state), snapshot):
                    self.fail("QEMU must not start")


    def test_readiness_failure_reaps_owned_child(self):
        with state_fd(str(self.state)) as (_, snapshot):
            pass
        with patch("apps.compat.tpm.os.geteuid", return_value=1000), patch(
                "apps.compat.tpm.subprocess.Popen") as spawn, patch(
                "apps.compat.tpm.wait_socket", side_effect=ValueError("not ready")), patch(
                "apps.compat.tpm.stop_child") as stop:
            with self.assertRaises(ValueError):
                with tpm_session(str(self.binary), str(self.state), snapshot):
                    self.fail("QEMU must not start")
            stop.assert_called_once_with(spawn.return_value)


if __name__ == "__main__":
    unittest.main()
