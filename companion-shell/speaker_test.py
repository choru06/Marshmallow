#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded local output test; no audio files or system mixer changes."""
import ctypes
import json
import math
import os
import re
import select
import signal
import struct
import subprocess
import sys
import time

RATE = 48000
FRAMES = RATE * 3 // 5
FADE = RATE // 50
AMPLITUDE = 3276
DEADLINE = 4.0
REAP_TIMEOUT = 0.2
MODES = ("left", "right", "both")

# Original, rounded two- or three-note phrases, under 0.6 seconds.
PHRASES = {
    "timer": ((0.0, 523.25, 0.24), (0.14, 659.25, 0.30)),
    "focus": ((0.0, 392.00, 0.24), (0.13, 523.25, 0.27), (0.28, 659.25, 0.30)),
    "break": ((0.0, 659.25, 0.23), (0.14, 523.25, 0.30)),
}


def earcon(kind):
    if kind not in PHRASES:
        raise ValueError("invalid completion kind")
    phrase = PHRASES[kind]
    frames = math.ceil(max(start + length for start, _, length in phrase) * RATE)
    data = bytearray(frames * 4)
    oscillators = tuple((start, 2 * math.pi * frequency, length)
                        for start, frequency, length in phrase)
    full_envelope = math.sin(math.pi / 2) ** 2
    pack = struct.Struct("=hh").pack_into
    for frame in range(frames):
        t = frame / RATE
        value = 0.0
        for start, angular, length in oscillators:
            age = t - start
            if not 0 <= age < length:
                continue
            a = min(1.0, age / 0.025, (length - age) / 0.055)
            shape = full_envelope if a == 1.0 else math.sin(a * math.pi / 2) ** 2
            envelope = shape * math.exp(-3.5 * age)
            angle = angular * age
            value += envelope * (0.88 * math.sin(angle) + 0.12 * math.sin(2 * angle))
        sample = round(1500 * value)
        pack(data, frame * 4, sample, sample)
    return data


def earcon_command(serial, kind):
    if kind not in PHRASES:
        raise ValueError("invalid completion kind")
    argv = command(serial, "both")
    at = argv.index("--properties") + 1
    props = json.loads(argv[at])
    props.update({"application.name": "Marshmallow", "media.name": "Timer completion",
                  "media.role": "Notification"})
    argv[at] = json.dumps(props, separators=(",", ":"))
    return argv


def tone(mode):
    if mode not in MODES:
        raise ValueError("invalid channel")
    data = bytearray(FRAMES * 4)
    pack = struct.Struct("=hh").pack_into
    angular = 2 * math.pi * 440
    left, right = mode != "right", mode != "left"
    for i in range(FRAMES):
        if i < FADE:
            envelope = i / FADE
        elif i >= FRAMES - FADE:
            envelope = (FRAMES - 1 - i) / FADE
        else:
            envelope = 1.0
        sample = round(AMPLITUDE * envelope * math.sin(angular * i / RATE))
        pack(data, i * 4, sample if left else 0, sample if right else 0)
    return data


def command(serial, mode):
    if not isinstance(serial, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", serial) or int(serial) >= 2**64:
        raise ValueError("invalid output serial")
    if mode not in MODES:
        raise ValueError("invalid channel")
    props = {"node.dont-fallback": True, "node.dont-reconnect": True, "node.dont-move": True,
             "application.name": "Marshmallow speaker test", "media.name": "Speaker channel check",
             "channelmix.max-volume": 1.0}
    if mode != "both":
        props["channelmix.disable"] = True
        props["stream.dont-remix"] = True
    return ["pw-play", "--target", serial, "--rate", str(RATE), "--channels", "2",
            "--channel-map", "FL,FR", "--format", "s16", "--volume", "1.0",
            "--properties", json.dumps(props, separators=(",", ":")), "-"]


def audio_clock():
    # Count suspended time without trusting the adjustable wall clock.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def wait_playback(process, control_fd, deadline):
    # A Linux pidfd becomes readable on exit without periodic waitpid calls.
    # Keep the original bounded polling path on older/restricted systems.
    try:
        pidfd = os.pidfd_open(process.pid)
    except (AttributeError, OSError):
        pidfd = None
    if pidfd is not None:
        try:
            poller = select.poll()
            poller.register(control_fd, select.POLLIN)
            poller.register(pidfd, select.POLLIN)
            while True:
                remaining = deadline - audio_clock()
                if remaining <= 0:
                    return False
                # Bound idle waits across suspend without reverting to
                # frequent waitpid polling on the pidfd path.
                ready = dict(poller.poll(math.ceil(min(.25, remaining) * 1000)))
                # Cancellation (including EOF) wins even if the player exited.
                if control_fd in ready:
                    return False
                if pidfd in ready:
                    return (bool(ready[pidfd] & select.POLLIN)
                            and process.poll() == 0 and audio_clock() < deadline)
        finally:
            os.close(pidfd)
    while True:
        remaining = deadline - audio_clock()
        if remaining <= 0:
            return False
        if select.select([control_fd], [], [], min(0.05, remaining))[0]:
            return False
        status = process.poll()
        if status is not None:
            return status == 0 and audio_clock() < deadline


def play(argv, data, control_fd, *, timeout=DEADLINE):
    # stdin is a finite anonymous memory file; the helper's stdin is
    # reserved for cancellation/EOF. No writer thread or pipe backpressure.
    parent = os.getpid()
    libc = ctypes.CDLL(None, use_errno=True)

    def parent_death():
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
            os._exit(125)

    deadline = audio_clock() + timeout
    fd = os.memfd_create("mallow-speaker-test", os.MFD_CLOEXEC)
    process = None
    try:
        with os.fdopen(fd, "wb", closefd=False) as memory:
            memory.write(data)
        os.lseek(fd, 0, os.SEEK_SET)
        if select.select([control_fd], [], [], 0)[0] or audio_clock() >= deadline:
            return False
        process = subprocess.Popen(argv, stdin=fd, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, preexec_fn=parent_death,
                                   env={**os.environ, "LC_ALL": "C"})
        return wait_playback(process, control_fd, deadline)
    finally:
        os.close(fd)
        if process is not None and process.poll() is None:
            process.kill()
            # A child blocked in the kernel may not exit promptly even after
            # SIGKILL. Do not let cleanup defeat the playback deadline.
            try:
                process.wait(timeout=REAP_TIMEOUT)
            except subprocess.TimeoutExpired:
                pass  # The one-shot helper exits; parent-death protection remains.


def main(argv):
    def interrupted(*_):
        raise SystemExit(1)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        if len(argv) == 3 and argv[1] == "earcon":
            return 0 if play(earcon_command(argv[0], argv[2]), earcon(argv[2]), sys.stdin.fileno()) else 1
        if len(argv) != 2:
            raise ValueError("serial and channel required")
        serial, mode = argv
        return 0 if play(command(serial, mode), tone(mode), sys.stdin.fileno()) else 1
    except (OSError, ValueError, subprocess.SubprocessError):
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
