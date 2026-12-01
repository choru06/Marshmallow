"""Report compositor blur capability changes for the current Wayland display."""

import os
import socket
import struct


UINT = struct.Struct("=I")
HEADER = struct.Struct("=II")
PROTOCOL = b"ext_background_effect_manager_v1\0"


def request(connection, object_id, opcode, payload):
    connection.sendall(HEADER.pack(object_id, ((8 + len(payload)) << 16) | opcode) + payload)


def watch():
    name = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
    path = name if os.path.isabs(name) else os.path.join(os.environ["XDG_RUNTIME_DIR"], name)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(path)
        # wl_display.get_registry creates wl_registry at client object ID 2.
        request(connection, 1, 1, UINT.pack(2))
        buffer = bytearray()
        manager_global = None
        manager_id = None
        next_id = 3
        while chunk := connection.recv(65536):
            buffer.extend(chunk)
            while len(buffer) >= HEADER.size:
                sender, header = HEADER.unpack_from(buffer)
                length, opcode = header >> 16, header & 0xffff
                if length < HEADER.size or length % 4:
                    return
                if len(buffer) < length:
                    break
                payload = buffer[HEADER.size:length]
                del buffer[:length]
                if sender == 2 and opcode == 0:  # wl_registry.global
                    global_name, name_length = HEADER.unpack_from(payload)
                    if payload[8:8 + name_length] != PROTOCOL or manager_id is not None:
                        continue
                    manager_global, manager_id = global_name, next_id
                    next_id += 1
                    interface = PROTOCOL.ljust((len(PROTOCOL) + 3) & ~3, b"\0")
                    args = HEADER.pack(global_name, len(PROTOCOL)) + interface + HEADER.pack(1, manager_id)
                    request(connection, 2, 0, args)  # wl_registry.bind, version 1
                elif sender == 2 and opcode == 1 and UINT.unpack_from(payload)[0] == manager_global:
                    request(connection, manager_id, 0, b"")
                    manager_global = manager_id = None
                    print(0, flush=True)
                elif sender == manager_id and opcode == 0:  # manager.capabilities
                    print(int(bool(UINT.unpack_from(payload)[0] & 1)), flush=True)


if __name__ == "__main__":
    try:
        watch()
    except (KeyError, OSError, ValueError, struct.error):
        pass
    print(0, flush=True)
