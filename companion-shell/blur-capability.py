"""Report compositor blur capability changes for the current Wayland display."""

import os
import socket
import struct


UINT = struct.Struct("=I")
HEADER = struct.Struct("=II")
PROTOCOL = b"ext_background_effect_manager_v1\0"


def request(connection, object_id, opcode, payload):
    connection.sendall(HEADER.pack(object_id, ((8 + len(payload)) << 16) | opcode) + payload)


def registry_global(payload):
    """Decode the padded Wayland string and the advertised protocol version."""
    name, length = HEADER.unpack_from(payload)
    end = 8 + ((length + 3) & ~3)
    if not length or len(payload) != end + UINT.size or payload[8 + length - 1] != 0:
        raise ValueError("Malformed registry global")
    return name, bytes(payload[8:8 + length]), UINT.unpack_from(payload, end)[0]


def events(connection):
    """Yield complete messages, independent of socket read boundaries."""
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
    if buffer:
        raise ValueError("Truncated Wayland message")


def watch_connection(connection, emit):
    # Start unavailable, and never retain stale blur after an error/disconnect.
    available = None

    def report(value):
        nonlocal available
        if value != available:
            available = value
            emit(int(value))

    globals_seen = {}
    manager_global = manager_id = None
    next_id = 3

    def bind_next():
        nonlocal manager_global, manager_id, next_id
        if manager_id is not None or not globals_seen:
            return
        manager_global = next(iter(globals_seen))
        manager_id = next_id
        next_id += 1
        interface = PROTOCOL.ljust((len(PROTOCOL) + 3) & ~3, b"\0")
        args = HEADER.pack(manager_global, len(PROTOCOL)) + interface + HEADER.pack(1, manager_id)
        request(connection, 2, 0, args)  # wl_registry.bind, version 1

    report(False)
    try:
        request(connection, 1, 1, UINT.pack(2))  # wl_display.get_registry
        for sender, opcode, payload in events(connection):
            if sender == 1 and opcode == 0:  # wl_display.error is fatal
                break
            if sender == 2 and opcode == 0:  # wl_registry.global
                name, interface, version = registry_global(payload)
                if interface == PROTOCOL and version >= 1:
                    globals_seen[name] = version
                    bind_next()
            elif sender == 2 and opcode == 1:  # wl_registry.global_remove
                if len(payload) != UINT.size:
                    raise ValueError("Malformed global removal")
                name = UINT.unpack(payload)[0]
                globals_seen.pop(name, None)
                if name == manager_global:
                    report(False)
                    # Removed globals leave their bound objects alive until destroyed.
                    request(connection, manager_id, 0, b"")
                    manager_global = manager_id = None
                    bind_next()
            elif sender == manager_id and opcode == 0:  # manager.capabilities
                if len(payload) != UINT.size:
                    raise ValueError("Malformed blur capabilities")
                report(bool(UINT.unpack(payload)[0] & 1))
    finally:
        report(False)


def watch():
    name = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
    path = name if os.path.isabs(name) else os.path.join(os.environ["XDG_RUNTIME_DIR"], name)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(path)
        watch_connection(connection, lambda value: print(value, flush=True))


if __name__ == "__main__":
    try:
        watch()
    except (KeyError, OSError, ValueError, struct.error):
        # stdout is a simple boolean stream; the consumer also clears on exit.
        print(0, flush=True)
