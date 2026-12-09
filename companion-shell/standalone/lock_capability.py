#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Report once whether the Marshmallow lock screen can run in this session.

Prints one JSON line: {"sessionLock": bool, "pamService": str}. It only reads
the Wayland registry and checks that a PAM service file exists in /etc/pam.d.
It never locks, authenticates, reads a password or writes anything.
"""
import json
import os
import socket
import stat
import struct
import sys
import time

UINT = struct.Struct("=I")
HEADER = struct.Struct("=II")
PROTOCOL = b"ext_session_lock_manager_v1"
PROBE_TIMEOUT = 2
# A registry is normally tiny. Bound total work independently of wall time.
MAX_MESSAGES = 8192
# A message may be nearly 64 KiB; count bytes independently of message count.
MAX_REGISTRY_BYTES = 2 * 1024 * 1024
PAM_DIRECTORY = "/etc/pam.d"
# Same order as StandaloneLogic.lockPamServices.
PAM_SERVICES = ("swaylock", "login")


def request(connection, object_id, opcode, payload):
    connection.sendall(HEADER.pack(object_id, ((8 + len(payload)) << 16) | opcode) + payload)


def probe_clock():
    # A capability observation must not remain current across suspend.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def remaining_time(deadline):
    remaining = deadline - probe_clock()
    if remaining <= 0:
        raise TimeoutError("Wayland registry probe timed out")
    return remaining


def messages(connection, deadline):
    buffer = bytearray()
    received = 0
    wire_bytes = 0
    while True:
        connection.settimeout(remaining_time(deadline))
        chunk = connection.recv(65536)
        remaining_time(deadline)
        if not chunk:
            break
        buffer.extend(chunk)
        offset = 0
        while len(buffer) - offset >= HEADER.size:
            remaining_time(deadline)
            sender, header = HEADER.unpack_from(buffer, offset)
            length, opcode = header >> 16, header & 0xffff
            if not sender or length < HEADER.size or length % 4:
                raise ValueError("Malformed Wayland message")
            # Check the declared frame length before waiting for its body.
            # Count only frames before sync, not unrelated bytes read ahead.
            if wire_bytes + length > MAX_REGISTRY_BYTES:
                raise ValueError("Wayland registry byte limit exceeded")
            if len(buffer) - offset < length:
                break
            received += 1
            if received > MAX_MESSAGES:
                raise ValueError("Wayland registry message limit exceeded")
            wire_bytes += length
            payload = bytes(buffer[offset + HEADER.size:offset + length])
            offset += length
            yield sender, opcode, payload
        if offset:
            del buffer[:offset]
    raise ValueError("Wayland connection closed before the registry was complete")


def registry_global(payload):
    if len(payload) < HEADER.size:
        raise ValueError("Malformed registry global")
    name, length = HEADER.unpack_from(payload)
    version_offset = 8 + ((length + 3) & ~3)
    if (length < 2 or len(payload) != version_offset + UINT.size
            or payload[8 + length - 1] != 0 or UINT.unpack_from(payload, version_offset)[0] == 0):
        raise ValueError("Malformed registry global")
    interface = bytes(payload[8:8 + length - 1])
    if b"\0" in interface:
        raise ValueError("Malformed registry interface")
    return name, interface


def session_lock_advertised(connection, *, deadline=None):
    """True only if a lock manager is still advertised when sync completes."""
    if deadline is None:
        deadline = probe_clock() + PROBE_TIMEOUT
    connection.settimeout(remaining_time(deadline))
    request(connection, 1, 1, UINT.pack(2))  # wl_display.get_registry -> 2
    connection.settimeout(remaining_time(deadline))
    request(connection, 1, 0, UINT.pack(3))  # wl_display.sync -> callback 3
    # Registry names are unique among currently advertised globals. A
    # duplicate announcement without a removal is contradictory. Track all
    # active names, not only lock managers, so stale support cannot survive.
    active = {}
    for sender, opcode, payload in messages(connection, deadline):
        if sender == 1 and opcode == 0:  # wl_display.error
            raise ValueError("Wayland protocol error")
        if sender == 2 and opcode == 0:  # wl_registry.global
            name, interface = registry_global(payload)
            if name in active:
                raise ValueError("Duplicate registry global")
            active[name] = interface == PROTOCOL
        elif sender == 2 and opcode == 1:  # wl_registry.global_remove
            if len(payload) != UINT.size:
                raise ValueError("Malformed registry removal")
            active.pop(UINT.unpack(payload)[0], None)
        elif sender == 1 and opcode == 1:  # wl_display.delete_id
            if len(payload) != UINT.size:
                raise ValueError("Malformed display deletion")
            # Neither registry nor callback has been destroyed by this client.
            raise ValueError("Unexpected display deletion before sync")
        elif sender == 3 and opcode == 0:  # wl_callback.done: every global was sent
            if len(payload) != UINT.size:
                raise ValueError("Malformed sync callback")
            remaining_time(deadline)
            return any(active.values())
        else:
            raise ValueError("Unexpected Wayland event before sync")
    return False


def wayland_session_lock():
    name = os.environ.get("WAYLAND_DISPLAY", "")
    if not name:
        return False
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    path = name if os.path.isabs(name) else os.path.join(runtime, name)
    if not os.path.isabs(path):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            deadline = probe_clock() + PROBE_TIMEOUT
            connection.settimeout(remaining_time(deadline))
            connection.connect(path)
            return session_lock_advertised(connection, deadline=deadline)
    except (OSError, ValueError, struct.error):
        return False


def pam_service(directory=PAM_DIRECTORY):
    for service in PAM_SERVICES:
        path = os.path.join(directory, service)
        try:
            info = os.stat(path)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode) and os.access(path, os.R_OK):
            return service
    return ""


def main():
    # KWin keeps its own screen locker; the native lock is not offered there.
    kwin = os.environ.get("MARSHMALLOW_COMPOSITOR") == "kwin"
    report = {"sessionLock": not kwin and wayland_session_lock(), "pamService": pam_service()}
    print(json.dumps(report), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
