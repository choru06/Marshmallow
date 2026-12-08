"""List, diagnose and explicitly register native apps in the user's app menu."""
import argparse
import json
import os
from pathlib import Path
import sys

from .app_catalog import APPS, CATALOG
from .app_runtime import require_app_runtime
from .task_launcher import safe_path, data_home, manage_entry, desktop_entry as task_entry
from .photos_launcher import desktop_entry as photo_entry
from .native_package import managed_entry


def desktop_entry(app_id, repo, python):
    app = CATALOG[app_id]
    if app not in APPS:
        raise ValueError('not a desktop application')
    # Preserve existing registered bytes, including Photos MIME behavior.
    if app_id == 'processes':
        return task_entry(repo, python)
    if app_id == 'photos':
        return photo_entry(repo, python)
    root, executable = safe_path(repo), safe_path(python)
    return ('[Desktop Entry]\nType=Application\n'
            f'Name=Marshmallow {app.name}\nName[ko]=마시멜로 {app.ko}\n'
            f'GenericName={app.generic}\nExec={executable} -E -s -B -m apps.native {app.id}\n'
            f'TryExec={executable}\nPath={root}\nIcon={app.icon}\nTerminal=false\n'
            f'Categories={app.categories}\nKeywords={app.keywords}\n').encode('utf-8')


def manage_apps(data, repo, python, app_ids, action):
    """Per-entry atomic publication; conflicts never overwrite user files."""
    results = {}
    for app_id in app_ids:
        app = CATALOG[app_id]
        try:
            if action == 'register' and (not Path(python).is_file()
                    or not os.access(python, os.X_OK)
                    or not (Path(repo) / 'apps/native/qml' / app.qml).is_file()):
                raise ValueError('native app or interpreter missing')
            result = manage_entry(data, desktop_entry(app_id, repo, python), action,
                                  desktop_id=app.desktop_id)
            # The installer owns its separate task-manager entry. Recognize
            # exact bytes from this bundle without ever deleting or rewriting it.
            if (result == 'conflict' and app_id == 'processes'
                    and Path(repo).parent.name == 'marshmallow-standalone'
                    and manage_entry(data, managed_entry(repo), 'status',
                                     desktop_id=app.desktop_id) == 'registered'):
                result = 'managed'
            results[app_id] = result
        except (OSError, ValueError) as error:
            results[app_id] = 'error: ' + str(error)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('list', 'doctor', 'status', 'register', 'remove'))
    parser.add_argument('app', nargs='?', choices=tuple(a.id for a in APPS) + ('all',), default='all')
    parser.add_argument('--run', action='store_true', help='doctor: run isolated offscreen QML checks')
    parser.add_argument('--timeout', type=int, choices=range(1, 61), metavar='1..60', default=None,
                        help='doctor --run: per-app timeout in seconds (default 20)')
    parser.add_argument('--json', action='store_true', help='doctor --run: print machine-readable results')
    args = parser.parse_args(argv)
    if (args.run or args.timeout is not None or args.json) and args.action != 'doctor':
        parser.error('--run, --timeout, --json은 doctor 전용입니다.')
    if (args.timeout is not None or args.json) and not args.run:
        parser.error('--timeout 및 --json은 doctor --run과 함께 사용하세요.')
    ids = [a.id for a in APPS] if args.app == 'all' else [args.app]
    repo = Path(__file__).resolve().parents[2]
    python = Path(sys.executable)
    if args.action == 'list':
        for app_id in ids:
            app = CATALOG[app_id]
            print(f'{app.id:12} 마시멜로 {app.ko}' + (f' · 선택: {app.packages}' if app.optional else ''))
        return 0
    if args.action == 'doctor' and args.run:
        from .diagnostic import check_app, DEFAULT_TIMEOUT
        results = []
        for app_id in ids:
            result = check_app(repo, python, app_id, args.timeout or DEFAULT_TIMEOUT)
            results.append(result)
            if not args.json:
                print(f"{app_id}: {result['status']} ({result['elapsed_ms']}ms)", flush=True)
                if result['status'] != 'ok' and result['output']:
                    print(result['output'].rstrip(), flush=True)
        if args.json:
            print(json.dumps({'format': 'marshmallow-native-diagnostic', 'version': 1,
                              'mode': 'offscreen', 'results': results}, ensure_ascii=False))
        return int(any(row['status'] != 'ok' for row in results))
    if args.action == 'doctor':
        try:
            from PySide6 import QtCore, QtQuick, QtQuickControls2
        except (ImportError, OSError) as error:
            print('기본 Qt 런타임: ' + str(error), file=sys.stderr)
            return 1
        failed = False
        for app_id in ids:
            try:
                require_app_runtime(app_id)
                if not (repo / 'apps/native/qml' / CATALOG[app_id].qml).is_file():
                    raise ValueError('QML 파일 누락')
                print(app_id + ': 준비됨 (실행 검사는 별도)')
            except (ImportError, ValueError) as error:
                failed = True
                print(app_id + ': ' + str(error))
        return int(failed)
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        print('데스크톱 사용자로 실행하세요. root 등록은 지원하지 않습니다.', file=sys.stderr)
        return 1
    results = manage_apps(data_home(), repo, python, ids, args.action)
    for app_id, result in results.items():
        print(app_id + ': ' + {'registered': '등록됨', 'absent': '등록되지 않음',
              'conflict': '사용자 파일 또는 다른 설치: 변경하지 않음',
              'managed': '설치 관리자 형식의 등록: 설치 관리자로 제거하세요.'}.get(result, result))
    accepted = ('registered', 'absent') if args.action == 'remove' else ('registered', 'absent', 'managed')
    return int(any(result not in accepted for result in results.values()))


if __name__ == '__main__':
    sys.exit(main())
