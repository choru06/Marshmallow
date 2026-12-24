#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Explicit ScreenCast recording in a foreground terminal or for the shell.

Video only by default. Microphone and/or system sound (the default sink's
monitor) are recorded only when explicitly requested with --audio.
"""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import select
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import time

from portal_picker import (BUS, BUS_PATH, DESKTOP, PORTAL, PortalCancelled,
                           PortalUnavailable, dbus_call, probe_interface,
                           request_portal, single_value, with_portal)

SCREENCAST = 'org.freedesktop.portal.ScreenCast'
SESSION = 'org.freedesktop.portal.Session'
MAX_SECONDS = 30 * 60
MAX_BYTES = 2 * 1024 * 1024 * 1024
STOP_AT_BYTES = MAX_BYTES - 32 * 1024 * 1024
# gst-launch -e needs time to drain encoders and rewrite the WebM header.
FINALIZE_SECONDS = 10
# Stop and finalize before the filesystem itself runs out of space.
SPACE_STOP_BYTES = 64 * 1024 * 1024
# A recording is not started when less than this is free.
SPACE_RESERVE_BYTES = 256 * 1024 * 1024

AUDIO_CHOICES = ('none', 'mic', 'system', 'both')
# ScreenCast source type bits. Virtual monitors (4) are never requested.
SOURCE_TYPES = {'monitor': 1, 'window': 2}
MAX_STREAMS = 4
MAX_DIMENSION = 16383
# Explicit encoder rates make the space estimate meaningful. Screen content
# at 0.05 bit per pixel per frame; 1920x1080 at 30 fps is about 3.1 Mbit/s.
FRAME_RATE = 30
VIDEO_BITS_PER_PIXEL = 0.05
MIN_VIDEO_BITRATE = 500_000
MAX_VIDEO_BITRATE = 8_000_000
FALLBACK_VIDEO_BITRATE = 4_000_000
AUDIO_BITRATE = 128_000
AUDIO_RATE = 48000
# Container overhead and encoder overshoot; estimates are deliberately low.
ESTIMATE_MARGIN = 1.25
AUDIO_ELEMENTS = ('pulsesrc', 'audioconvert', 'audioresample', 'opusenc')
DEVICE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:+@-]{0,254}')
EBML_MAGIC = b'\x1a\x45\xdf\xa3'
MATROSKA_SEGMENT = 0x18538067


class RecordingBusy(ValueError):
    pass


class SourceTypeUnsupported(ValueError):
    pass


class AudioUnavailable(ValueError):
    pass


class FinalizeFailed(ValueError):
    """The stop path ran but the WebM was not published; reason says which check failed."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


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


def stream_size(properties):
    size = properties.get('size')
    if (isinstance(size, (list, tuple)) and len(size) == 2
            and all(type(value) is int and 0 < value <= MAX_DIMENSION for value in size)):
        return size[0], size[1]
    return None


def stream_list(response, limit=1):
    """Validated (node, (width, height) or None) pairs from a Start response."""
    streams = response_dict(response).get('streams')
    if not isinstance(streams, (list, tuple)) or not 1 <= len(streams) <= limit:
        raise ValueError('Unexpected stream count')
    result = []
    for stream in streams:
        if (not isinstance(stream, (list, tuple)) or len(stream) != 2
                or type(stream[0]) is not int or not 0 < stream[0] < 2**32
                or not isinstance(stream[1], dict)):
            raise ValueError('Invalid stream')
        result.append((stream[0], stream_size(stream[1])))
    if len({node for node, _ in result}) != len(result):
        raise ValueError('Duplicate stream')
    return result


def stream_node(response):
    return stream_list(response)[0][0]


def canvas_layout(streams):
    """Side-by-side layout ((node, x, width, height), ...) for fixed-size canvases."""
    if any(size is None for _, size in streams):
        raise ValueError('Stream size unavailable')
    layout, x = [], 0
    for node, (width, height) in streams:
        layout.append((node, x, width, height))
        x += width
    if x > MAX_DIMENSION:
        raise ValueError('Canvas too large')
    return tuple(layout)


def video_bitrate(sizes):
    if not sizes or any(size is None for size in sizes):
        return FALLBACK_VIDEO_BITRATE
    pixels = sum(width * height for width, height in sizes)
    return int(min(MAX_VIDEO_BITRATE, max(MIN_VIDEO_BITRATE, pixels * FRAME_RATE * VIDEO_BITS_PER_PIXEL)))


def audio_branch(devices):
    # Each device is a validated PulseAudio-compatible source name. Mixed
    # sources share one Opus track; WebM players expect a single audio track.
    caps = f'audio/x-raw,rate={AUDIO_RATE},channels=2'
    encode = ['opusenc', f'bitrate={AUDIO_BITRATE}', '!', 'queue', '!', 'mux.']
    if len(devices) == 1:
        return ['pulsesrc', f'device={devices[0]}', '!', 'audioconvert', '!', 'audioresample',
                '!', caps, '!', 'queue', '!', *encode]
    argv = ['audiomixer', 'name=amix', '!', 'audioconvert', '!', *encode]
    for device in devices:
        argv += ['pulsesrc', f'device={device}', '!', 'audioconvert', '!', 'audioresample',
                 '!', caps, '!', 'queue', '!', 'amix.']
    return argv


def pipeline(executable, node, remote_fd, output_fd, *, audio=(), bitrate=FALLBACK_VIDEO_BITRATE):
    """gst-launch argv. node is one PipeWire node, or a canvas_layout() tuple."""
    # The remote FD grants access only to the selected portal stream(s). The
    # sink opens our reserved inode, not a user-supplied launch expression.
    if len(audio) > 2 or any(not isinstance(d, str) or not DEVICE_NAME.fullmatch(d) for d in audio):
        raise ValueError('Invalid audio device')
    if type(bitrate) is not int or not 0 < bitrate <= MAX_VIDEO_BITRATE:
        raise ValueError('Invalid bitrate')
    encode = ['vp8enc', 'deadline=1', f'target-bitrate={bitrate}', '!']
    if audio:
        encode += ['queue', '!']
    sink = ['webmmux', 'name=mux', '!', 'filesink', f'location=/proc/self/fd/{output_fd}']
    if isinstance(node, int):
        argv = [executable, '-e', '-q', 'pipewiresrc', f'fd={remote_fd}', f'path={node}',
                '!', 'videoconvert', '!', 'videorate', '!', f'video/x-raw,framerate={FRAME_RATE}/1',
                '!', *encode, *sink]
    else:
        if not 1 <= len(node) <= MAX_STREAMS:
            raise ValueError('Invalid canvas')
        width = sum(item[2] for item in node)
        height = max(item[3] for item in node)
        argv = [executable, '-e', '-q', 'compositor', 'name=canvas', 'background=black',
                *(f'sink_{index}::xpos={x}' for index, (_, x, _, _) in enumerate(node)),
                '!', f'video/x-raw,width={width},height={height},framerate={FRAME_RATE}/1',
                '!', 'videoconvert', '!', *encode, *sink]
        for index, (stream, _, w, h) in enumerate(node):
            # A resized window is scaled into its initial slot; the muxer
            # never sees a mid-stream resolution change.
            argv += ['pipewiresrc', f'fd={remote_fd}', f'path={stream}', '!', 'videoconvert',
                     '!', 'videoscale', '!', f'video/x-raw,width={w},height={h},pixel-aspect-ratio=1/1',
                     '!', 'queue', '!', f'canvas.sink_{index}']
    if audio:
        argv += audio_branch(tuple(audio))
    return argv


def _vint(data, offset, keep_marker=False):
    if offset >= len(data):
        raise ValueError('Truncated EBML')
    first = data[offset]
    length = 1
    while length <= 8 and not first & (0x80 >> (length - 1)):
        length += 1
    if length > 8 or offset + length > len(data):
        raise ValueError('Invalid EBML')
    value = first if keep_marker else first & ((0x80 >> (length - 1)) - 1)
    for byte in data[offset + 1:offset + length]:
        value = value << 8 | byte
    return value, length


def container_finalized(header, file_size):
    """True when a WebM's Segment has a known size that ends exactly at EOF.

    The muxer writes an "unknown" Segment size while live and rewrites it
    with Duration and Cues on EOS. A killed or truncated recording fails.
    """
    try:
        ebml, length = _vint(header, 0, True)
        if ebml != int.from_bytes(EBML_MAGIC, 'big'):
            return False
        size, size_length = _vint(header, length)
        offset = length + size_length + size
        segment, length = _vint(header, offset, True)
        if segment != MATROSKA_SEGMENT:
            return False
        size, size_length = _vint(header, offset + length)
    except ValueError:
        return False
    if size == (1 << (7 * size_length)) - 1:
        return False
    return offset + length + size_length + size == file_size


def _first_packet(probe, fd, selector):
    result = subprocess.run([probe, '-v', 'error', '-select_streams', selector,
                             '-read_intervals', '%+#1', '-show_entries', 'packet=size',
                             '-of', 'csv=p=0', f'/proc/self/fd/{fd}'], pass_fds=(fd,),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=10, check=True)
    size = result.stdout.strip()
    return size.isdigit() and int(size) > 0


def verify_video(probe, fd, *, audio=False):
    if not container_finalized(os.pread(fd, 4096, 0), os.fstat(fd).st_size):
        raise FinalizeFailed('container', 'Recording container not finalized')
    if not _first_packet(probe, fd, 'v:0'):
        raise FinalizeFailed('video', 'No video packet')
    if audio and not _first_packet(probe, fd, 'a:0'):
        raise FinalizeFailed('audio', 'No audio packet')


def free_bytes(path):
    """Free bytes for an unprivileged writer at path or its nearest ancestor."""
    path = Path(path)
    while True:
        try:
            info = os.statvfs(path)
            return info.f_bavail * info.f_frsize
        except FileNotFoundError:
            if path.parent == path:
                return None
            path = path.parent
        except OSError:
            return None


def estimate_seconds(free, bitrate):
    """Approximate recordable seconds, bounded by the time and size limits."""
    if free is None:
        return None
    usable = min(free - SPACE_RESERVE_BYTES, STOP_AT_BYTES)
    if usable <= 0:
        return 0
    return int(min(MAX_SECONDS, usable * 8 / (bitrate * ESTIMATE_MARGIN)))


def _fd_free_bytes(fd):
    try:
        info = os.fstatvfs(fd)
    except OSError:
        return None
    return info.f_bavail * info.f_frsize


def encode_video(executable, probe, node, remote_fd, output_fd, stopped, alive, *,
                 progress=lambda phase, **value: None, audio=(), bitrate=FALLBACK_VIDEO_BITRATE,
                 space=lambda fd: None):
    # The lease includes suspend time and is independent of wall-clock edits.
    # Obtain it before launching: clock failure cannot orphan an encoder.
    end = time.clock_gettime(time.CLOCK_BOOTTIME) + MAX_SECONDS
    argv = pipeline(executable, node, remote_fd, output_fd, audio=audio, bitrate=bitrate)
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
            elif (free := space(output_fd)) is not None and free < SPACE_STOP_BYTES:
                reason = 'space-limit'
            else:
                time.sleep(0.2)
                continue
            break
        progress('stopping', reason=reason)
        # gst-launch -e turns SIGINT into EOS: every source drains, the
        # muxer rewrites the Segment size, Duration and Cues, then exits 0.
        process.send_signal(signal.SIGINT)
        if process.wait(timeout=FINALIZE_SECONDS) != 0:
            raise FinalizeFailed('encoder', 'Recording did not finalize')
        if not alive():
            raise ValueError('Recording did not finalize')
        verify_video(probe, output_fd, audio=bool(audio))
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


def parse_inspect(text):
    """Quoted properties from `wpctl inspect` output."""
    properties = {}
    for line in text.splitlines():
        match = re.fullmatch(r'\s*\*?\s*([A-Za-z0-9_.-]+)\s*=\s*"([^"]*)"\s*', line)
        if match:
            properties.setdefault(match[1], match[2])
    return properties


def _label(value):
    text = ''.join(c for c in value if c.isprintable()).strip()
    return text[:128]


def audio_device(properties, kind):
    """Capture name and label for a default source ('mic') or sink ('system')."""
    name = properties.get('node.name', '')
    media = properties.get('media.class', '')
    if kind == 'mic':
        if not media.startswith('Audio/Source'):
            return None
        capture = name
    else:
        if media != 'Audio/Sink':
            return None
        # PipeWire's PulseAudio server exposes every sink's monitor as <sink>.monitor.
        capture = name + '.monitor'
    if not DEVICE_NAME.fullmatch(capture):
        return None
    return {'device': capture, 'label': _label(properties.get('node.description') or name)}


def _tool(argv, timeout=4):
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None
    return result.stdout if result.returncode == 0 else None


def pulse_compatible(environ=os.environ):
    if environ.get('PULSE_SERVER'):
        return True
    runtime = environ.get('XDG_RUNTIME_DIR', '')
    try:
        return bool(runtime) and stat.S_ISSOCK(os.stat(Path(runtime) / 'pulse' / 'native').st_mode)
    except OSError:
        return False


def audio_inventory(which=shutil.which, run=_tool, environ=os.environ):
    """Read-only audio source discovery. Never opens a capture stream."""
    result = {'available': False, 'reason': None, 'mic': None, 'system': None, 'choices': ['none']}
    wpctl = which('wpctl')
    if not wpctl:
        result['reason'] = 'wpctl-missing'
        return result
    inspect = which('gst-inspect-1.0')
    if not inspect or any(run([inspect, '--exists', element]) is None for element in AUDIO_ELEMENTS):
        result['reason'] = 'gstreamer-audio-missing'
        return result
    if not pulse_compatible(environ):
        result['reason'] = 'pulse-compat-missing'
        return result
    for kind, target in (('mic', '@DEFAULT_AUDIO_SOURCE@'), ('system', '@DEFAULT_AUDIO_SINK@')):
        text = run([wpctl, 'inspect', target])
        if text is not None:
            result[kind] = audio_device(parse_inspect(text), kind)
    if result['mic'] and result['system'] and run([inspect, '--exists', 'audiomixer']) is not None:
        result['choices'] = list(AUDIO_CHOICES)
    else:
        result['choices'] += [kind for kind in ('mic', 'system') if result[kind]]
    result['available'] = len(result['choices']) > 1
    if not result['available']:
        result['reason'] = 'no-default-device'
    return result


def audio_devices(choice, inventory):
    """Capture device names for an explicit --audio choice."""
    if choice == 'none':
        return ()
    if choice not in inventory['choices']:
        raise AudioUnavailable(choice)
    kinds = ('mic', 'system') if choice == 'both' else (choice,)
    return tuple(inventory[kind]['device'] for kind in kinds)


def available_source_types(connection, Gio, GLib, owner):
    call = dbus_call(connection, Gio, GLib)
    try:
        value = single_value(call(owner, DESKTOP, 'org.freedesktop.DBus.Properties', 'Get', '(ss)',
                                  (SCREENCAST, 'AvailableSourceTypes'), '(v)'))
    except GLib.Error as error:
        raise PortalUnavailable() from error
    if type(value) is not int or not 0 <= value < 2**32:
        raise PortalUnavailable()
    return value


def record_session(connection, Gio, GLib, executable, probe, stopped, *, progress=lambda phase, **value: None,
                   parent_alive=lambda: True, audio=(), types=SOURCE_TYPES['monitor'], multiple=False):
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
        if types != SOURCE_TYPES['monitor']:
            # Only an explicit request beyond the default asks for support.
            if types & ~available_source_types(connection, Gio, GLib, owner):
                raise SourceTypeUnsupported()
        # Existing monitors (or windows on request); never a restore token or
        # virtual monitor. Portal audio does not exist; audio is local capture.
        request('SelectSources', '(oa{sv})', (session,), {'types': GLib.Variant('u', types),
                'multiple': GLib.Variant('b', multiple)})
        streams = request('Start', '(osa{sv})', (session, ''), {},
                          lambda response: stream_list(response, MAX_STREAMS if multiple else 1))
        if len(streams) > 1 or (types & SOURCE_TYPES['window'] and streams[0][1] is not None):
            node = canvas_layout(streams)
        else:
            node = streams[0][0]
        bitrate = video_bitrate([size for _, size in streams])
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
        folder = recording_folder()
        progress('connecting', streams=[{'width': size[0], 'height': size[1]} if size else None
                                        for _, size in streams],
                 audioSources=len(audio), estimatedSeconds=estimate_seconds(
                     free_bytes(folder), bitrate + (AUDIO_BITRATE if audio else 0)))
        return save_video(folder, lambda fd: encode_video(executable, probe, node, remote, fd, stopped, alive,
                                                            progress=progress, audio=audio, bitrate=bitrate,
                                                            space=_fd_free_bytes),
                          alive=alive)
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


USAGE = ('사용법: portal_record.py [--audio none|mic|system|both] [--multiple] [--types monitor[,window]]\n'
         '       portal_record.py --plan [--json]')


def parse_options(argv):
    """Strict option parser; raises ValueError on anything unexpected."""
    options = {'shell': False, 'plan': False, 'json': False, 'audio': 'none',
               'multiple': False, 'types': SOURCE_TYPES['monitor']}
    seen = set()
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg in seen:
            raise ValueError('Duplicate option')
        seen.add(arg)
        if arg in ('--shell', '--plan', '--json', '--multiple'):
            options[arg[2:]] = True
        elif arg == '--audio' and args and args[0] in AUDIO_CHOICES:
            options['audio'] = args.pop(0)
        elif arg == '--types' and args:
            names = args.pop(0).split(',')
            if not names or len(set(names)) != len(names) or any(name not in SOURCE_TYPES for name in names):
                raise ValueError('Invalid source types')
            options['types'] = sum(SOURCE_TYPES[name] for name in names)
        else:
            raise ValueError('Invalid option')
    if options['json'] and not options['plan']:
        raise ValueError('--json requires --plan')
    if options['plan'] and seen - {'--plan', '--json'}:
        raise ValueError('--plan takes no recording options')
    if options['shell'] and options['plan']:
        raise ValueError('--shell and --plan are exclusive')
    return options


def _portal_source_types():
    def query(connection, Gio, GLib):
        owner, _ = probe_interface(connection, Gio, GLib, SCREENCAST, 1)
        return available_source_types(connection, Gio, GLib, owner)
    try:
        value = with_portal(query)
    except (PortalUnavailable, ValueError, OSError):
        return None
    return [name for name, bit in SOURCE_TYPES.items() if value & bit]


def recording_plan(inventory=None, folder=None, source_types=None):
    """Read-only pre-recording summary. Opens no portal session or stream."""
    inventory = audio_inventory() if inventory is None else inventory
    folder = recording_folder() if folder is None else folder
    free = free_bytes(folder)
    estimates = {choice: estimate_seconds(free, FALLBACK_VIDEO_BITRATE + (AUDIO_BITRATE if choice != 'none' else 0))
                 for choice in inventory['choices']}
    return {
        'audio': {'available': inventory['available'], 'reason': inventory['reason'],
                  'choices': inventory['choices'], 'default': 'none',
                  'mic': inventory['mic'] and inventory['mic']['label'],
                  'system': inventory['system'] and inventory['system']['label']},
        # The portal reports stream sizes only after the user selects a source.
        'resolution': None,
        'resolutionKnownAfterSelection': True,
        'sourceTypes': source_types,
        'folder': str(folder),
        'freeBytes': free,
        'assumedVideoBitrate': FALLBACK_VIDEO_BITRATE,
        'estimatedSeconds': estimates,
        'limits': {'maxSeconds': MAX_SECONDS, 'maxBytes': MAX_BYTES, 'reserveBytes': SPACE_RESERVE_BYTES},
    }


# Why a stopped recording was not kept. save_video removes the staging file.
FINALIZE_MESSAGES = {
    'encoder': '녹화 인코더가 정상적으로 끝나지 않아 영상을 저장하지 않았습니다.',
    'container': 'WebM 파일 마무리를 확인하지 못해 영상을 저장하지 않았습니다.',
    'video': '영상 프레임이 기록되지 않아 저장하지 않았습니다.',
    'audio': '소리가 기록되지 않아 저장하지 않았습니다. 음원 장치를 확인하세요.',
}
AUDIO_LABELS = {'none': '소리 없음', 'mic': '마이크', 'system': '시스템 소리', 'both': '마이크+시스템 소리'}
AUDIO_REASONS = {'wpctl-missing': 'wpctl(WirePlumber)이 없어 음원을 확인할 수 없습니다.',
                 'gstreamer-audio-missing': 'GStreamer 오디오 플러그인(pulsesrc, opusenc 등)이 없어 음원을 확인할 수 없습니다.',
                 'pulse-compat-missing': 'PipeWire의 PulseAudio 호환 서버를 찾지 못해 음원을 확인할 수 없습니다.',
                 'no-default-device': '기본 입력·출력 장치를 확인할 수 없습니다.'}


def _duration(seconds):
    if seconds is None:
        return '확인 불가'
    if seconds <= 0:
        return '저장 공간 부족'
    text = f'약 {seconds // 60}분' if seconds >= 60 else f'약 {seconds}초'
    return text + (' (30분 제한)' if seconds >= MAX_SECONDS else '')


def plan_text(plan):
    audio = plan['audio']
    free = plan['freeBytes']
    lines = ['녹화 전 안내',
             f"저장 폴더: {plan['folder']} (여유 {'확인 불가' if free is None else f'{free / 1024**3:.1f} GiB'})",
             '해상도: 화면을 선택하면 Portal이 알려 준 크기로 표시합니다.']
    names = {'monitor': '화면', 'window': '창'}
    lines.append('선택 가능한 대상: ' + ('ScreenCast Portal 확인 불가' if plan['sourceTypes'] is None
                                     else ', '.join(names[t] for t in plan['sourceTypes']) or '없음'))
    if audio['available']:
        lines.append('음원(기본: 소리 없음): ' + ', '.join(
            AUDIO_LABELS[c] + (f" - {audio[c]}" if c in ('mic', 'system') and audio[c] else '')
            for c in audio['choices']))
    else:
        lines.append('음원 확인 불가: ' + AUDIO_REASONS.get(audio['reason'], '') + ' 소리 없이 녹화할 수 있습니다.')
    lines.append(f"가능한 시간(대략, 영상 {plan['assumedVideoBitrate'] // 1000000}Mbps 가정):")
    for choice, seconds in plan['estimatedSeconds'].items():
        lines.append(f'  {AUDIO_LABELS[choice]}: {_duration(seconds)}')
    return '\n'.join(lines)


def show_plan(as_json):
    plan = recording_plan(source_types=_portal_source_types())
    if as_json:
        print(json.dumps({'ok': True, 'value': plan}, ensure_ascii=False), flush=True)
    else:
        print(plan_text(plan), flush=True)
    return 0


def main():
    try:
        options = parse_options(sys.argv[1:])
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    if options['plan']:
        return show_plan(options['json'])
    shell = options['shell']
    if (not os.environ.get('WAYLAND_DISPLAY') or (shell and not stat.S_ISFIFO(os.fstat(0).st_mode))
            or (not shell and (not sys.stdin.isatty() or not sys.stderr.isatty()))):
        print('Wayland 터미널 또는 셸에서 실행하세요.', file=sys.stderr)
        return 2
    choice = options['audio']

    def emit(phase, **value):
        if shell:
            print(json.dumps({'phase': phase, **value}, ensure_ascii=False), flush=True)
        elif phase == 'saved':
            print(value['path'], flush=True)
        else:
            sound = '소리는 녹음하지 않습니다.' if choice == 'none' else AUDIO_LABELS[choice] + '를 함께 녹음합니다.'
            messages = {'selecting': '녹화할 화면을 선택하세요. ' + sound,
                        'connecting': '녹화 세션 연결 중 · Ctrl+C로 중지 및 저장',
                        'recording': '녹화 중', 'stopping': '녹화 저장 중', 'cancelled': '녹화를 취소했습니다.'}
            limits = {'time-limit': '30분 녹화 제한에 도달하여 저장 중',
                      'size-limit': '녹화 용량 제한에 도달하여 저장 중',
                      'space-limit': '저장 공간이 거의 차서 저장 중'}
            message = limits.get(value.get('reason'), messages.get(phase, '')) if phase == 'stopping' else messages.get(phase, '')
            if phase == 'connecting' and 'estimatedSeconds' in value:
                sizes = [f"{s['width']}×{s['height']}" if s else '크기 미상' for s in value.get('streams', [])]
                message = (f"해상도 {' + '.join(sizes)} · {AUDIO_LABELS[choice]} · "
                           f"가능한 시간 {_duration(value['estimatedSeconds'])}\n" + message)
            print(value.get('message', message), file=sys.stderr, flush=True)

    executable, probe = shutil.which('gst-launch-1.0'), shutil.which('ffprobe')
    if not executable or not probe:
        emit('error', message='GStreamer 녹화 플러그인과 ffprobe를 설치하세요.')
        return 1
    try:
        audio = audio_devices(choice, audio_inventory()) if choice != 'none' else ()
    except AudioUnavailable:
        emit('error', reason='audio-unavailable',
             message=(f'선택한 음원({AUDIO_LABELS[choice]})을 지금 확인할 수 없습니다. 소리 설정을 확인하거나 소리 없이 녹화하세요.'
                      if shell else '요청한 음원을 확인할 수 없습니다. --plan으로 선택 가능한 음원을 확인하세요.'))
        return 1
    free = free_bytes(recording_folder())
    if free is not None and free < SPACE_RESERVE_BYTES:
        emit('error', message='저장 공간이 부족합니다.')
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
                progress=emit, parent_alive=parent_alive, audio=audio,
                types=options['types'], multiple=options['multiple']))
    except PortalCancelled:
        emit('cancelled')
        return 0
    except RecordingBusy:
        emit('error', message='이미 다른 녹화가 진행 중입니다.')
        return 1
    except SourceTypeUnsupported:
        emit('error', message='ScreenCast Portal이 요청한 녹화 대상 종류를 지원하지 않습니다.')
        return 1
    except FinalizeFailed as error:
        emit('error', reason='finalize-' + error.reason, message=FINALIZE_MESSAGES[error.reason])
        return 1
    except (PortalUnavailable, OSError, ValueError, subprocess.SubprocessError):
        emit('error', message='녹화를 저장하지 못했습니다. ScreenCast Portal, GStreamer 플러그인, 저장 공간을 확인하세요.')
        return 1
    emit('saved', path=str(path))
    return 0


if __name__ == '__main__':
    sys.exit(main())
