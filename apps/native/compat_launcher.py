# SPDX-License-Identifier: MIT
"""Opt-in freedesktop launcher for the compatibility app center."""
import argparse
import os
from pathlib import Path
import sys

from .task_launcher import data_home, manage_entry, safe_path

DESKTOP_ID = "org.marshmallow.compat.desktop"


def desktop_entry(repo, python):
    root, executable = safe_path(repo), safe_path(python)
    return ("[Desktop Entry]\nType=Application\nName=Marshmallow Compatibility Center\n"
            "Name[ko]=마시멜로 앱 센터\nGenericName=Compatibility Apps\n"
            "GenericName[ko]=호환 앱 관리\n"
            "Comment=Manage and explicitly launch registered compatibility apps\n"
            "Comment[ko]=등록된 호환 앱 관리 및 실행 계획 확인\n"
            f"Exec={executable} -E -s -B -m apps.native compat\n"
            f"TryExec={executable}\nPath={root}\n"
            "Icon=applications-system\nTerminal=false\nCategories=System;Utility;\n").encode("utf-8")


def manage_launcher(data, expected, action):
    return manage_entry(data, expected, action, desktop_id=DESKTOP_ID)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "register", "remove"))
    args = parser.parse_args(argv)
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError("관리자가 아닌 데스크톱 사용자로 실행해 주세요.")
        repo = Path(__file__).resolve().parents[2]
        python = Path(sys.executable)
        if args.action == "register" and (not python.is_file() or not os.access(python, os.X_OK)
                                         or not (repo / "apps/native/qml/CompatCenter.qml").is_file()):
            raise ValueError("앱 센터 또는 Python 실행 파일이 없습니다.")
        result = manage_launcher(data_home(), desktop_entry(repo, python), args.action)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print({"registered": "등록됨", "absent": "등록되지 않음",
           "conflict": "다른 등록 또는 사용자 수정 파일: 변경하지 않았습니다."}[result])
    return int(result == "conflict")


if __name__ == "__main__":
    raise SystemExit(main())
