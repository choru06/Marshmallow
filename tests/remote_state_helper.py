# SPDX-License-Identifier: MIT
"""Local-only stand-in for remote.py in the disposable Quickshell fixture."""
import json
import os
import sys


def main():
    if __file__ != os.environ.get("MM_REMOTE_QS_FIXTURE"):
        return 1
    payload = os.environ.get("MARSHMALLOW_RDP_PAYLOAD")
    if sys.orig_argv[1:] == ["-B", __file__, "probe"] and payload is None:
        print(json.dumps({"ok": True, "value": {"available": True}}))
        return 0
    if sys.orig_argv[1:] != ["-B", __file__, "connect"] or not payload:
        return 1
    try:
        request = json.loads(payload)
    except ValueError:
        return 1
    for index, value in enumerate(('한글 "$HOME"\n값', ""), start=1):
        profile = {"server": f"fixture-{index}.invalid", "fullscreen": False}
        if request == {"profile": profile, "password": value, "savePassword": False}:
            print(json.dumps({"event": "client-running", "server": profile["server"]}))
            if index == 1:
                print(json.dumps({"event": "finished", "ok": False, "message": "local-failure"}))
                return 1
            print(json.dumps({"event": "finished", "ok": True, "message": "local-success"}))
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
