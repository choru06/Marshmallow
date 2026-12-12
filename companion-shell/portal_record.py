#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Explicit, video-only ScreenCast recording in a foreground terminal."""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import select
import os
from pathlib import Path
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import time

from portal_picker import (BUS, BUS_PATH, DESKTOP, PORTAL, PortalCancelled,
                           PortalUnavailable, dbus_call, probe_interface,
                           request_portal, with_portal)

SCREENCAST = 'org.freedesktop.portal.ScreenCast'
SESSION = 'org.freedesktop.portal.Session'
MAX_SECONDS = 30 * 60
MAX_BYTES = 2 * 1024 * 1024 * 1024
STOP_AT_BYTES = MAX_BYTES - 32 * 1024 * 1024


class RecordingBusy(ValueError):
    pass


@contextmanager
def recording_lease():
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', ''))
    if not runtime.is_absolute():
        raise ValueError('Private runtime directory required')
    directory = os.open(runtime, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    fd = None
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Private runtime directory required')
        fd = os.open('marshmallow-record.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=directory)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
            raise ValueError('Invalid recording lease')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RecordingBusy() from error
        yield
    finally:
        if fd is not None:
            os.close(fd)
        os.close(directory)


def shell_alive(fd):
    # The shell keeps an empty stdin pipe open for this request. EOF or any
    # unexpected data revokes the lease; never interpret it as a command.
    return not select.select([fd], [], [], 0)[0]


def response_dict(response):
    code, value = response
    if type(code) is int and code == 1:
        raise PortalCancelled()
    if type(code) is not int or code != 0 or not isinstance(value, dict):
        raise ValueError('ScreenCast request failed')
    return value


def stream_node(response):
    streams = response_dict(response).get('streams')
    if not isinstance(streams, (list, tuple)) or len(streams) != 1:
        raise ValueError('Expected exactly one stream')
    stream = streams[0]
    if (not isinstance(stream, (list, tuple)) or len(stream) != 2
            or type(stream[0]) is not int or not 0 < stream[0] < 2**32
            or not isinstance(stream[1], dict)):
        raise ValueError('Invalid stream')
    return stream[0]


def pipeline(executable, node, remote_fd, output_fd):
    # The remote FD grants access only to the selected portal stream. The
    # sink opens our reserved inode, not a user-supplied launch expression.
    return [executable, '-e', '-q', 'pipewiresrc', f'fd={remote_fd}', f'path={node}',
            '!', 'videoconvert', '!', 'videorate', '!', 'video/x-raw,framerate=30/1',
            '!', 'vp8enc', 'deadline=1', '!', 'webmmux', '!', 'filesink',
            f'location=/proc/self/fd/{output_fd}']


def verify_video(probe, fd):
    result = subprocess.run([probe, '-v', 'error', '-select_streams', 'v:0',
                             '-read_intervals', '%+#1', '-show_entries', 'packet=size',
                             '-of', 'csv=p=0', f'/proc/self/fd/{fd}'], pass_fds=(fd,),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=10, check=True)
    size = result.stdout.strip()
    if not size.isdigit() or int(size) <= 0:
        raise ValueError('No video packet')


def encode_video(executable, probe, node, remote_fd, output_fd, stopped, alive, *, progress=lambda phase, **value: None):
    # The lease includes suspend time and is independent of wall-clock edits.
    # Obtain it before launching: clock failure cannot orphan an encoder.
    end = time.clock_gettime(time.CLOCK_BOOTTIME) + MAX_SECONDS
    argv = pipeline(executable, node, remote_fd, output_fd)
    # Preparation can outlive the portal or shell request. A stop before
    # launch cancels selection; only a stop after launch finalizes video.
    if not alive():
        raise ValueError('Recording connection ended')
    if stopped():
        raise PortalCancelled()
    process = subprocess.Popen(argv,
                               pass_fds=(remote_fd, output_fd), start_new_session=True,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    reported = False
    try:
        while True:
            if not alive() or process.poll() is not None:
                raise ValueError('Recording connection ended')
            size = os.fstat(output_fd).st_size
            if not reported and size > 4:
                progress('recording')
                reported = True
            if stopped():
                reason = 'manual'
            elif time.clock_gettime(time.CLOCK_BOOTTIME) >= end:
                reason = 'time-limit'
            elif size >= STOP_AT_BYTES:
                reason = 'size-limit'
            else:
                time.sleep(0.2)
                continue
            break
        progress('stopping', reason=reason)
        process.send_signal(signal.SIGINT)  # gst-launch -e finalizes the muxer.
        if process.wait(timeout=10) != 0 or not alive():
            raise ValueError('Recording did not finalize')
        verify_video(probe, output_fd)
        if not alive():
            raise ValueError('Recording connection ended')
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)


def _recording_stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _remove_recording_stage(directory, stage, fd):
    # Keep the descriptor open through cleanup. Do not unlink an observed
    # replacement. The stat/unlink pair is not an atomic compare-and-swap.
    try:
        current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not os.path.samestat(current, os.fstat(fd)):
        return False
    os.unlink(stage, dir_fd=directory)
    return True


def save_video(folder, encode, *, alive=lambda: True):
    missing = []
    parent = folder
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    folder.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    token = secrets.token_hex(16)
    stage = '.marshmallow-record-' + token + '.tmp'
    name = datetime.now().strftime('marshmallow-%Y%m%d-%H%M%S-') + token + '.webm'
    # Name preparation may fail; acquire the directory only afterward.
    directory = os.open(folder, flags)
    fd = None
    published = False
    try:
        fd = os.open(stage, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        encode(fd)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or not 4 < info.st_size <= MAX_BYTES
                or os.pread(fd, 4, 0) != b'\x1a\x45\xdf\xa3'):
            raise ValueError('Invalid recording')
        stamp = _recording_stamp(info)
        os.fsync(fd)
        if not alive():
            raise ValueError('Recording owner disappeared')
        # The final owner check and fsync can take time. Revalidate both
        # names and publish the verified inode, not a mutable staging path.
        if (_recording_stamp(os.fstat(fd)) != stamp
                or _recording_stamp(os.stat(stage, dir_fd=directory, follow_symlinks=False)) != stamp
                or not os.path.samestat(os.fstat(directory), folder.lstat())):
            raise ValueError('Recording changed before publication')
        os.link(f'/proc/self/fd/{fd}', name, dst_dir_fd=directory, follow_symlinks=True)
        published = True
        try:
            if not _remove_recording_stage(directory, stage, fd):
                raise ValueError('Recording staging name changed')
        finally:
            # A published video is preserved even on a later failure.
            os.fsync(directory)
            for created in missing:
                parent_fd = os.open(created.parent, flags)
                try:
                    os.fsync(parent_fd)
                finally:
                    os.close(parent_fd)
        saved = os.fstat(fd)
        if (saved.st_nlink != 1 or saved.st_mode != info.st_mode or saved.st_uid != info.st_uid
                or saved.st_size != info.st_size or saved.st_mtime_ns != info.st_mtime_ns
                or _recording_stamp(os.stat(name, dir_fd=directory, follow_symlinks=False)) != _recording_stamp(saved)
                or not os.path.samestat(os.fstat(directory), folder.lstat())):
            raise ValueError('Recording changed after publication')
        return folder / name
    finally:
        try:
            if fd is not None:
                try:
                    if not published:
                        _remove_recording_stage(directory, stage, fd)
                finally:
                    os.close(fd)
        finally:
            os.close(directory)


def recording_folder():
    base = Path.home() / 'Videos'
    executable = shutil.which('xdg-user-dir')
    if executable:
        try:
            result = subprocess.run([executable, 'VIDEOS'], capture_output=True, text=True,
                                    timeout=4, check=True)
            candidate = Path(result.stdout.strip())
            if candidate.is_absolute() and candidate != Path.home():
                base = candidate
        except (OSError, subprocess.SubprocessError):
            pass
    return (base / 'Recordings').resolve()


def record_session(connection, Gio, GLib, executable, probe, stopped, *, progress=lambda phase, **value: None, parent_alive=lambda: True):
    identity = probe_interface(connection, Gio, GLib, SCREENCAST, 1)
    owner, sender = identity
    call = dbus_call(connection, Gio, GLib)
    token = 'mm_' + secrets.token_hex(16)
    session = DESKTOP + '/session/' + sender[1:].replace('.', '_') + '/' + token
    lost = False
    subscriptions = []
    remote = None

    def changed(_connection, name, path, interface, member, parameters, _data):
        nonlocal lost
        if (name, path, interface, member) == (owner, session, SESSION, 'Closed'):
            lost = True
        elif (name, path, interface, member) == (BUS, BUS_PATH, BUS, 'NameOwnerChanged'):
            service, old, new = parameters.unpack()
            if service == PORTAL and old == owner and new != owner:
                lost = True

    def retired():
        return lost or not parent_alive() or connection.is_closed()

    def alive():
        context = GLib.MainContext.default()
        for _ in range(64):
            if not context.pending():
                break
            context.iteration(False)
        return not retired()

    def request(method, signature, prefix, options, parser=response_dict):
        if not alive():
            raise ValueError('Portal session ended')
        return request_portal(connection, Gio, GLib, SCREENCAST, 1, method, signature,
                              prefix, options, parser, lambda: stopped() or retired(), pinned=identity)

    try:
        subscriptions.append(connection.signal_subscribe(owner, SESSION, 'Closed', session, None,
                             Gio.DBusSignalFlags.NONE, changed, None))
        subscriptions.append(connection.signal_subscribe(BUS, BUS, 'NameOwnerChanged', BUS_PATH, PORTAL,
                             Gio.DBusSignalFlags.NONE, changed, None))
        created = request('CreateSession', '(a{sv})', (), {'session_handle_token': GLib.Variant('s', token)})
        if created.get('session_handle') != session:
            raise ValueError('Unexpected session handle')
        # Request a single existing monitor; no restore token, virtual monitor or audio.
        request('SelectSources', '(oa{sv})', (session,), {'types': GLib.Variant('u', 1),
                'multiple': GLib.Variant('b', False)})
        node = request('Start', '(osa{sv})', (session, ''), {}, stream_node)
        if stopped():
            raise PortalCancelled()
        if not alive() or probe_interface(connection, Gio, GLib, SCREENCAST, 1) != identity:
            raise ValueError('Portal changed')
        # The synchronous owner probe can itself span a session retirement.
        if stopped():
            raise PortalCancelled()
        if not alive():
            raise ValueError('Portal session ended')
        value, descriptors = connection.call_with_unix_fd_list_sync(
            owner, DESKTOP, SCREENCAST, 'OpenPipeWireRemote', GLib.Variant('(oa{sv})', (session, {})),
            GLib.VariantType('(h)'), Gio.DBusCallFlags.NO_AUTO_START, 2000, None, None)
        index, = value.unpack()
        if descriptors is None or type(index) is not int or not 0 <= index < descriptors.get_length():
            raise ValueError('Invalid PipeWire descriptor')
        remote = descriptors.get(index)
        if stopped():
            raise PortalCancelled()
        if not alive() or probe_interface(connection, Gio, GLib, SCREENCAST, 1) != identity:
            raise ValueError('Portal changed')
        if stopped():
            raise PortalCancelled()
        if not alive():
            raise ValueError('Portal session ended')
        progress('connecting')
        return save_video(recording_folder(), lambda fd: encode_video(executable, probe, node, remote, fd, stopped, alive,
                                                                        progress=progress), alive=alive)
    except GLib.Error as error:
        raise ValueError('ScreenCast connection failed') from error
    finally:
        if remote is not None:
            os.close(remote)
        for subscription in subscriptions:
            connection.signal_unsubscribe(subscription)
        try:
            call(owner, session, SESSION, 'Close', None, None, '()', timeout=1000)
        except GLib.Error:
            pass


def main():
    shell = sys.argv[1:] == ['--shell']
    if (not os.environ.get('WAYLAND_DISPLAY') or (shell and not stat.S_ISFIFO(os.fstat(0).st_mode))
            or (not shell and (sys.argv[1:] or not sys.stdin.isatty() or not sys.stderr.isatty()))):
        print('Wayland 터미널 또는 셸에서 실행하세요.', file=sys.stderr)
        return 2

    def emit(phase, **value):
        if shell:
            print(json.dumps({'phase': phase, **value}, ensure_ascii=False), flush=True)
        elif phase == 'saved':
            print(value['path'], flush=True)
        else:
            messages = {'selecting': '녹화할 화면을 선택하세요. 소리는 녹음하지 않습니다.',
                        'connecting': '녹화 세션 연결 중 · Ctrl+C로 중지 및 저장',
                        'recording': '녹화 중', 'stopping': '녹화 저장 중', 'cancelled': '녹화를 취소했습니다.'}
            limits = {'time-limit': '30분 녹화 제한에 도달하여 저장 중',
                      'size-limit': '녹화 용량 제한에 도달하여 저장 중'}
            message = limits.get(value.get('reason'), messages.get(phase, '')) if phase == 'stopping' else messages.get(phase, '')
            print(value.get('message', message), file=sys.stderr, flush=True)

    executable, probe = shutil.which('gst-launch-1.0'), shutil.which('ffprobe')
    if not executable or not probe:
        emit('error', message='GStreamer 녹화 플러그인과 ffprobe를 설치하세요.')
        return 1
    stopped = False
    aborted = False

    def stop(signum, _frame):
        nonlocal stopped, aborted
        if shell and signum != signal.SIGINT:
            aborted = True
        stopped = True

    def parent_alive():
        return not aborted and (not shell or shell_alive(0))

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    try:
        with recording_lease():
            emit('selecting')
            path = with_portal(lambda connection, Gio, GLib: record_session(
                connection, Gio, GLib, executable, probe, lambda: stopped,
                progress=emit, parent_alive=parent_alive))
    except PortalCancelled:
        emit('cancelled')
        return 0
    except RecordingBusy:
        emit('error', message='이미 다른 녹화가 진행 중입니다.')
        return 1
    except (PortalUnavailable, OSError, ValueError, subprocess.SubprocessError):
        emit('error', message='녹화를 저장하지 못했습니다. ScreenCast Portal, GStreamer 플러그인, 저장 공간을 확인하세요.')
        return 1
    emit('saved', path=str(path))
    return 0


if __name__ == '__main__':
    sys.exit(main())
