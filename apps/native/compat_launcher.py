# SPDX-License-Identifier: MIT
"""Opt-in freedesktop launcher for the compatibility app center."""
import argparse
import os
from pathlib import Path
import sys
import unicodedata

from apps.compat.catalog import Catalog, ID, name_value

from .task_launcher import data_home, desktop_paths, manage_entry

DESKTOP_ID = "org.marshmallow.compat.desktop"


def desktop_entry(repo, python):
    exec_arg, try_exec, working_dir = desktop_paths(repo, python)
    return ("[Desktop Entry]\nType=Application\nName=Marshmallow Compatibility Center\n"
            "Name[ko]=마시멜로 앱 센터\nGenericName=Compatibility Apps\n"
            "GenericName[ko]=호환 앱 관리\n"
            "Comment=Manage and explicitly launch registered compatibility apps\n"
            "Comment[ko]=등록된 호환 앱 관리 및 실행 계획 확인\n"
            f"Exec={exec_arg} -E -s -B -m apps.native compat\n"
            f"TryExec={try_exec}\nPath={working_dir}\n"
            "Icon=applications-system\nTerminal=false\nCategories=System;Utility;\n").encode("utf-8")


def manage_launcher(data, expected, action):
    return manage_entry(data, expected, action, desktop_id=DESKTOP_ID)


def app_desktop_id(app_id):
    if not isinstance(app_id, str) or not ID.fullmatch(app_id):
        raise ValueError("앱 등록 ID를 확인해 주세요.")
    return f"org.marshmallow.compat.{app_id}.desktop"


def app_desktop_entry(repo, python, app_id, name):
    app_desktop_id(app_id)
    name = name_value(name)
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs") for ch in name):
        raise ValueError("앱 이름에 제어 문자를 사용할 수 없습니다.")
    exec_arg, try_exec, working_dir = desktop_paths(repo, python)
    escaped_name = name.replace("\\", "\\\\")
    return ("[Desktop Entry]\nType=Application\n"
            f"Name={escaped_name}\n"
            "Comment=Review the compatibility launch plan\n"
            "Comment[ko]=호환 실행 계획 확인\n"
            f"Exec={exec_arg} -E -s -B -m apps.native compat --app-id {app_id}\n"
            f"TryExec={try_exec}\nPath={working_dir}\n"
            "Icon=application-x-executable\nTerminal=false\nCategories=Utility;\n").encode("utf-8")


def manage_app_launcher(data, expected, app_id, action):
    return manage_entry(data, expected, action, desktop_id=app_desktop_id(app_id))


def catalog_launcher(store, app_id, action):
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise ValueError("관리자가 아닌 데스크톱 사용자로 실행해 주세요.")
    row = next((x for x in store.list()["apps"] if x["id"] == app_id), None)
    if row is None:
        raise ValueError("등록된 앱을 찾을 수 없습니다.")
    root = Path(__file__).resolve().parents[2]
    return manage_app_launcher(data_home(), app_desktop_entry(root, Path(sys.executable), app_id, row["name"]),
                               app_id, action)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "register", "remove"))
    parser.add_argument("--app-id", help="registered catalog ID; omit for the app center")
    args = parser.parse_args(argv)
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError("관리자가 아닌 데스크톱 사용자로 실행해 주세요.")
        repo = Path(__file__).resolve().parents[2]
        python = Path(sys.executable)
        if args.action == "register" and (not python.is_file() or not os.access(python, os.X_OK)
                                         or not (repo / "apps/native/qml/CompatCenter.qml").is_file()):
            raise ValueError("앱 센터 또는 Python 실행 파일이 없습니다.")
        result = (catalog_launcher(Catalog(), args.app_id, args.action) if args.app_id is not None
                  else manage_launcher(data_home(), desktop_entry(repo, python), args.action))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print({"registered": "등록됨", "absent": "등록되지 않음",
           "conflict": "다른 등록 또는 사용자 수정 파일: 변경하지 않았습니다."}[result])
    return int(result == "conflict")


if __name__ == "__main__":
    raise SystemExit(main())
