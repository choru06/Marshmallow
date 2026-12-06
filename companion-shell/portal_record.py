#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Explicit, video-only ScreenCast recording in a foreground terminal."""
from datetime import datetime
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


def encode_video(executable, probe, node, remote_fd, output_fd, stopped, alive):
    process = subprocess.Popen(pipeline(executable, node, remote_fd, output_fd),
                               pass_fds=(remote_fd, output_fd), start_new_session=True,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    end = time.monotonic() + MAX_SECONDS
    try:
        while True:
            if not alive() or process.poll() is not None:
                raise ValueError('Recording connection ended')
            if stopped() or time.monotonic() >= end or os.fstat(output_fd).st_size >= STOP_AT_BYTES:
                break
            time.sleep(0.2)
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


def save_video(folder, encode):
    folder.mkdir(parents=True, exist_ok=True)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    token = secrets.token_hex(16)
    stage = '.marshmallow-record-' + token + '.tmp'
    name = datetime.now().strftime('marshmallow-%Y%m%d-%H%M%S-') + token + '.webm'
    fd = None
    try:
        fd = os.open(stage, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        encode(fd)
        info = os.fstat(fd)
        current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
        opened, actual = os.fstat(directory), folder.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or not 4 < info.st_size <= MAX_BYTES or os.pread(fd, 4, 0) != b'\x1a\x45\xdf\xa3'
                or (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)
                or (opened.st_dev, opened.st_ino) != (actual.st_dev, actual.st_ino)):
            raise ValueError('Invalid recording')
        os.fsync(fd)
        os.link(stage, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        return folder / name
    finally:
        try:
            if fd is not None:
                os.close(fd)
                os.unlink(stage, dir_fd=directory)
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


def record_session(connection, Gio, GLib, executable, probe, stopped):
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

    def alive():
        context = GLib.MainContext.default()
        for _ in range(64):
            if not context.pending():
                break
            context.iteration(False)
        return not lost and not connection.is_closed()

    def request(method, signature, prefix, options, parser=response_dict):
        if not alive():
            raise ValueError('Portal session ended')
        return request_portal(connection, Gio, GLib, SCREENCAST, 1, method, signature,
                              prefix, options, parser, stopped, pinned=identity)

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
        print('녹화 세션 연결 중 · Ctrl+C로 중지 및 저장', file=sys.stderr, flush=True)
        return save_video(recording_folder(), lambda fd: encode_video(executable, probe, node, remote, fd, stopped, alive))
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
    if sys.argv[1:] or not sys.stdin.isatty() or not sys.stderr.isatty() or not os.environ.get('WAYLAND_DISPLAY'):
        print('Wayland 터미널에서 인수 없이 실행하세요.', file=sys.stderr)
        return 2
    executable, probe = shutil.which('gst-launch-1.0'), shutil.which('ffprobe')
    if not executable or not probe:
        print('GStreamer 녹화 플러그인과 ffprobe를 설치하세요.', file=sys.stderr)
        return 1
    stopped = False

    def stop(_signum, _frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    print('녹화할 화면을 선택하세요. 소리는 녹음하지 않습니다.', file=sys.stderr, flush=True)
    try:
        path = with_portal(lambda connection, Gio, GLib: record_session(connection, Gio, GLib, executable, probe, lambda: stopped))
    except PortalCancelled:
        print('녹화를 취소했습니다.', file=sys.stderr)
        return 0
    except (PortalUnavailable, OSError, ValueError, subprocess.SubprocessError):
        print('녹화를 저장하지 못했습니다. ScreenCast Portal, GStreamer 플러그인, 저장 공간을 확인하세요.', file=sys.stderr)
        return 1
    print(path, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
