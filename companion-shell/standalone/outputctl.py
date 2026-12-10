#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experimental output scaling/rotation adapters.

Query and preview in existing standalone sessions. Apply only in a generated
managed session with one enabled output; use a bounded confirmation and rollback.
No enable/disable, mode changes, arbitrary compositor commands or config edits.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import stat
import subprocess
import termios
import sys
import time

BACKENDS = ("kwin", "wayfire", "labwc", "hyprland", "niri", "marshmallow")
ROTATIONS = ("normal", "90", "180", "270")
KWIN_ROT = {1:"normal", 2:"90", 4:"180", 8:"270"}
KWIN_ARG = {"normal":"normal","90":"left","180":"inverted","270":"right"}
HYPR_ROT = {i: name for i, name in enumerate(ROTATIONS)}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


def run(args):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", check=True,
                            env={**os.environ, "LC_ALL":"C"}, timeout=5)
    return result.stdout


def valid_scale(scale):
    return type(scale) in (int,float) and 0.5 <= scale <= 4


def row(name, scale, rotation, **extra):
    if not isinstance(name,str) or not NAME.fullmatch(name) or not valid_scale(scale) or rotation not in ROTATIONS:
        raise ValueError("unsupported output name, scale or rotation")
    return {"name":name,"scale":float(scale),"rotation":rotation,**extra}


def observe_output_name(name, seen):
    # Disabled heads still own their names. Validate before filtering the
    # active subset: a duplicated name cannot identify a unique command.
    if not isinstance(name, str) or not name or name in seen:
        raise ValueError("ambiguous output name")
    seen.add(name)


def parse_wlr(text):
    result = []
    names = set()
    current = None
    def field(key, value):
        if key in current:
            raise ValueError("duplicate wlr output field")
        current[key] = value
    def append():
        if current is None:
            return
        if current.get("enabled") is None:
            raise ValueError("missing enabled state")
        if current["enabled"]:
            result.append(row(current["name"], current.get("scale"), current.get("rotation")))
    for line in text.splitlines():
        if line and not line[0].isspace():
            append()
            name = line.split(None, 1)[0]
            observe_output_name(name, names)
            current = {"name": name}
        elif current is not None:
            value = line.strip()
            if value.startswith("Enabled: "):
                enabled = value.removeprefix("Enabled: ")
                if enabled not in ("yes","no"):
                    raise ValueError("invalid output state")
                field("enabled", enabled == "yes")
            elif value.startswith("Scale: "):
                field("scale", float(value.removeprefix("Scale: ")))
            elif value.startswith("Transform: "):
                field("rotation", value.removeprefix("Transform: "))
    append()
    return result


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate output JSON field")
        result[key] = value
    return result


def output_records(backend, data):
    if backend == "kwin" and isinstance(data, dict) and isinstance(data.get("outputs"), list):
        records = data["outputs"]
    elif backend == "niri" and isinstance(data, dict):
        if any(not isinstance(item, dict) or item.get("name") != name
               for name, item in data.items()):
            raise ValueError("ambiguous Niri output identity")
        records = data.values()
    elif backend == "hyprland" and isinstance(data, list):
        records = data
    else:
        raise ValueError("invalid output response shape")
    if not all(isinstance(item, dict) for item in records):
        raise ValueError("invalid output record")
    names, ids = set(), set()
    for item in records:
        observe_output_name(item.get("name"), names)
        if backend == "kwin":
            # kscreen-doctor writes by numeric ID, not connector name.
            # An inactive record can alias the enabled output's selector.
            ident = item.get("id")
            if type(ident) is not int or not 0 <= ident <= 2**31-1 or ident in ids:
                raise ValueError("ambiguous or invalid KWin output ID")
            ids.add(ident)
    return records


def parse_outputs(backend, raw):
    if backend in ("wayfire","labwc","marshmallow"):
        rows = parse_wlr(raw)
    else:
        data = json.loads(raw, object_pairs_hook=unique_fields)
        records = output_records(backend, data)
        rows = []
        if backend == "kwin":
            for item in records:
                connected, enabled = item.get("connected"), item.get("enabled")
                if type(connected) is not bool or (connected and type(enabled) is not bool):
                    raise ValueError("cannot establish KWin output state")
                if not connected or not enabled:
                    continue
                ident = item["id"]
                if type(item["rotation"]) is not int:
                    raise ValueError("invalid KWin rotation")
                rows.append(row(item["name"],item["scale"],KWIN_ROT.get(item["rotation"]),id=ident))
        elif backend == "niri":
            for item in records:
                if item["current_mode"] is None:
                    continue
                if type(item["current_mode"]) is not int or item["current_mode"] < 0:
                    raise ValueError("invalid Niri current mode")
                logical = item["logical"]
                if not isinstance(logical,dict):
                    raise ValueError("missing Niri logical state")
                rotation = {"Normal":"normal","90":"90","180":"180","270":"270"}.get(logical["transform"])
                rows.append(row(item["name"],logical["scale"],rotation))
        elif backend == "hyprland":
            for item in records:
                disabled = item.get("disabled", False)
                if type(disabled) is not bool:
                    raise ValueError("cannot establish Hyprland output state")
                if disabled:
                    continue
                # Never rewrite a mirror or unknown mode. Monitor rules can
                # carry additional properties: only generated profiles may apply.
                if item.get("mirrorOf") not in (None,"","none") or item.get("dpmsStatus") is False:
                    raise ValueError("mirrored or powered-off output unsupported")
                width,height,refresh = item["width"],item["height"],item["refreshRate"]
                x,y = item["x"],item["y"]
                if not all(type(v) is int and abs(v)<=65535 for v in (width,height,x,y)) or min(width,height)<=0 or type(refresh) not in (float,int) or not 0<refresh<1000:
                    raise ValueError("invalid Hyprland mode")
                # Some versions expose transformed dimensions. Resolve the
                # current mode against the compositor's advertised modes.
                matches = []
                for mode in item.get("availableModes",[]):
                    m = re.fullmatch(r"([0-9]+)x([0-9]+)@([0-9]+(?:\.[0-9]+)?)Hz",mode)
                    if m and (int(m[1]),int(m[2])) in ((width,height),(height,width)) and abs(float(m[3])-refresh)<0.03:
                        matches.append(mode.removesuffix("Hz"))
                matches = sorted(set(matches))
                if len(matches)!=1:
                    raise ValueError("cannot uniquely resolve current Hyprland mode")
                if type(item["transform"]) is not int:
                    raise ValueError("invalid Hyprland transform")
                rows.append(row(item["name"],item["scale"],HYPR_ROT.get(item["transform"]),mode=matches[0],position=f"{x}x{y}"))
        else:
            raise ValueError("unsupported backend")
    if len({r["name"] for r in rows}) != len(rows):
        raise ValueError("duplicate output names")
    return rows


def current_outputs(backend):
    command = {"kwin":["kscreen-doctor","-j"],"wayfire":["wlr-randr"],
               "labwc":["wlr-randr"],"niri":["niri","msg","-j","outputs"],
               "hyprland":["hyprctl","-j","monitors"],"marshmallow":["wlr-randr"]}[backend]
    return parse_outputs(backend,run(command))


def plan(backend, state, scale, rotation, hypr_format=""):
    name = state["name"]
    if not NAME.fullmatch(name) or not valid_scale(scale) or rotation not in ROTATIONS:
        raise ValueError("invalid requested settings")
    number = format(scale,".6g")
    if backend == "kwin":
        ident = state["id"]
        if type(ident) is not int or ident < 0:
            raise ValueError("invalid output id")
        return [["kscreen-doctor",f"output.{ident}.scale.{number}",f"output.{ident}.rotation.{KWIN_ARG[rotation]}"]]
    if backend in ("wayfire","labwc","marshmallow"):
        return [["wlr-randr","--output",name,"--scale",number,"--transform",rotation]]
    if backend == "niri":
        return [["niri","msg","output",name,"scale",number],
                ["niri","msg","output",name,"transform",rotation]]
    if backend == "hyprland":
        mode,position = state["mode"],state["position"]
        if not re.fullmatch(r"[0-9]+x[0-9]+@[0-9]+(?:\.[0-9]+)?",mode) or not re.fullmatch(r"-?[0-9]+x-?[0-9]+",position):
            raise ValueError("invalid current mode/position")
        transform=ROTATIONS.index(rotation)
        if hypr_format=="conf":
            return [["hyprctl","keyword","monitor",f"{name},{mode},{position},{number},transform,{transform}"]]
        if hypr_format=="lua":
            # The expression contains only validated name, mode, position
            # and numeric fields. No arbitrary Lua from the caller.
            expr=f'hl.monitor({{ output = "{name}", mode = "{mode}", position = "{position}", scale = {number}, transform = {transform} }})'
            return [["hyprctl","eval",expr]]
        raise ValueError("Hyprland profile format must be lua or conf")
    raise ValueError("unsupported backend")


def apply_commands(commands):
    for command in commands:
        reply = run(command)
        if command[0]=="hyprctl" and reply.strip()!="ok":
            raise ValueError("Hyprland did not acknowledge output configuration")


def single_output(backend,name):
    states=current_outputs(backend)
    if len(states)!=1 or states[0]["name"]!=name:
        raise ValueError("apply requires exactly one active output, with the requested name")
    return states[0]


def check_identity(backend,original,state):
    if state["name"]!=original["name"] or (backend=="kwin" and state["id"]!=original["id"]):
        raise ValueError("output identity changed; manual recovery required")
    if backend=="hyprland" and (state["mode"]!=original["mode"] or state["position"]!=original["position"]):
        raise ValueError("mode/position changed; manual recovery required")


def state_fingerprint(backend, state):
    """Bind a GUI gesture to the exact read-only state it displayed."""
    payload = json.dumps([backend, state], sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def matches_settings(state,scale,rotation):
    return abs(state["scale"]-scale)<0.015 and state["rotation"]==rotation


class OutputConfirmationConflict(ValueError):
    """An observation invalidated an already verified output lease."""


def verify(backend,original,scale,rotation,*,expected=None):
    if expected is not None:
        # Initial application may settle asynchronously; confirmation is
        # different. Never wait for a changed state to match old consent.
        try:
            state=single_output(backend,original["name"])
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
            raise OutputConfirmationConflict("output observation unavailable during confirmation; manual recovery required") from error
        if state!=expected:
            raise OutputConfirmationConflict("output changed during confirmation; manual recovery required")
        return state
    for _ in range(4):
        state=single_output(backend,original["name"])
        check_identity(backend,original,state)
        if matches_settings(state,scale,rotation):
            return state
        time.sleep(.2)
    raise ValueError("output change not confirmed")


def managed_socket():
    # Import only for writes. Existing sessions can use read-only commands.
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from bridge import managed_session_request
    if not managed_session_request("probe"):
        raise ValueError("apply is restricted to a generated managed session")
    return Path(os.environ["MARSHMALLOW_SESSION_CONTROL"])


def open_output_lock(endpoint):
    """Open only an owned, private regular lock file, never a symlink."""
    fd=os.open(endpoint.parent/"output.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,0o600)
    try:
        metadata=os.fstat(fd)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid!=os.getuid() or metadata.st_nlink!=1 or metadata.st_mode&0o077:
            raise ValueError("invalid output lock file")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return os.fdopen(fd,"r+")
    except BaseException:
        os.close(fd)
        raise


class NiriOutputConflict(ValueError):
    """A different or unavailable observation invalidates the write lease."""


def observe_niri(name):
    try:
        return single_output("niri", name)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise NiriOutputConflict("Niri output observation unavailable; manual recovery required") from error


def verify_niri_step(before, field, value):
    """Confirm exactly one field changed, preserving the other observation."""
    for _ in range(4):
        state = observe_niri(before["name"])
        if state == before:
            time.sleep(.2)
            continue
        if state != dict(before, **{field: state[field]}):
            raise NiriOutputConflict("Niri output changed externally during command; manual recovery required")
        if (abs(state[field] - value) < .015 if field == "scale" else state[field] == value):
            return state
        raise NiriOutputConflict("Niri output changed externally during command; manual recovery required")
    raise ValueError("Niri output change not confirmed")


def niri_step_command(before, field, value):
    target = dict(before, **{field: value})
    commands = plan("niri", before, target["scale"], target["rotation"])
    return [commands[0 if field == "scale" else 1]]


def require_niri_state(expected):
    if observe_niri(expected["name"]) != expected:
        raise NiriOutputConflict("Niri output changed before command; manual recovery required")


def transact_niri(original, scale, rotation, confirm):
    # Validate both requested values before the first possible write.
    plan("niri", original, scale, rotation)
    # Niri's scale and transform are separate IPC operations. A successful
    # scale command is not permission to rotate a newly changed output.
    # Track the last verified state and, on an interrupted command, only
    # the exact attempted next state. Never claim an unattempted suffix.
    owned = original
    attempted = None
    wrote = False
    kept = False
    conflicted = False
    desired = {"scale": scale, "rotation": rotation}
    try:
        for field in ("scale", "rotation"):
            if owned[field] == desired[field]:
                continue
            require_niri_state(owned)
            command = niri_step_command(owned, field, desired[field])
            attempted = dict(owned, **{field: desired[field]})
            wrote = True
            apply_commands(command)
            owned = verify_niri_step(owned, field, desired[field])
            attempted = None
        if not wrote:
            require_niri_state(original)
            return True
        if confirm():
            require_niri_state(owned)
            kept = True
            return True
        return False
    except NiriOutputConflict:
        # Do not reacquire an invalidated lease if an external state later
        # returns to a previously observed value.
        conflicted = True
        raise
    finally:
        if wrote and not kept and not conflicted:
            current = observe_niri(original["name"])
            if current != original:
                if current != owned and current != attempted:
                    raise ValueError("Niri output changed externally; automatic rollback skipped; manual recovery required")
                # Restore in reverse order, issuing only changed fields and
                # verifying each intermediate state before touching the next.
                for field in ("rotation", "scale"):
                    if current[field] == original[field]:
                        continue
                    require_niri_state(current)
                    apply_commands(niri_step_command(current, field, original[field]))
                    current = verify_niri_step(current, field, original[field])
                if current != original:
                    raise ValueError("Niri original output state not restored; manual recovery required")


def transact(backend,original,scale,rotation,hypr_format,confirm):
    if backend == "niri":
        return transact_niri(original, scale, rotation, confirm)
    name=original["name"]
    commands=plan(backend,original,scale,rotation,hypr_format)
    restore=plan(backend,original,original["scale"],original["rotation"],hypr_format)
    if scale==original["scale"] and rotation==original["rotation"]:
        verify(backend,original,scale,rotation)
        return True
    if backend in ("wayfire","labwc","marshmallow"):
        run(["wlr-randr","--dryrun",*commands[0][1:]])
        # A dry run is a separate round trip, not a reservation. Refuse a
        # changed topology or setting before claiming any write/rollback.
        if single_output(backend,name)!=original:
            raise ValueError("output changed after dry run; run again with current state")
    changed=False
    applied=None
    try:
        changed=True
        apply_commands(commands)
        applied=verify(backend,original,scale,rotation)
        if confirm():
            # The output may have changed while the confirmation was visible.
            if verify(backend,original,scale,rotation,expected=applied)!=applied:
                raise ValueError("output changed during confirmation")
            changed=False
            return True
        return False
    except OutputConfirmationConflict:
        # An observed retirement must not be reacquired during rollback,
        # even if another actor restores the previously verified values.
        changed=False
        raise
    finally:
        if changed:
            # Do not target a newly attached output or overwrite an observed
            # external change while the confirmation was pending.
            current=single_output(backend,name)
            check_identity(backend,original,current)
            if current!=original:
                if applied is not None:
                    # After verification, only undo the exact observed state.
                    safe=current==applied
                else:
                    # An interrupted single command may have taken effect.
                    safe=matches_settings(current,scale,rotation)
                if not safe:
                    raise ValueError("output changed externally; automatic rollback skipped; manual recovery required")
                apply_commands(restore)
                verify(backend,original,original["scale"],original["rotation"])


def confirmation_clock():
    # The user cannot confirm a screen change while the machine is suspended.
    # Count suspended time without making wall-clock corrections authoritative.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def read_confirmation(fd,timeout=15):
    """A fixed deadline also bounds fragmented input and missing newlines."""
    expires=confirmation_clock()+timeout
    data=bytearray()
    while len(data)<32:
        remaining=expires-confirmation_clock()
        if remaining<=0:
            return False
        # select's relative timeout may stop advancing during suspend. Bound
        # each wait so resume without input also rechecks the boottime deadline.
        if not select.select([fd],[],[],min(remaining,.25))[0]:
            continue
        # Readiness is not proof that we resumed before the deadline.
        if confirmation_clock()>=expires:
            return False
        chunk=os.read(fd,32-len(data))
        if confirmation_clock()>=expires or not chunk:
            return False
        data.extend(chunk)
        if b"\n" in data:
            return bytes(data) in (b"KEEP\n",b"KEEP\r\n")
    return False


def confirm_tty():
    fd=sys.stdin.fileno()
    # Discard pre-existing keystrokes; confirmation must follow the prompt.
    termios.tcflush(fd,termios.TCIFLUSH)
    print("Type KEEP and press Enter within 15 seconds to retain the change.",flush=True)
    return read_confirmation(fd)


def apply_reason(backend, states):
    if len(states) != 1:
        return "활성 화면이 하나일 때만 변경할 수 있습니다."
    if backend == "hyprland" and os.environ.get("MARSHMALLOW_HYPRLAND_FORMAT") not in ("conf", "lua"):
        return "Hyprland 관리 프로필 형식을 확인할 수 없습니다."
    try:
        managed_socket()
    except (OSError, KeyError, ValueError):
        return "Marshmallow 관리 세션에서만 변경할 수 있습니다."
    return ""


def confirm_gui(output, rotation, scale):
    print(json.dumps({"event": "pending", "seconds": 15, "output": output,
                      "transform": rotation, "scale": scale}), flush=True)
    return read_confirmation(sys.stdin.fileno())


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output")
    parser.add_argument("--scale",type=float)
    parser.add_argument("--rotation",choices=ROTATIONS)
    parser.add_argument("--apply",action="store_true",help="apply then require TTY confirmation; default is preview")
    parser.add_argument("--gui-confirm", action="store_true")
    parser.add_argument("--expected-state", help="state fingerprint from --preview (required for GUI apply)")
    parser.add_argument("--preview", action="store_true", help="emit display eligibility for Controls")
    args=parser.parse_args(argv)
    if args.gui_confirm and not args.apply:
        parser.error("--gui-confirm requires --apply")
    if args.gui_confirm and not args.expected_state:
        parser.error("--gui-confirm requires --expected-state from --preview")
    if args.expected_state is not None and (not args.apply or not re.fullmatch(r"[a-f0-9]{64}", args.expected_state)):
        parser.error("--expected-state requires --apply and a valid preview fingerprint")
    try:
        backend=os.environ.get("MARSHMALLOW_COMPOSITOR")
        if os.environ.get("MARSHMALLOW_STANDALONE")!="1" or backend not in BACKENDS or not os.environ.get("WAYLAND_DISPLAY"):
            raise ValueError("run inside a standalone Wayland session")
        states=current_outputs(backend)
        if not args.output:
            if args.apply or args.scale is not None or args.rotation:
                raise ValueError("an output name is required")
            reason = apply_reason(backend, states)
            value = {"backend": backend, "outputs": states, "canApply": not reason, "reason": reason}
            if args.preview and not reason:
                value["expectedState"] = state_fingerprint(backend, states[0])
            print(json.dumps({"ok": True, "value": value} if args.preview else value, ensure_ascii=False))
            return 0
        matches=[s for s in states if s["name"]==args.output]
        if len(matches)!=1 or (args.scale is None and args.rotation is None):
            raise ValueError("select an existing output and scale or rotation")
        original=matches[0]
        scale=original["scale"] if args.scale is None else args.scale
        rotation=original["rotation"] if args.rotation is None else args.rotation
        if args.scale is not None and (not valid_scale(scale) or not 1<=scale<=3):
            raise ValueError("experimental scale range is 1 to 3")
        hypr_format=os.environ.get("MARSHMALLOW_HYPRLAND_FORMAT","")
        if not args.apply:
            reason = apply_reason(backend, states)
            commands = [] if backend == "hyprland" and hypr_format not in ("lua","conf") else plan(backend,original,scale,rotation,hypr_format)
            print(json.dumps({"backend":backend,"original":original,"scale":scale,"rotation":rotation,
                              "commands":commands,"canApply":not reason,"reason":reason},ensure_ascii=False,indent=2))
            return 0
        if not args.gui_confirm and not sys.stdin.isatty():
            raise ValueError("interactive terminal required for safe confirmation")
        endpoint=managed_socket()
        with open_output_lock(endpoint):
            # A competing tool may have changed scale/rotation since preview.
            # Refuse rather than overwrite an unrequested attribute.
            current=single_output(backend,args.output)
            if current!=original or (args.expected_state is not None and
                    args.expected_state != state_fingerprint(backend, current)):
                if args.gui_confirm:
                    print(json.dumps({"event": "stale"}), flush=True)
                raise ValueError("output changed before transaction; run again with current state")
            if managed_socket()!=endpoint:
                raise ValueError("managed session changed before transaction")
            interrupted_once=False
            def interrupted(*_):
                nonlocal interrupted_once
                if not interrupted_once:
                    interrupted_once=True
                    raise KeyboardInterrupt
            previous={sig:signal.signal(sig,interrupted) for sig in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT)}
            try:
                confirm = (lambda: confirm_gui(args.output, rotation, scale)) if args.gui_confirm else confirm_tty
                kept=transact(backend,current,scale,rotation,hypr_format,confirm)
            finally:
                for sig,handler in previous.items():
                    signal.signal(sig,handler)
        if args.gui_confirm:
            print(json.dumps({"event": "kept" if kept else "reverted"}), flush=True)
            return 0
        print("Kept new output configuration." if kept else "Restored previous output configuration.")
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,KeyboardInterrupt) as error:
        print("Output control failed; check the current state and use your recovery TTY if needed: "+str(error),file=sys.stderr)
        return 1


if __name__=="__main__":
    if "--gui-confirm" in sys.argv[1:]:
        # Destroying the QML Process may SIGKILL its immediate child. Keep the
        # transaction alive to observe pipe EOF and finish restoring the output.
        worker = os.fork()
        if worker:
            _, status = os.waitpid(worker, 0)
            sys.exit(os.waitstatus_to_exitcode(status))
        os.setsid()
    sys.exit(main())
