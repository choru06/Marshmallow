#!/usr/bin/env python3
"""One user-initiated KWin request. Prints one JSON object on stdout."""
import hashlib
import json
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


def error(code, message):
    return {"ok": False, "code": code, "message": message}


def parse(args):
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
    # Same-directory replace keeps the previous journal intact on an interrupted write.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                     prefix=".pending-", delete=False) as handle:
        temp_path = Path(handle.name)
        try:
            json.dump(data, handle, allow_nan=False, separators=(",", ":"))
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
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if data.get("owner") != owner:
        data = {"owner": owner, "allowed": [], "active": None}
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
            entry = json.loads(str(payload))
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
    if args[:1] == ["list"]:
        result.setdefault("capability", False)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

