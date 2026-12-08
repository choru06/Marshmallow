#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Explicit, short microphone peak measurement. Never writes audio to disk."""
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
    peak = max(abs(value) for (value,) in struct.iter_unpack("=h", block))
    return min(100, (peak * 100 + 16384) // 32768)


def audio_clock():
    # Count suspended time without trusting the adjustable wall clock.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def measure(argv, control_fd, emit, *, duration=DURATION):
    # A killed shell/helper cannot leave pw-record running. The preexec
    # function runs in this single-threaded worker before exec on Linux.
    parent = os.getpid()
    libc = ctypes.CDLL(None, use_errno=True)
    def parent_death():
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
            os._exit(125)

    deadline = audio_clock() + duration
    if select.select([control_fd], [], [], 0)[0]:
        return "stopped"
    if audio_clock() >= deadline:
        return "no-samples"
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, preexec_fn=parent_death,
                               env={**os.environ, "LC_ALL": "C"})
    received = 0
    buffer = bytearray()
    try:
        fd = process.stdout.fileno()
        while True:
            remaining = deadline - audio_clock()
            if remaining <= 0:
                return "finished" if received else "no-samples"
            # Relative select timeouts may pause during suspend. Recheck
            # elapsed time after short waits even if no PCM arrives.
            readable, _, _ = select.select([control_fd, fd], [], [], min(.25, remaining))
            if control_fd in readable:
                # Any command or pipe EOF means stop, before consuming audio.
                return "stopped"
            if fd not in readable:
                continue
            # Readiness may be observed after the scheduler has delayed us.
            if audio_clock() >= deadline:
                return "finished" if received else "no-samples"
            chunk = os.read(fd, BLOCK - len(buffer))
            if audio_clock() >= deadline:
                return "finished" if received else "no-samples"
            if not chunk:
                return "disconnected"
            buffer.extend(chunk)
            if len(buffer) == BLOCK:
                peak = peak_percent(buffer)
                buffer.clear()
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
