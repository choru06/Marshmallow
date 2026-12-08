"""List available native apps and manage their user desktop entries."""
import argparse
from importlib import import_module
import os
from pathlib import Path
import sys

from .app_catalog import APPS, CATALOG, available_apps
from .native_package import installed_bundle_guard, managed_entry
from .task_launcher import data_home, desktop_entry as task_entry, desktop_paths, manage_entry


def desktop_entry(app_id, repo, python):
    app = CATALOG[app_id]
    if not app.menu:
        raise ValueError("not a desktop application")
    if app_id == "processes":
        return task_entry(repo, python)
    exec_arg, try_exec, working_dir = desktop_paths(repo, python)
    return ("[Desktop Entry]\nType=Application\n"
            f"Name=Marshmallow {app.name}\nName[ko]=마시멜로 {app.ko}\n"
            f"GenericName={app.generic}\nExec={exec_arg} -E -s -B -m apps.native {app.id}\n"
            f"TryExec={try_exec}\nPath={working_dir}\nIcon={app.icon}\nTerminal=false\n"
            f"Categories={app.categories}\nKeywords={app.keywords}\n").encode("utf-8")


def manage_apps(data, repo, python, app_ids, action):
    """Publish or remove each app independently under the desktop directory lock."""
    results = {}
    for app_id in app_ids:
        app = CATALOG[app_id]
        try:
            if action == "register" and (not app.is_available(repo) or not os.access(python, os.X_OK)
                                         or not Path(python).is_file()):
                raise ValueError("앱 파일 또는 Python 실행 파일이 없습니다.")
            managed = (managed_entry(repo) if app_id == "processes"
                       and Path(repo).parent.name == "marshmallow-standalone" else None)
            results[app_id] = manage_entry(data, desktop_entry(app_id, repo, python), action,
                                           desktop_id=app.desktop_id, managed=managed)
        except (OSError, ValueError) as error:
            results[app_id] = "error: " + str(error)
    return results


def _show_apps(repo, apps, *, doctor):
    failed = False
    if doctor:
        try:
            from PySide6 import QtCore, QtQuick, QtQuickControls2
        except (ImportError, OSError) as error:
            print("기본 Qt 런타임: " + str(error), file=sys.stderr)
            return 1
    for app in apps:
        if not app.is_available(repo):
            print(f"{app.id}: 앱 파일이 없습니다.")
            failed = True
            continue
        if doctor:
            try:
                for module, package in app.optional:
                    import_module(module)
            except (ImportError, OSError) as error:
                print(f"{app.id}: {module} 필요 ({package}): {error}")
                failed = True
            else:
                print(f"{app.id}: QML 파일과 런타임 모듈 확인")
        else:
            packages = " ".join(package for _, package in app.optional)
            suffix = f" · 선택: {packages}" if packages else ""
            print(f"{app.id:12} 마시멜로 {app.ko}{suffix}")
    return int(failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "doctor", "status", "register", "remove"))
    parser.add_argument("app", nargs="?", choices=tuple(app.id for app in APPS) + ("all",), default="all")
    args = parser.parse_args(argv)
    if args.action not in ("list", "doctor") and (os.getuid() == 0 or os.getuid() != os.geteuid()):
        print("관리자가 아닌 데스크톱 사용자로 실행해 주세요.", file=sys.stderr)
        return 1
    repo = Path(__file__).resolve().parents[2]
    try:
        with installed_bundle_guard(repo):
            apps = available_apps(repo, menu=True) if args.app == "all" else (CATALOG[args.app],)
            if args.action in ("list", "doctor"):
                return _show_apps(repo, apps, doctor=args.action == "doctor")
            results = manage_apps(data_home(), repo, Path(sys.executable),
                                  (app.id for app in apps), args.action)
    except (OSError, ValueError) as error:
        print("설치를 확인할 수 없습니다: " + str(error), file=sys.stderr)
        return 1
    labels = {
        "registered": "등록됨",
        "absent": "등록되지 않음",
        "conflict": "사용자 파일 또는 다른 설치의 엔트리를 보존했습니다.",
        "managed": "설치 관리자가 등록했습니다. 제거하려면 설치 관리자를 사용하세요.",
    }
    for app_id, result in results.items():
        print(f"{app_id}: {labels.get(result, result)}")
    accepted = {"registered", "absent"}
    if args.action != "remove":
        accepted.add("managed")
    return int(any(result not in accepted for result in results.values()))


if __name__ == "__main__":
    sys.exit(main())
