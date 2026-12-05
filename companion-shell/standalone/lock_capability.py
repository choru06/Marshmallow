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

UINT = struct.Struct("=I")
HEADER = struct.Struct("=II")
PROTOCOL = b"ext_session_lock_manager_v1"
PAM_DIRECTORY = "/etc/pam.d"
# Same order as StandaloneLogic.lockPamServices.
PAM_SERVICES = ("swaylock", "login")


def request(connection, object_id, opcode, payload):
    connection.sendall(HEADER.pack(object_id, ((8 + len(payload)) << 16) | opcode) + payload)


def messages(connection):
    buffer = bytearray()
    while chunk := connection.recv(65536):
        buffer.extend(chunk)
        while len(buffer) >= HEADER.size:
            sender, header = HEADER.unpack_from(buffer)
            length, opcode = header >> 16, header & 0xffff
            if not sender or length < HEADER.size or length % 4:
                raise ValueError("Malformed Wayland message")
            if len(buffer) < length:
                break
            payload = bytes(buffer[HEADER.size:length])
            del buffer[:length]
            yield sender, opcode, payload
    raise ValueError("Wayland connection closed before the registry was complete")


def interface_name(payload):
    _name, length = HEADER.unpack_from(payload)
    if not length or len(payload) < 8 + length or payload[8 + length - 1] != 0:
        raise ValueError("Malformed registry global")
    return bytes(payload[8:8 + length - 1])


def session_lock_advertised(connection):
    """True when the registry lists ext_session_lock_manager_v1 before sync completes."""
    request(connection, 1, 1, UINT.pack(2))  # wl_display.get_registry -> 2
    request(connection, 1, 0, UINT.pack(3))  # wl_display.sync -> callback 3
    found = False
    for sender, opcode, payload in messages(connection):
        if sender == 1 and opcode == 0:  # wl_display.error
            raise ValueError("Wayland protocol error")
        if sender == 2 and opcode == 0 and interface_name(payload) == PROTOCOL:
            found = True
        elif sender == 3 and opcode == 0:  # wl_callback.done: every global was sent
            return found
    return found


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
            connection.settimeout(2)
            connection.connect(path)
            return session_lock_advertised(connection)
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
