#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("outputctl",ROOT/"companion-shell/standalone/outputctl.py")
out=importlib.util.module_from_spec(spec)
spec.loader.exec_module(out)


class OutputTests(unittest.TestCase):
    def test_five_backend_parsers_and_command_plans(self):
        kwin={"outputs":[{"name":"eDP-1","id":1,"connected":True,"enabled":True,"rotation":1,"scale":1.25}]}
        niri={"eDP-1":{"name":"eDP-1","current_mode":0,"logical":{"scale":1.25,"transform":"Normal"}}}
        hypr=[{"name":"eDP-1","width":1920,"height":1080,"refreshRate":60.0,"x":0,"y":0,
               "scale":1.25,"transform":0,"availableModes":["1920x1080@60.00Hz"]}]
        wlr='eDP-1 "Panel"\n  Enabled: yes\n  Position: 0,0\n  Transform: normal\n  Scale: 1.250000\n'
        inputs={"kwin":json.dumps(kwin),"niri":json.dumps(niri),"hyprland":json.dumps(hypr),"wayfire":wlr,"labwc":wlr}
        for backend,raw in inputs.items():
            state=out.parse_outputs(backend,raw)[0]
            self.assertEqual(state["scale"],1.25)
            self.assertEqual(state["rotation"],"normal")
            commands=out.plan(backend,state,1.5,"90","lua")
            self.assertEqual(commands[0][0],{"kwin":"kscreen-doctor","niri":"niri","hyprland":"hyprctl"}.get(backend,"wlr-randr"))
        self.assertEqual(out.plan("kwin",out.parse_outputs("kwin",inputs["kwin"])[0],1.5,"90"),[["kscreen-doctor","output.1.scale.1.5","output.1.rotation.left"]])
        self.assertIn("transform,1",out.plan("hyprland",out.parse_outputs("hyprland",inputs["hyprland"])[0],1.5,"90","conf")[0][-1])
        for name in ("--bad","DP-1;exec","DP-1\n"):
            with self.assertRaises(ValueError):
                out.row(name,1.0,"normal")
        for rotation in ("flipped","arbitrary"):
            with self.assertRaises(ValueError):
                out.row("DP-1",1.0,rotation)

    def test_timeout_and_failed_verification_restore_original(self):
        original=out.row("DP-1",1.0,"normal",id=1)
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify") as verify,patch.object(out,"single_output",return_value=original):
            self.assertFalse(out.transact("kwin",original,1.5,"90","",lambda:False))
            self.assertEqual(apply.call_count,2)
            self.assertEqual(apply.call_args_list[-1].args[0],[["kscreen-doctor","output.1.scale.1","output.1.rotation.normal"]])
            self.assertEqual(verify.call_count,2)
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify",side_effect=[ValueError("not confirmed"),None]),patch.object(out,"single_output",return_value=original):
            with self.assertRaises(ValueError):
                out.transact("kwin",original,1.5,"90","",lambda:True)
            self.assertEqual(apply.call_count,2)
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify"):
            self.assertTrue(out.transact("kwin",original,1.5,"90","",lambda:True))
            self.assertEqual(apply.call_count,1)

    def test_confirmation_is_bounded_and_exact(self):
        for payload,expected in ((b"KEEP\n",True),(b"KEEP\r\n",True),(b"KEEP",False),
                                 (b"KEEP\nKEEP\n",False),(b" KEEP\n",False),(b"x"*32,False)):
            read,write=os.pipe()
            try:
                os.write(write,payload)
                self.assertEqual(out.read_confirmation(read,.02),expected)
            finally:
                os.close(read);os.close(write)

    def test_private_lock_rejects_symlink_and_competing_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            endpoint=Path(tmp)/"control"
            lock=endpoint.parent/"output.lock"
            target=endpoint.parent/"outside"
            target.write_text("untouched")
            lock.symlink_to(target)
            with self.assertRaises(OSError):
                out.open_output_lock(endpoint)
            self.assertEqual(target.read_text(),"untouched")
            lock.unlink()
            with out.open_output_lock(endpoint):
                self.assertEqual(lock.stat().st_mode&0o777,0o600)
                with self.assertRaises(OSError):
                    out.open_output_lock(endpoint)
            with out.open_output_lock(endpoint):
                pass

    def test_keep_rechecks_state_and_rejects_replaced_identity(self):
        original=out.row("DP-1",1.0,"normal",id=1)
        replaced=out.row("DP-1",1.5,"90",id=2)
        with patch.object(out,"single_output",return_value=replaced):
            with self.assertRaisesRegex(ValueError,"identity"):
                out.verify("kwin",original,1.5,"90")
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify",side_effect=[None,ValueError("changed"),None]),patch.object(out,"single_output",return_value=original):
            with self.assertRaisesRegex(ValueError,"changed"):
                out.transact("kwin",original,1.5,"90","",lambda:True)
            self.assertEqual(apply.call_count,2)
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify") as verify:
            self.assertTrue(out.transact("kwin",original,1.0,"normal","",lambda:False))
            apply.assert_not_called()
            verify.assert_called_once()

    def test_wlr_dry_run_failure_does_not_apply(self):
        original=out.row("DP-1",1.0,"normal")
        with patch.object(out,"run",side_effect=ValueError("unsupported")) as run,patch.object(out,"apply_commands") as apply:
            with self.assertRaises(ValueError):
                out.transact("labwc",original,2,"90","",lambda:True)
            self.assertEqual(run.call_args.args[0][:2],["wlr-randr","--dryrun"])
            apply.assert_not_called()


if __name__=="__main__":
    unittest.main()
