#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Explicit, short microphone peak measurement. Never writes audio to disk."""
from contextlib import contextmanager
import ctypes
import json
import os
import re
import select
import signal
import struct
import subprocess
import sys
import time

DURATION = 10.0
REAP_TIMEOUT = 0.2
FALLBACK_WAIT = 0.25
RATE = 16000
BLOCK = RATE // 10 * 2
MAX_SERIAL = 2**64 - 1


def command(serial):
    if not isinstance(serial, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", serial) or int(serial) > MAX_SERIAL:
        raise ValueError("invalid source serial")
    properties = {"node.dont-fallback": True, "node.dont-reconnect": True, "node.dont-move": True,
                  "application.name": "Marshmallow microphone test", "media.name": "Microphone level check"}
    # pw-cat documents "-" as raw stdout; older versions have no --raw flag.
    return ["pw-record", "--target", serial, "--rate", str(RATE),
            "--channels", "1", "--format", "s16", "--latency", "100ms",
            "--properties", json.dumps(properties, separators=(",", ":")), "-"]


def peak_percent(block):
    """Linear full-scale peak of native-endian signed 16-bit PCM, not gain."""
    if not block or len(block) % 2:
        raise ValueError("incomplete PCM block")
    if type(block) in (bytes, bytearray):
        # Native signed shorts match the s16 capture format. No PCM copy or
        # per-sample unpack tuple; release the view before buffer.clear().
        with memoryview(block) as raw, raw.cast("h") as samples:
            peak = max(-min(samples), max(samples))
    else:
        # Retain the original general buffer-protocol behavior.
        peak = max(abs(value) for (value,) in struct.iter_unpack("=h", block))
    return min(100, (peak * 100 + 16384) // 32768)


def audio_clock():
    # Count suspended time without trusting the adjustable wall clock.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


@contextmanager
def capture_timer(deadline):
    # An absolute BOOTTIME timer expires across suspend and wakes select on
    # resume, even if the recorder has not produced another audio block.
    fd = None
    try:
        try:
            fd = os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_CLOEXEC)
            os.timerfd_settime(fd, flags=os.TFD_TIMER_ABSTIME, initial=deadline)
        except (AttributeError, OSError, ValueError):
            if fd is not None:
                os.close(fd)
                fd = None
        yield fd
    finally:
        if fd is not None:
            os.close(fd)


def measure(argv, control_fd, emit, *, duration=DURATION):
    deadline = audio_clock() + duration
    if select.select([control_fd], [], [], 0)[0]:
        return "stopped"
    with capture_timer(deadline) as timer:
        return _measure(argv, control_fd, emit, deadline, timer)


def _measure(argv, control_fd, emit, deadline, timer):
    # A killed shell/helper cannot leave pw-record running. The preexec
    # function runs in this single-threaded worker before exec on Linux.
    parent = os.getpid()
    libc = ctypes.CDLL(None, use_errno=True)
    def parent_death():
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
            os._exit(125)

    env = {**os.environ, "LC_ALL": "C"}
    # Preparation may span a stop, control-pipe EOF, or system suspend.
    # Revalidate admission at dispatch, not only before preparing the recorder.
    if select.select([control_fd], [], [], 0)[0]:
        return "stopped"
    if audio_clock() >= deadline:
        return "no-samples"

    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, preexec_fn=parent_death,
                               env=env)
    received = 0
    buffer = bytearray()
    try:
        fd = process.stdout.fileno()
        watched = [control_fd, fd] if timer is None else [control_fd, fd, timer]
        while True:
            remaining = deadline - audio_clock()
            if remaining <= 0:
                return "finished" if received else "no-samples"
            # Python <3.13 or restricted timerfd: bound the active capture
            # wait so suspend expiry is still observed promptly after resume.
            timeout = min(remaining, FALLBACK_WAIT) if timer is None else remaining
            readable, _, _ = select.select(watched, [], [], timeout)
            if control_fd in readable:
                # Any command or pipe EOF means stop, before consuming audio.
                return "stopped"
            # Check expiry before reading, even when no audio is ready.
            if timer in readable or audio_clock() >= deadline:
                return "finished" if received else "no-samples"
            if fd not in readable:
                continue
            chunk = os.read(fd, BLOCK - len(buffer))
            if audio_clock() >= deadline:
                return "finished" if received else "no-samples"
            if not chunk:
                return "disconnected"
            buffer.extend(chunk)
            if len(buffer) == BLOCK:
                peak = peak_percent(buffer)
                buffer.clear()
                # Stop/EOF can arrive while computing the peak. Do not
                # publish a result from a capture that was already cancelled.
                if select.select([control_fd], [], [], 0)[0]:
                    return "stopped"
                if audio_clock() >= deadline:
                    return "finished" if received else "no-samples"
                received += 1
                emit({"event": "level", "peak": peak})
                # Also cap the number of blocks if a provider sends data faster
                # than real time; at most ten seconds of 16kHz PCM are read.
                if received >= int(DURATION * 10):
                    return "finished"
    finally:
        # A recorder stuck in the kernel may not exit promptly after SIGKILL.
        # Keep cleanup bounded and let main report unavailable if reaping fails.
        try:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            process.wait(timeout=REAP_TIMEOUT)
        finally:
            process.stdout.close()


def main(argv):
    run = argv[1] if len(argv) == 2 else ""
    # Do not let a stalled UI extend capture by blocking on meter output.
    fd = sys.stdout.fileno()
    os.set_blocking(fd, False)
    def emit(value):
        data = (json.dumps({**value, "run": run}, separators=(",", ":")) + "\n").encode("ascii")
        try:
            os.write(fd, data)
        except BlockingIOError:
            # Each message is smaller than PIPE_BUF and may be dropped whole.
            pass
    def interrupted(*_):
        raise SystemExit(1)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        if len(argv) != 2 or not re.fullmatch(r"[1-9][0-9]{0,9}", run) or int(run) > 2147483647:
            raise ValueError("source serial and run identity required")
        reason = measure(command(argv[0]), sys.stdin.fileno(), emit)
        emit({"event": "end", "reason": reason})
        return 0
    except (OSError, ValueError, subprocess.SubprocessError):
        try:
            emit({"event": "end", "reason": "unavailable"})
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
