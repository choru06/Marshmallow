#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Shell adapter for the opt-in compositor recording request socket."""
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import struct
import sys
import time

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
VIDEO = re.compile(r"marshmallow-native-[0-9]{1,20}-[0-9]{9}-[0-9]{1,10}-[0-9]{1,20}\.webm")
MAX_LINE = 8192


def socket_path(runtime, display):
    if not runtime or not NAME.fullmatch(display or ""):
        raise ValueError("Invalid session")
    directory = Path(runtime)
    info = directory.lstat()
    if not directory.is_absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Invalid runtime directory")
    path = directory / ("marshmallow-record-" + display + ".sock")
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Invalid recording socket")
    return path


def valid_path(value):
    if not isinstance(value, str) or len(value) > 4096 or not value.startswith("/") or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return False
    parts = value.split("/")[1:]
    return (len(parts) >= 2 and all(p not in ("", ".", "..") for p in parts)
            and parts[-2] == "Recordings" and VIDEO.fullmatch(parts[-1]) is not None)


def request_clock():
    # A recording observation expires during suspend as well as while awake.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def proxy(peer, parent_fd, stopped, aborted, emit):
    """Translate a single connection to the existing shell event contract."""
    deadline = request_clock() + 105
    phase = "request"
    sent_stop = False
    buffer = b""
    def current():
        if aborted() or select.select([parent_fd], [], [], 0)[0]:
            raise ValueError("Shell disconnected")
        remaining = deadline - request_clock()
        if remaining <= 0:
            raise ValueError("Recording timed out")
        return remaining

    def arm_io():
        peer.settimeout(min(2, current()))
        # Timeout setup can cross the elapsed deadline or receive a stop
        # signal. Revalidate immediately before entering socket I/O.
        current()

    arm_io()
    peer.sendall(b"R")
    while True:
        current()
        if stopped() and not sent_stop and phase != "request":
            arm_io()
            peer.sendall(b"S")
            sent_stop = True
        readable, _, _ = select.select([parent_fd, peer], [], [], min(0.1, current()))
        if parent_fd in readable or aborted():
            raise ValueError("Shell disconnected")
        current()
        if peer not in readable:
            continue
        arm_io()
        data = peer.recv(MAX_LINE)
        current()
        if not data:
            raise ValueError("Compositor disconnected")
        buffer += data
        while b"\n" in buffer:
            current()
            line, buffer = buffer.split(b"\n", 1)
            if len(line) > MAX_LINE:
                raise ValueError("Oversized event")
            event = line.decode("utf-8", "strict")
            if event == "selecting" and phase == "request":
                phase = event
            elif event == "connecting" and phase == "selecting":
                phase = event
            elif event == "recording" and phase == "connecting":
                phase = event
            elif event == "stopping" and phase in ("connecting", "recording"):
                phase = event
            elif event == "cancelled":
                current()
                emit("cancelled")
                return 0
            elif event == "error":
                raise ValueError("Compositor rejected recording")
            elif event.startswith("saved\t") and phase == "stopping" and valid_path(event[6:]):
                current()
                emit("saved", path=event[6:])
                return 0
            else:
                raise ValueError("Unexpected recording event")
            current()
            emit(phase)
        if len(buffer) > MAX_LINE:
            raise ValueError("Oversized event")


def main():
    if sys.argv[1:] != ["--shell"] or not stat.S_ISFIFO(os.fstat(0).st_mode):
        return 2
    stopped = False
    aborted = False

    def stop(signum, _frame):
        nonlocal stopped, aborted
        if signum == signal.SIGINT:
            stopped = True
        else:
            aborted = True

    def emit(phase, **value):
        print(json.dumps({"phase": phase, **value}, ensure_ascii=False), flush=True)

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, stop)
    try:
        path = socket_path(os.environ.get("XDG_RUNTIME_DIR"), os.environ.get("WAYLAND_DISPLAY"))
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(2)
            peer.connect(str(path))
            _, uid, _ = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
            if uid != os.getuid():
                raise ValueError("Unexpected compositor owner")
            return proxy(peer, 0, lambda: stopped, lambda: aborted, emit)
    except (OSError, ValueError):
        emit("error", message="자체 녹화를 완료하지 못했습니다. 컴포지터의 녹화 제어 설정과 FFmpeg를 확인하세요.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
