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
        inputs={"kwin":json.dumps(kwin),"niri":json.dumps(niri),"hyprland":json.dumps(hypr),"wayfire":wlr,"labwc":wlr,"marshmallow":wlr}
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
        changed=dict(original,scale=1.5,rotation="90")
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify",return_value=changed) as verify,patch.object(out,"single_output",return_value=changed):
            self.assertFalse(out.transact("kwin",original,1.5,"90","",lambda:False))
            self.assertEqual(apply.call_count,2)
            self.assertEqual(apply.call_args_list[-1].args[0],[["kscreen-doctor","output.1.scale.1","output.1.rotation.normal"]])
            self.assertEqual(verify.call_count,2)
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify",side_effect=[ValueError("not confirmed"),None]),patch.object(out,"single_output",return_value=changed):
            with self.assertRaises(ValueError):
                out.transact("kwin",original,1.5,"90","",lambda:True)
            self.assertEqual(apply.call_count,2)
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify"):
            self.assertTrue(out.transact("kwin",original,1.5,"90","",lambda:True))
            self.assertEqual(apply.call_count,1)

    def test_confirmation_ready_after_deadline_never_reads(self):
        read, write = os.pipe()
        clock = [0.0]
        real_select = out.select.select
        try:
            os.write(write, b"KEEP\n")

            def delayed_select(*args):
                ready = real_select(*args)
                clock[0] = 16.0
                return ready

            with patch.object(out, "confirmation_clock", side_effect=lambda: clock[0]), \
                 patch.object(out.select, "select", side_effect=delayed_select), \
                 patch.object(out.os, "read", wraps=os.read) as receive:
                self.assertFalse(out.read_confirmation(read))
                receive.assert_not_called()
        finally:
            os.close(read)
            os.close(write)

    def test_confirmation_read_completes_at_or_after_deadline(self):
        real_read = os.read
        for finish in (14.999, 15.0, 16.0):
            with self.subTest(finish=finish):
                read, write = os.pipe()
                clock = [0.0]
                try:
                    os.write(write, b"KEEP\n")

                    def delayed_read(*args):
                        data = real_read(*args)
                        clock[0] = finish
                        return data

                    with patch.object(out, "confirmation_clock", side_effect=lambda: clock[0]), \
                         patch.object(out.os, "read", side_effect=delayed_read):
                        self.assertEqual(out.read_confirmation(read), finish < 15.0)
                finally:
                    os.close(read)
                    os.close(write)

    def test_fragmented_confirmation_cannot_extend_deadline(self):
        real_read = os.read
        for finish in (14.999, 15.0):
            with self.subTest(finish=finish):
                read, write = os.pipe()
                clock = [0.0]
                try:
                    os.write(write, b"KEEP\r\n")

                    def fragmented(fd, size):
                        data = real_read(fd, min(size, 2))
                        clock[0] = finish if data.endswith(b"\n") else clock[0] + 4.0
                        return data

                    with patch.object(out, "confirmation_clock", side_effect=lambda: clock[0]), \
                         patch.object(out.os, "read", side_effect=fragmented):
                        self.assertEqual(out.read_confirmation(read), finish < 15.0)
                finally:
                    os.close(read)
                    os.close(write)

    def test_late_gui_confirmation_restores_original_output(self):
        original = out.row("DP-1", 1.0, "normal", id=7)
        changed = dict(original, scale=1.5, rotation="90")
        read, write = os.pipe()
        clock = [0.0]
        real_read = os.read
        os.write(write, b"KEEP\n")
        os.close(write)

        def delayed_read(*args):
            data = real_read(*args)
            clock[0] = 15.0
            return data

        with os.fdopen(read) as source, patch.object(out.sys, "stdin", source), \
             patch.object(out, "confirmation_clock", side_effect=lambda: clock[0]), \
             patch.object(out.os, "read", side_effect=delayed_read), \
             patch.object(out, "apply_commands") as apply, \
             patch.object(out, "verify", side_effect=lambda _, state, scale, rotation: dict(state, scale=scale, rotation=rotation)), \
             patch.object(out, "single_output", return_value=changed), \
             contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertFalse(out.transact("kwin", original, 1.5, "90", "",
                                         lambda: out.confirm_gui("DP-1", "90", 1.5)))
        self.assertEqual(json.loads(stream.getvalue())["seconds"], 15)
        self.assertEqual(apply.call_count, 2)
        self.assertEqual(apply.call_args.args[0], out.plan("kwin", original, 1.0, "normal"))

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
                self.assertEqual(out.main(["--output","DP-1","--rotation","90","--apply","--gui-confirm",
                                           "--expected-state",out.state_fingerprint("kwin", original)]), 0)
                events = [json.loads(line)["event"] for line in stream.getvalue().splitlines()]
                self.assertEqual(events, ["pending", final])
                self.assertEqual(run.call_count, 1 if final == "kept" else 2)
                if final == "reverted":
                    self.assertIn("output.7.rotation.normal", run.call_args.args[0])

    def test_gui_preview_fingerprint_rejects_stale_same_name_before_any_write(self):
        original = out.row("DP-1", 1, "normal", id=7)
        env = {"MARSHMALLOW_STANDALONE":"1", "MARSHMALLOW_COMPOSITOR":"kwin", "WAYLAND_DISPLAY":"test"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True), \
             patch.object(out, "managed_socket", return_value=Path(tmp)/"control"), \
             patch.object(out, "current_outputs", return_value=[original]), contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(out.main(["--preview"]), 0)
            token = json.loads(stream.getvalue())["value"]["expectedState"]
        self.assertEqual(token, out.state_fingerprint("kwin", original))
        for changed in (dict(original, scale=1.25), dict(original, rotation="180"), dict(original, id=8)):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as tmp, \
                 patch.dict(os.environ, env, clear=True), patch.object(out, "managed_socket", return_value=Path(tmp)/"control"), \
                 patch.object(out, "current_outputs", return_value=[changed]), patch.object(out, "apply_commands") as apply, \
                 contextlib.redirect_stdout(io.StringIO()) as stream, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(out.main(["--output","DP-1","--rotation","90","--apply","--gui-confirm","--expected-state",token]), 1)
                self.assertEqual(json.loads(stream.getvalue()), {"event":"stale"})
                apply.assert_not_called()

    def test_gui_cannot_apply_without_valid_preview_fingerprint(self):
        for extra in ([], ["--expected-state","invalid"]):
            with patch.object(out, "current_outputs") as current, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    out.main(["--output","DP-1","--rotation","90","--apply","--gui-confirm",*extra])
                current.assert_not_called()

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
        changed=dict(original,scale=1.5,rotation="90")
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify",side_effect=[changed,ValueError("changed"),None]),patch.object(out,"single_output",return_value=changed):
            with self.assertRaisesRegex(ValueError,"changed"):
                out.transact("kwin",original,1.5,"90","",lambda:True)
            self.assertEqual(apply.call_count,2)
        with patch.object(out,"apply_commands") as apply,patch.object(out,"verify") as verify:
            self.assertTrue(out.transact("kwin",original,1.0,"normal","",lambda:False))
            apply.assert_not_called()
            verify.assert_called_once()

    def test_confirmation_rollback_preserves_external_settings_on_all_backends(self):
        for backend in (name for name in out.BACKENDS if name != "niri"):
            extra = {"id": 1} if backend == "kwin" else (
                {"mode": "1920x1080@60", "position": "0x0"} if backend == "hyprland" else {})
            original = out.row("DP-1",1.0,"normal",**extra)
            changed = dict(original,scale=1.5,rotation="90")
            for external in (dict(changed,scale=2.0), dict(changed,rotation="180"),
                             dict(changed,scale=1.51), dict(changed,rotation="normal")):
                with self.subTest(backend=backend,external=external), \
                     patch.object(out,"single_output",side_effect=(
                         [original,changed,external] if backend in ("wayfire","labwc","marshmallow") else [changed,external])), \
                     patch.object(out,"apply_commands") as apply,patch.object(out,"run"):
                    with self.assertRaisesRegex(ValueError,"automatic rollback skipped"):
                        out.transact(backend,original,1.5,"90","lua",lambda:False)
                    self.assertEqual(apply.call_count,1)

    def test_hyprland_rollback_never_rewrites_changed_mode_or_position(self):
        original=out.row("DP-1",1.0,"normal",mode="1920x1080@60",position="0x0")
        changed=dict(original,scale=1.5,rotation="90")
        for external in (dict(changed,mode="1280x720@60"),dict(changed,position="1920x0")):
            for states in ([changed,external], [external,external]):
                with self.subTest(external=external,states=states), \
                     patch.object(out,"single_output",side_effect=states), \
                     patch.object(out,"apply_commands") as apply:
                    with self.assertRaisesRegex(ValueError,"mode/position changed"):
                        out.transact("hyprland",original,1.5,"90","lua",lambda:False)
                    self.assertEqual(apply.call_count,1)

    def test_original_already_restored_needs_no_write(self):
        original=out.row("DP-1",1.0,"normal",id=1)
        changed=dict(original,scale=1.5,rotation="90")
        with patch.object(out,"single_output",side_effect=[changed,original]), \
             patch.object(out,"apply_commands") as apply:
            self.assertFalse(out.transact("kwin",original,1.5,"90","",lambda:False))
            self.assertEqual(apply.call_count,1)

    def test_niri_partial_write_can_restore_but_unrelated_change_cannot(self):
        original=out.row("DP-1",1.0,"normal")
        for external in (False, True):
            state=dict(original)
            commands=[]
            def apply(batch):
                command=batch[0]
                field={"scale":"scale","transform":"rotation"}[command[-2]]
                value=float(command[-1]) if field=="scale" else command[-1]
                commands.append((field,value))
                if len(commands)==1:
                    state[field]=2.0 if external else value
                    raise ValueError("failed")
                state[field]=value
            with self.subTest(external=external), \
                 patch.object(out,"single_output",side_effect=lambda *_:dict(state)), \
                 patch.object(out,"apply_commands",side_effect=apply), \
                 self.assertRaisesRegex(ValueError,"automatic rollback skipped" if external else "failed"):
                out.transact("niri",original,1.5,"90","",lambda:False)
            self.assertEqual(commands,[("scale",1.5)] if external else [("scale",1.5),("scale",1.0)])
            self.assertEqual(state,dict(original,scale=2.0) if external else original)

    def test_niri_split_transaction_preserves_external_changes_and_skips_noops(self):
        original=out.row("DP-1",1.0,"normal")
        for scenario in ("keep","revert","scale-only","rotate-only","external-between",
                         "external-during-rollback","unattempted-suffix","external-confirmation","external-return"):
            state=dict(original)
            commands=[]
            reads=0
            def observe(*_):
                nonlocal reads
                reads+=1
                if scenario in ("external-between","external-return") and reads==3:
                    state["rotation"]="180"
                    observed=dict(state)
                    if scenario=="external-return":
                        state["rotation"]="normal"
                    return observed
                if scenario=="external-during-rollback" and commands==[("scale",1.5),("rotation","90"),("rotation","normal")] and reads==8:
                    state["scale"]=2.0
                return dict(state)
            def apply(batch):
                self.assertEqual(len(batch),1)
                command=batch[0]
                field={"scale":"scale","transform":"rotation"}[command[-2]]
                value=float(command[-1]) if field=="scale" else command[-1]
                commands.append((field,value))
                state[field]=value
                if scenario=="unattempted-suffix" and len(commands)==1:
                    state["rotation"]="90"
                    raise ValueError("interrupted")
            def confirm():
                if scenario=="external-confirmation":
                    state["scale"]=1.51
                return scenario=="keep"
            scale=1.0 if scenario=="rotate-only" else 1.5
            rotation="normal" if scenario=="scale-only" else "90"
            with self.subTest(scenario=scenario), \
                 patch.object(out,"single_output",side_effect=observe), \
                 patch.object(out,"apply_commands",side_effect=apply):
                if scenario.startswith("external") or scenario=="unattempted-suffix":
                    with self.assertRaisesRegex(ValueError,"changed|rollback"):
                        out.transact("niri",original,scale,rotation,"",confirm)
                else:
                    self.assertEqual(out.transact("niri",original,scale,rotation,"",confirm),scenario=="keep")
            expected={
                "keep":[("scale",1.5),("rotation","90")],
                "revert":[("scale",1.5),("rotation","90"),("rotation","normal"),("scale",1.0)],
                "scale-only":[("scale",1.5),("scale",1.0)],
                "rotate-only":[("rotation","90"),("rotation","normal")],
                "external-between":[("scale",1.5)],
                "external-return":[("scale",1.5)],
                "external-during-rollback":[("scale",1.5),("rotation","90"),("rotation","normal")],
                "unattempted-suffix":[("scale",1.5)],
                "external-confirmation":[("scale",1.5),("rotation","90")],
            }
            self.assertEqual(commands,expected[scenario])
            if scenario in ("revert","scale-only","rotate-only"):
                self.assertEqual(state,original)

    def test_keep_rejects_external_change_even_within_scale_tolerance(self):
        original=out.row("DP-1",1.0,"normal",id=1)
        changed=dict(original,scale=1.5,rotation="90")
        external=dict(changed,scale=1.51)
        with patch.object(out,"single_output",side_effect=[changed,external,external]), \
             patch.object(out,"apply_commands") as apply:
            with self.assertRaisesRegex(ValueError,"automatic rollback skipped"):
                out.transact("kwin",original,1.5,"90","",lambda:True)
            self.assertEqual(apply.call_count,1)

    def test_wlr_dry_run_failure_does_not_apply(self):
        original=out.row("DP-1",1.0,"normal")
        with patch.object(out,"run",side_effect=ValueError("unsupported")) as run,patch.object(out,"apply_commands") as apply:
            with self.assertRaises(ValueError):
                out.transact("labwc",original,2,"90","",lambda:True)
            self.assertEqual(run.call_args.args[0][:2],["wlr-randr","--dryrun"])
            apply.assert_not_called()


    def test_wlr_dry_run_rechecks_observed_state_before_any_write(self):
        original=out.row("DP-1",1.0,"normal")
        cases=([dict(original,scale=1.25)], [dict(original,rotation="180")],
               [], [out.row("DP-2",1.0,"normal")], [original,out.row("DP-2",1.0,"normal")])
        for backend in ("wayfire","labwc","marshmallow"):
            for current in cases:
                with self.subTest(backend=backend,current=current), \
                     patch.object(out,"current_outputs",return_value=current), \
                     patch.object(out,"run") as run, \
                     patch.object(out,"apply_commands") as apply, \
                     patch.object(out,"verify") as verify:
                    confirm=unittest.mock.Mock(return_value=True)
                    with self.assertRaisesRegex(ValueError,"output changed after dry run|exactly one active output"):
                        out.transact(backend,original,1.5,"90","",confirm)
                    run.assert_called_once()
                    apply.assert_not_called()
                    verify.assert_not_called()
                    confirm.assert_not_called()

    def test_wlr_unchanged_after_dry_run_still_applies_and_can_restore(self):
        original=out.row("DP-1",1.0,"normal")
        changed=dict(original,scale=1.5,rotation="90")
        for backend in ("wayfire","labwc","marshmallow"):
            for keep in (True,False):
                states=[original,changed,changed] + ([] if keep else [original])
                with self.subTest(backend=backend,keep=keep), \
                     patch.object(out,"current_outputs",side_effect=[[state] for state in states]), \
                     patch.object(out,"run"),patch.object(out,"apply_commands") as apply:
                    self.assertEqual(out.transact(backend,original,1.5,"90","",lambda:keep),keep)
                    self.assertEqual(apply.call_count,1 if keep else 2)
                    if not keep:
                        self.assertEqual(apply.call_args.args[0],out.plan(backend,original,1.0,"normal"))


if __name__=="__main__":
    unittest.main()
