"""Opt-in user desktop entry for the native task manager; no global installation."""
import argparse
from contextlib import contextmanager
import ctypes
import errno
import fcntl
import os
from pathlib import Path
import re
import stat
import sys
import uuid

from .app_catalog import DESKTOP_IDS

DESKTOP_ID = 'org.marshmallow.processes.desktop'
SAFE_PATH = re.compile(r'/[A-Za-z0-9_./-]+')
ENTRY_PATH = re.compile(r'/[A-Za-z0-9_./ -]+')


def safe_path(path):
    path = Path(path)
    if not SAFE_PATH.fullmatch(str(path)) or '..' in path.parts:
        raise ValueError('use an absolute ASCII path without spaces or special characters')
    return str(path)


def _entry_path(path):
    path = Path(path)
    if not ENTRY_PATH.fullmatch(str(path)) or '..' in path.parts:
        raise ValueError('use an absolute ASCII path with only letters, digits, spaces, /, ., _ and -')
    return str(path)


def desktop_paths(repo, python):
    # Do not relax safe_path: other callers may interpolate its raw result
    # into Exec. Only this key-aware serializer permits spaces.
    root, executable = _entry_path(repo), _entry_path(python)
    exec_arg = f'"{executable}"' if ' ' in executable else executable
    # Path/TryExec are plain Desktop Entry strings, not command arguments.
    # Escape spaces to preserve even trailing whitespace in a filename.
    try_exec = executable.replace(' ', r'\s')
    working_dir = root.replace(' ', r'\s')
    return exec_arg, try_exec, working_dir


def desktop_entry(repo, python):
    exec_arg, try_exec, working_dir = desktop_paths(repo, python)
    return ('[Desktop Entry]\nType=Application\nName=Marshmallow Task Manager\n'
            'Name[ko]=마시멜로 작업 관리자\nGenericName=System Monitor\n'
            'GenericName[ko]=시스템 모니터\nComment=Inspect processes and system resources\n'
            'Comment[ko]=프로세스와 시스템 자원 확인\n'
            f'Exec={exec_arg} -E -s -B -m apps.native processes\n'
            f'TryExec={try_exec}\nPath={working_dir}\n'
            'Icon=utilities-system-monitor\nTerminal=false\nCategories=System;Monitor;\n'
            'Keywords=CPU;RAM;GPU;Process;Task Manager;\nKeywords[ko]=CPU;RAM;GPU;프로세스;작업 관리자;성능;\n').encode('utf-8')


def data_home(env=os.environ, home=None):
    value = Path(env.get('XDG_DATA_HOME', ''))
    return value if value.is_absolute() else (home or Path.home()) / '.local/share'


def _inode(info):
    return info.st_dev, info.st_ino


def _signature(info):
    return (*_inode(info), info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _entry_stamp(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _check_directory(folder, directory):
    current = os.fstat(directory)
    named = os.lstat(folder)
    if (not stat.S_ISDIR(named.st_mode) or _inode(named) != _inode(current)
            or current.st_uid != os.getuid() or current.st_mode & 0o022
            or named.st_uid != os.getuid() or named.st_mode & 0o022):
        raise PermissionError('applications directory changed or is not exclusively user-writable')


def _inspect(directory, expected, desktop_id):
    info = _entry_stamp(directory, desktop_id)
    if info is None:
        return 'absent', None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022 or info.st_nlink != 1 or info.st_size != len(expected)):
        return 'conflict', None
    pinned = os.open(desktop_id, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC,
                     dir_fd=directory)
    try:
        signature = _signature(os.fstat(pinned))
        if _signature(info) != signature:
            return 'conflict', None
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                if _signature(os.fstat(fd)) != signature or stream.read(len(expected)+1) != expected:
                    return 'conflict', None
                named = _entry_stamp(directory, desktop_id)
                if (signature != _signature(os.fstat(fd)) or named is None
                        or signature != _signature(named)):
                    return 'conflict', None
        finally:
            os.close(fd)
        return 'registered', signature
    finally:
        os.close(pinned)


@contextmanager
def _staging_stream(directory, temporary):
    fd = os.open(temporary, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=directory)
    try:
        owned = _inode(os.fstat(fd))
        try:
            stream = os.fdopen(fd, 'wb', closefd=False)
        except BaseException as error:
            # No caller owns the stage yet. Keep the original error and
            # remove only the name that still identifies our pinned inode.
            try:
                named = _entry_stamp(directory, temporary)
                if named is not None and _inode(named) == owned:
                    os.unlink(temporary, dir_fd=directory)
                    os.fsync(directory)
            except OSError as cleanup:
                error.add_note(f'staging cleanup failed: {cleanup}')
            raise
        with stream:
            yield stream
    finally:
        os.close(fd)


def _stage_matches(directory, temporary, stream, expected, signature):
    # A same-size edit with restored mtime can share the original ctime tick.
    # Read the pinned inode, then recheck both the descriptor and its name.
    fd = stream.fileno()
    if os.pread(fd, len(expected) + 1, 0) != expected or _signature(os.fstat(fd)) != signature:
        return False
    staged = _entry_stamp(directory, temporary)
    return staged is not None and _signature(staged) == signature


def _register(folder, directory, expected, desktop_id):
    temporary = '.mallow-task-' + uuid.uuid4().hex
    with _staging_stream(directory, temporary) as stream:
        owned = _inode(os.fstat(stream.fileno()))
        published = False
        written = None
        try:
            stream.write(expected)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            written = _signature(os.fstat(stream.fileno()))
            os.fsync(stream.fileno())
            _check_directory(folder, directory)
            if not _stage_matches(directory, temporary, stream, expected, written):
                raise ValueError('launcher staging file changed')
            try:
                # Publish the pinned, synced inode rather than resolving the
                # staging name again. A removed staging inode fails safely.
                os.link(f'/proc/self/fd/{stream.fileno()}', desktop_id,
                        dst_dir_fd=directory, follow_symlinks=True)
            except FileExistsError:
                pass
            else:
                published = True
        finally:
            # Only clean up our own inode, never an observed replacement.
            staged = _entry_stamp(directory, temporary)
            if staged is not None and _inode(staged) == owned:
                signature = _signature(staged)
                # Publication adds exactly one link and changes ctime.
                # Before publication require the full stamp.
                unchanged = signature == written
                if published:
                    unchanged = (signature[:4] == written[:4]
                                 and signature[4] == written[4] + 1
                                 and signature[5:7] == written[5:7])
                if written is None or (unchanged and _stage_matches(
                        directory, temporary, stream, expected, signature)):
                    os.unlink(temporary, dir_fd=directory)
                    # Persist the publication and removal of the staging name.
                    os.fsync(directory)
        _check_directory(folder, directory)
        if published:
            named = _entry_stamp(directory, desktop_id)
            if named is None or _inode(named) != owned:
                return 'conflict'
        state, signature = _inspect(directory, expected, desktop_id)
        _check_directory(folder, directory)
        if state == 'registered':
            named = _entry_stamp(directory, desktop_id)
            if (named is None or _signature(named) != signature
                    or (published and signature[:2] != owned)):
                return 'conflict'
        return state


def _exchange_entries(directory, staged_name, desktop_id):
    rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
    if rename is None:
        raise OSError(errno.ENOSYS, 'atomic desktop entry exchange unavailable')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(directory, os.fsencode(staged_name), directory, os.fsencode(desktop_id), 2):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), desktop_id)


def _upgrade(folder, directory, expected, desktop_id, previous, signature):
    temporary = '.mallow-upgrade-' + uuid.uuid4().hex
    with _staging_stream(directory, temporary) as stream:
        owned = _inode(os.fstat(stream.fileno()))
        written = None
        exchanged = False
        try:
            stream.write(expected)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            written = _signature(os.fstat(stream.fileno()))
            os.fsync(stream.fileno())
            _check_directory(folder, directory)
            if _inspect(directory, previous, desktop_id) != ('registered', signature):
                return 'conflict'
            if not _stage_matches(directory, temporary, stream, expected, written):
                return 'conflict'

            # An exchange retains the displaced entry even if an outside writer
            # changes the live name after the final preflight observation.
            _exchange_entries(directory, temporary, desktop_id)
            exchanged = True
            state, installed = _inspect(directory, expected, desktop_id)
            if state != 'registered' or installed[:-1] != written[:-1]:
                return 'conflict'
            state, displaced = _inspect(directory, previous, temporary)
            # renameat2 updates ctime. The remaining metadata and bytes must
            # identify the exact legacy entry inspected before the exchange.
            if state != 'registered' or displaced[:-1] != signature[:-1]:
                named = _entry_stamp(directory, desktop_id)
                if named is not None and _signature(named) == installed:
                    _exchange_entries(directory, temporary, desktop_id)
                return 'conflict'

            # Make the new entry durable before discarding its predecessor.
            os.fsync(directory)
            _check_directory(folder, directory)
            current = _entry_stamp(directory, desktop_id)
            named = _entry_stamp(directory, temporary)
            if (current is None or _signature(current) != installed
                    or named is None or _signature(named) != displaced):
                return 'conflict'
            os.unlink(temporary, dir_fd=directory)
        finally:
            staged = _entry_stamp(directory, temporary)
            if staged is not None and _inode(staged) == owned:
                # Remove only our own stage. An edited replacement is preserved
                # even if the editor kept the original inode.
                signature = _signature(staged)
                unchanged = signature == written
                if exchanged:
                    unchanged = signature[:-1] == written[:-1]
                if written is None or (unchanged and _stage_matches(
                        directory, temporary, stream, expected, signature)):
                    os.unlink(temporary, dir_fd=directory)
                    staged = None
            os.fsync(directory)
            if staged is not None:
                raise OSError(errno.ESTALE, f'desktop entry preserved as {temporary}')

        # The final cleanup fsync can itself span a pathname replacement.
        _check_directory(folder, directory)
        current = _entry_stamp(directory, desktop_id)
        if current is None or _signature(current) != installed:
            return 'conflict'
        return 'registered'

def manage_entry(data, expected, action, *, desktop_id=DESKTOP_ID, managed=None, legacy=()):
    if (desktop_id not in DESKTOP_IDS and desktop_id != 'org.marshmallow.compat.desktop'
            and not re.fullmatch(r'org\.marshmallow\.compat\.[0-9a-f]{32}\.desktop', desktop_id)):
        raise ValueError('unsupported desktop entry ID')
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
        _check_directory(folder, directory)
        fcntl.flock(directory, (fcntl.LOCK_SH if action == 'status' else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        _check_directory(folder, directory)
        state, signature = _inspect(directory, expected, desktop_id)
        if state == 'conflict' and managed is not None:
            if _inspect(directory, managed, desktop_id)[0] == 'registered':
                state = 'managed'
        if state == 'conflict':
            for previous in legacy:
                legacy_state, legacy_signature = _inspect(directory, previous, desktop_id)
                if legacy_state == 'registered':
                    state, signature = 'legacy', legacy_signature
                    break
        _check_directory(folder, directory)
        if action == 'register' and state == 'absent':
            return _register(folder, directory, expected, desktop_id)
        if action == 'register' and state == 'legacy':
            return _upgrade(folder, directory, expected, desktop_id, previous, signature)
        if action == 'remove' and state in ('registered', 'legacy'):
            named = _entry_stamp(directory, desktop_id)
            if named is None or _signature(named) != signature:
                return 'conflict'
            os.unlink(desktop_id, dir_fd=directory)
            os.fsync(directory)
            _check_directory(folder, directory)
            return 'absent' if _entry_stamp(directory, desktop_id) is None else 'conflict'
        return state
    finally:
        os.close(directory)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status', 'register', 'remove'))
    args = parser.parse_args(argv)
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError('run as the desktop user, not root')
        repo = Path(__file__).resolve().parents[2]
        python = Path(sys.executable)
        if args.action == 'register' and (not python.is_file() or not os.access(python, os.X_OK)
                                           or not (repo/'apps/native/qml/Processes.qml').is_file()):
            raise ValueError('native app or interpreter missing')
        result = manage_entry(data_home(), desktop_entry(repo, python), args.action)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print({'registered':'등록됨', 'absent':'등록되지 않음',
           'conflict':'다른 등록 또는 사용자 수정 파일: 변경하지 않았습니다.'}[result])
    return int(result == 'conflict')


if __name__ == '__main__':
    sys.exit(main())
