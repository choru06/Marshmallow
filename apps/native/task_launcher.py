"""Opt-in user desktop entry for the native task manager; no global installation."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import stat
import sys
import uuid

DESKTOP_ID = 'org.marshmallow.processes.desktop'
SAFE_PATH = re.compile(r'/[A-Za-z0-9_./-]+')


def safe_path(path):
    path = Path(path)
    if not SAFE_PATH.fullmatch(str(path)) or '..' in path.parts:
        raise ValueError('use an absolute ASCII path without spaces or special characters')
    return str(path)


def photos_desktop_entry(repo, python):
    root, executable = safe_path(repo), safe_path(python)
    return ('[Desktop Entry]\nType=Application\nName=Marshmallow Photos\n'
            'Name[ko]=마시멜로 사진\nGenericName=Photo Viewer\n'
            'GenericName[ko]=사진 보기 및 보정\n'
            f'Exec={executable} -E -s -B -m apps.native photos\n'
            f'TryExec={executable}\nPath={root}\n'
            'Icon=image-x-generic\nTerminal=false\nCategories=Graphics;Photography;\n').encode('utf-8')


def desktop_entry(repo, python):
    root, executable = safe_path(repo), safe_path(python)
    return ('[Desktop Entry]\nType=Application\nName=Marshmallow Task Manager\n'
            'Name[ko]=마시멜로 작업 관리자\nGenericName=System Monitor\n'
            'GenericName[ko]=시스템 모니터\nComment=Inspect processes and system resources\n'
            'Comment[ko]=프로세스와 시스템 자원 확인\n'
            f'Exec={executable} -E -s -B -m apps.native processes\n'
            f'TryExec={executable}\nPath={root}\n'
            'Icon=utilities-system-monitor\nTerminal=false\nCategories=System;Monitor;\n'
            'Keywords=CPU;RAM;GPU;Process;Task Manager;\nKeywords[ko]=CPU;RAM;GPU;프로세스;작업 관리자;성능;\n').encode('utf-8')


def data_home(env=os.environ, home=None):
    value = Path(env.get('XDG_DATA_HOME', ''))
    return value if value.is_absolute() else (home or Path.home()) / '.local/share'


def _signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _inspect(directory, expected, desktop_id=DESKTOP_ID):
    try:
        info = os.stat(desktop_id, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return 'absent', None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size != len(expected):
        return 'conflict', None
    fd = os.open(DESKTOP_ID, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                 dir_fd=directory)
    with os.fdopen(fd, 'rb') as stream:
        current = os.fstat(stream.fileno())
        if _signature(info) != _signature(current) or stream.read(len(expected)+1) != expected:
            return 'conflict', None
        if _signature(current) != _signature(os.fstat(stream.fileno())):
            return 'conflict', None
    return 'registered', _signature(current)


def manage_entry(data, expected, action, desktop_id=DESKTOP_ID):
    if desktop_id not in (DESKTOP_ID, 'org.marshmallow.photos.desktop'):
        raise ValueError('invalid desktop entry')
    if action not in ('status', 'register', 'remove'):
        raise ValueError('invalid action')
    folder = Path(data) / 'applications'
    if action == 'register':
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return 'absent'
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise PermissionError('applications directory is not exclusively user-writable')
        fcntl.flock(directory, fcntl.LOCK_EX)
        state, signature = _inspect(directory, expected, desktop_id)
        if action == 'register' and state == 'absent':
            temporary = '.mallow-task-' + uuid.uuid4().hex
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=directory)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(expected)
                    stream.flush()
                    os.fchmod(stream.fileno(), 0o644)
                    os.fsync(stream.fileno())
                try:
                    os.link(temporary, desktop_id, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
                except FileExistsError:
                    return _inspect(directory, expected, desktop_id)[0]
                os.fsync(directory)
                return 'registered'
            finally:
                os.unlink(temporary, dir_fd=directory)
        if action == 'remove' and state == 'registered':
            if _signature(os.stat(desktop_id, dir_fd=directory, follow_symlinks=False)) != signature:
                return 'conflict'
            os.unlink(desktop_id, dir_fd=directory)
            os.fsync(directory)
            return 'absent'
        return state
    finally:
        os.close(directory)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status', 'register', 'remove'))
    parser.add_argument('--app', choices=('processes', 'photos'), default='processes')
    args = parser.parse_args(argv)
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError('run as the desktop user, not root')
        repo = Path(__file__).resolve().parents[2]
        python = Path(sys.executable)
        qml = 'Photos.qml' if args.app == 'photos' else 'Processes.qml'
        if args.action == 'register' and (not python.is_file() or not os.access(python, os.X_OK)
                                           or not (repo/'apps/native/qml'/qml).is_file()):
            raise ValueError('native app or interpreter missing')
        if args.app == 'photos':
            result = manage_entry(data_home(), photos_desktop_entry(repo, python), args.action,
                                  'org.marshmallow.photos.desktop')
        else:
            result = manage_entry(data_home(), desktop_entry(repo, python), args.action)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print({'registered':'등록됨', 'absent':'등록되지 않음',
           'conflict':'다른 등록 또는 사용자 수정 파일: 변경하지 않았습니다.'}[result])
    return int(result == 'conflict')


if __name__ == '__main__':
    sys.exit(main())
