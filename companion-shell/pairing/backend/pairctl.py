#!/usr/bin/env python3
"""One user-initiated KWin request. Prints one JSON object on stdout."""
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time


SERVICE = "org.marshmallow.WindowPairing"
OBJECT = "/org/marshmallow/WindowPairing"
INTERFACE = SERVICE + ".Request1"
SCRIPT_NAME = "org.marshmallow.windowpair.oneshot"
SCRIPT_PATH = Path(__file__).resolve().with_name("windowpair.js")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
RATIOS = ("1:1", "2:1", "1:2")
STATE_LIMIT = 1024 * 1024
STATE_FORMAT = 1
# KWin output names: "eDP-1", "DP-2", "HDMI-A-1", "Virtual-1", ...
OUTPUT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")


def valid_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def valid_rect(value):
    return (isinstance(value, dict)
            and all(valid_number(value.get(key)) for key in ("x", "y", "width", "height"))
            and value["width"] > 0 and value["height"] > 0)


def valid_scope(value):
    return (isinstance(value, dict)
            and all(isinstance(value.get(key), str) and value[key] for key in ("output", "desktop"))
            and isinstance(value.get("activity"), str)
            and valid_rect(value.get("screen")) and valid_rect(value.get("area")))


def valid_ids(value):
    return (isinstance(value, list) and all(isinstance(item, str) and UUID.fullmatch(item) for item in value)
            and len(set(value)) == len(value))


def validate_active(entry):
    if not (isinstance(entry, dict) and valid_ids(entry.get("ids")) and len(entry["ids"]) == 2
            and valid_scope(entry.get("scope"))
            and isinstance(entry.get("before"), list) and len(entry["before"]) == 2
            and all(valid_rect(frame) for frame in entry["before"])
            and isinstance(entry.get("hints"), list) and len(entry["hints"]) == 2
            and all(isinstance(hints, list) and len(hints) == 6 and all(valid_number(n) for n in hints)
                    for hints in entry["hints"])
            and entry.get("ratio") in RATIOS and type(entry.get("swapped")) is bool):
        raise ValueError("Invalid window-pair recovery record")
    return entry


def validate_state(data):
    # Journals written before the format field existed are format 1.
    if not (isinstance(data, dict) and data.get("format", STATE_FORMAT) == STATE_FORMAT
            and isinstance(data.get("owner"), str)
            and valid_ids(data.get("allowed")) and "active" in data):
        raise ValueError("Invalid window-pair journal")
    if data["active"] is not None:
        validate_active(data["active"])
    if "scope" in data or data["allowed"]:
        if not valid_scope(data.get("scope")):
            raise ValueError("Invalid window-list scope")
    disabled = data.get("disabled", {})
    if not isinstance(disabled, dict) or not all(
            isinstance(key, str) and UUID.fullmatch(key) and isinstance(value, dict)
            and isinstance(value.get("code"), str) and isinstance(value.get("reason"), str)
            for key, value in disabled.items()):
        raise ValueError("Invalid disabled-window record")
    return data


def read_state(path, owner):
    empty = {"owner": owner, "allowed": [], "active": None}
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return empty
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > STATE_LIMIT):
            raise ValueError("Window-pair journal must be a bounded private regular file")
        content = handle.read(STATE_LIMIT + 1)
    if len(content) > STATE_LIMIT:
        raise ValueError("Window-pair journal is too large")
    try:
        data = json.loads(content)
    except RecursionError as exc:
        raise ValueError("Window-pair journal is nested too deeply") from exc
    if not isinstance(data, dict) or not isinstance(data.get("owner"), str):
        raise ValueError("Invalid window-pair journal owner")
    # A previous KWin owner cannot own any of the current windows.
    return validate_state(data) if data["owner"] == owner else empty


def open_state(path, owner):
    """Read the journal, or set an unusable one aside: one bad file must not lock every action.

    Returns (state, path the unusable journal was moved to or None). The old file is kept."""
    try:
        return read_state(path, owner), None
    except (ValueError, OSError) as exc:
        if isinstance(exc, OSError) and exc.errno != errno.ELOOP:
            raise
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for attempt in range(100):
        aside = path.with_name(f"{path.name}.bad-{stamp}" + (f"-{attempt}" if attempt else ""))
        try:
            # A hard link never replaces an existing file; then drop the old name.
            os.link(path, aside, follow_symlinks=False)
        except FileExistsError:
            continue
        path.unlink()
        return {"owner": owner, "allowed": [], "active": None}, aside
    raise ValueError("Cannot set the window-pair journal aside")


def error(code, message):
    return {"ok": False, "code": code, "message": message}


def parse(args):
    if args[:1] == ["--output"]:
        # The panel's own output. Touch input does not move KWin's active (pointer) screen.
        if len(args) < 3 or args[2] != "list" or not OUTPUT.fullmatch(args[1]):
            return error("arguments", "--output 화면이름 list [비율] 형식으로 사용하세요.")
        request = parse(args[2:])
        if "ok" not in request:
            request["output"] = args[1]
        return request
    if args in (["list"], ["restore"], ["swap"]):
        return {"action": args[0]}
    if (len(args) == 2 and args[0] in ("list", "ratio")) or (len(args) == 4 and args[0] == "pair"):
        if args[-1] not in RATIOS:
            return error("invalid-ratio", "배치 비율은 1:1, 2:1, 1:2 중에서 선택하세요.")
        if args[0] in ("list", "ratio"):
            return {"action": args[0], "ratio": args[1]}
    if len(args) in (3, 4) and args[0] == "pair":
        ids = args[1:3]
        if not all(UUID.fullmatch(value) for value in ids):
            return error("invalid-id", "목록에 표시된 창의 UUID를 선택하세요.")
        if ids[0] == ids[1]:
            return error("duplicate", "서로 다른 창 두 개를 선택하세요.")
        return {"action": "pair", "ids": ids, "ratio": args[3] if len(args) == 4 else "1:1"}
    return error("arguments", "list [비율], pair UUID1 UUID2 [비율], swap, ratio 비율, restore 중 하나를 사용하세요.")


def write_state(path, data):
    data["format"] = STATE_FORMAT
    validate_state(data)
    content = json.dumps(data, allow_nan=False, separators=(",", ":"))
    if len(content.encode("utf-8")) > STATE_LIMIT:
        raise ValueError("Window-pair journal is too large")
    # Same-directory replace keeps the previous journal intact on an interrupted write.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                     prefix=".pending-", delete=False) as handle:
        temp_path = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


def run(request):
    try:
        import dbus
        import dbus.service
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib
    except ImportError:
        return error("dependencies", "Python의 dbus-python과 PyGObject(GLib)가 필요합니다.")
    notices = []
    try:
        reply = session(request, dbus, DBusGMainLoop, GLib, notices)
    except dbus.DBusException:
        # A hardened bus policy (AccessDenied) or a dropped connection, anywhere in the exchange.
        reply = error("kwin", "현재 세션에서 KWin에 연결할 수 없습니다.")
    if notices:
        reply["message"] = " ".join(filter(None, [*notices, reply.get("message", "")]))
    return reply


def session(request, dbus, DBusGMainLoop, GLib, notices):
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if not runtime or not address or not Path(runtime).is_absolute():
        return error("session", "현재 KDE 세션의 D-Bus와 런타임 폴더가 필요합니다.")
    base = Path(runtime)
    info = base.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return error("runtime", "이 사용자만 접근할 수 있는 세션 런타임 폴더가 필요합니다.")

    DBusGMainLoop(set_as_default=True)
    try:
        bus = dbus.bus.BusConnection(address)
        owner = str(bus.get_name_owner("org.kde.KWin"))
        daemon = dbus.Interface(bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                               introspect=False), "org.freedesktop.DBus")
        session_id = str(daemon.GetId(timeout=2))
    except dbus.DBusException:
        return error("kwin", "현재 세션에서 KWin에 연결할 수 없습니다.")

    # A D-Bus name serializes both the private journal and the one-shot script per session.
    try:
        name = dbus.service.BusName(SERVICE, bus=bus, do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        return error("busy", "앞선 창 배치 작업이 끝난 후 다시 누르세요.")

    directory = base / "marshmallow-window-pairing"
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return error("runtime", "창 배치 정보를 저장할 전용 폴더를 열 수 없습니다.")
    key = hashlib.sha256(session_id.encode()).hexdigest()[:32]
    path = directory / (key + ".json")
    data, set_aside = open_state(path, owner)
    if set_aside is not None:
        notices.append(f"읽을 수 없는 이전 창 배치 기록을 따로 보관했습니다: {set_aside.name}")
    active = data.get("active")
    action = request["action"]
    if action == "pair":
        if active:
            return dict(error("active-pair", "먼저 기존 두 창을 원래 배치로 복원하세요."), canRestore=True)
        for value in request["ids"]:
            if value not in data.get("allowed", []):
                previous = data.get("disabled", {}).get(value)
                if previous:
                    return error(previous["code"], previous["reason"])
                return error("not-listed", "창 목록을 새로 열고 선택 가능한 두 창을 고르세요.")
        request["scope"] = data["scope"]
    elif action in ("restore", "ratio", "swap") and not active:
        return dict(error("no-pair", "먼저 두 창을 나란히 배치하세요."), canRestore=False, ratio="1:1")
    request["active"] = active
    request["receiver"] = str(bus.get_unique_name())
    loop = GLib.MainLoop()
    result = None
    claimed = False

    class Exchange(dbus.service.Object):
        def check_sender(self, sender):
            if sender != owner:
                raise dbus.exceptions.DBusException(name="org.freedesktop.DBus.Error.AccessDenied")

        @dbus.service.method(INTERFACE, in_signature="", out_signature="s", sender_keyword="sender")
        def Take(self, sender=None):
            nonlocal claimed
            self.check_sender(sender)
            if claimed:
                return "{}"
            claimed = True
            return json.dumps(request, allow_nan=False)

        @dbus.service.method(INTERFACE, in_signature="s", out_signature="b", sender_keyword="sender")
        def Save(self, payload, sender=None):
            self.check_sender(sender)
            try:
                entry = validate_active(json.loads(str(payload)))
            except (ValueError, TypeError):
                return False
            if not claimed or action != "pair" or data.get("active") or entry["ids"] != request["ids"]:
                return False
            data["active"] = entry
            try:
                write_state(path, data)
            except (OSError, ValueError):
                data["active"] = None
                return False
            return True

        @dbus.service.method(INTERFACE, in_signature="s", out_signature="", sender_keyword="sender")
        def Finish(self, payload, sender=None):
            nonlocal result
            self.check_sender(sender)
            if not claimed or result is not None:
                return
            reply = json.loads(str(payload))
            updated = data.copy()
            clear = reply.pop("expired", False)
            layout = reply.pop("observedLayout", None)
            if layout and updated.get("active") and layout["ratio"] in RATIOS:
                updated["active"] = dict(updated["active"], ratio=layout["ratio"], swapped=layout["swapped"])
            if action == "list" and reply.get("ok"):
                updated["allowed"] = [row["id"] for row in reply["windows"] if row["eligible"]]
                updated["disabled"] = {
                    row["id"]: {"code": row["code"], "reason": row["reason"]}
                    for row in reply["windows"] if not row["eligible"]
                }
                updated["scope"] = reply.pop("scope")
            if action == "restore" and reply.get("ok"):
                clear = True
            if action == "pair" and reply.pop("resetPair", False):
                clear = True
            if clear:
                updated["active"] = None
            if updated != data:
                try:
                    write_state(path, updated)
                    data.update(updated)
                except (OSError, ValueError):
                    reply = error("storage", "배치 기록을 갱신할 수 없습니다. 창과 세션의 저장 공간을 확인하세요.")
            reply["canRestore"] = bool(data["active"])
            active_pair = data["active"] or {}
            reply["ratio"] = active_pair.get("ratio", reply.get("selectionRatio", "1:1"))
            reply["swapped"] = active_pair.get("swapped", False)
            ids = active_pair.get("ids", [])
            reply["activeIds"] = ids[::-1] if reply["swapped"] else ids
            result = reply
            loop.quit()

    exchange = Exchange(name, OBJECT)
    scripting = dbus.Interface(bus.get_object(owner, "/Scripting", introspect=False),
                               "org.kde.kwin.Scripting")

    def unload():
        scripting.unloadScript(SCRIPT_NAME, signature="s", timeout=2)
        # KWin uses deleteLater(). Release the helper only after the next request can load.
        deadline = time.monotonic() + 0.6
        while scripting.isScriptLoaded(SCRIPT_NAME, signature="s", timeout=2):
            if time.monotonic() >= deadline:
                return
            time.sleep(0.01)

    script_id = -1
    try:
        # Reap an inert script left by an interrupted invocation of this helper.
        if scripting.isScriptLoaded(SCRIPT_NAME, signature="s", timeout=2):
            unload()
        script_id = int(scripting.loadScript(str(SCRIPT_PATH), SCRIPT_NAME, signature="ss", timeout=3))
        if script_id < 0:
            return error("load", "KWin이 창 배치 스크립트를 불러오지 못했습니다.")
        script = dbus.Interface(bus.get_object(owner, f"/Scripting/Script{script_id}", introspect=False),
                                "org.kde.kwin.Script")
        script.run(timeout=3)

        def nudge():
            # KWin numbers scripts by how many are loaded, so after another script was
            # unloaded this number can name an older one. start() runs every idle script.
            if not claimed:
                try:
                    scripting.start(timeout=3)
                except dbus.DBusException:
                    pass
            return False

        GLib.timeout_add(1000, nudge)

        def timeout():
            loop.quit()
            return False

        GLib.timeout_add(6500, timeout)
        loop.run()
        if result is None:
            return dict(error("timeout", "두 창의 응답을 확인하지 못했습니다. 창 목록을 다시 열어 주세요."),
                        canRestore=bool(data.get("active")))
        return result
    except dbus.DBusException:
        return dict(error("scripting", "이 KWin 세션에서 창 배치 스크립트를 실행할 수 없습니다."),
                    canRestore=bool(data.get("active")))
    finally:
        if script_id >= 0:
            try:
                unload()
            except dbus.DBusException:
                pass
        exchange.remove_from_connection()


def main(args):
    request = parse(args)
    try:
        result = request if "ok" in request else run(request)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        result = error("storage", "이 세션에서 창의 배치 기록을 열거나 저장할 수 없습니다.")
    if request.get("action") == "list" or "list" in args[:3]:
        result.setdefault("capability", False)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

