#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import contextlib
import io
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

    def test_gui_event_and_decisions_use_pipes(self):
        for data, kept in ((b"KEEP\n", True), (b"REVERT\n", False), (b"", False)):
            read, write = os.pipe()
            os.write(write, data)
            os.close(write)
            with os.fdopen(read) as source, patch.object(out.sys, "stdin", source), contextlib.redirect_stdout(io.StringIO()) as stream:
                self.assertEqual(out.confirm_gui("DP-1", "90", 1.25), kept)
            self.assertEqual(json.loads(stream.getvalue()), {"event":"pending","output":"DP-1",
                             "transform":"90","scale":1.25,"seconds":15})

    def test_gui_apply_commits_or_restores_before_final_event(self):
        original = out.row("DP-1", 1, "normal", id=7)
        changed = dict(original, rotation="90")
        env = {"MARSHMALLOW_STANDALONE":"1", "MARSHMALLOW_COMPOSITOR":"kwin", "WAYLAND_DISPLAY":"test"}
        for answer, final in ((b"KEEP\n","kept"), (b"REVERT\n","reverted"), (b"","reverted")):
            states = [[original], [original], [changed], [changed]]
            if final == "reverted":
                states.append([original])
            read, write = os.pipe()
            os.write(write, answer)
            os.close(write)
            with tempfile.TemporaryDirectory() as tmp, os.fdopen(read) as stdin, \
                 patch.dict(os.environ, env, clear=True), patch.object(out.sys, "stdin", stdin), \
                 patch.object(out, "managed_socket", return_value=Path(tmp)/"control"), \
                 patch.object(out, "current_outputs", side_effect=states), patch.object(out, "run") as run, \
                 contextlib.redirect_stdout(io.StringIO()) as stream:
                self.assertEqual(out.main(["--output","DP-1","--rotation","90","--apply","--gui-confirm"]), 0)
                events = [json.loads(line)["event"] for line in stream.getvalue().splitlines()]
                self.assertEqual(events, ["pending", final])
                self.assertEqual(run.call_count, 1 if final == "kept" else 2)
                if final == "reverted":
                    self.assertIn("output.7.rotation.normal", run.call_args.args[0])

    def test_preview_requires_single_managed_supported_output(self):
        state = out.row("DP-1", 1, "normal")
        with patch.object(out, "managed_socket", side_effect=ValueError):
            self.assertIn("관리", out.apply_reason("niri", [state]))
        with patch.object(out, "managed_socket"), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(out.apply_reason("niri", [state]), "")
            self.assertIn("하나", out.apply_reason("niri", [state, state]))
            self.assertIn("형식", out.apply_reason("hyprland", [state]))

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
