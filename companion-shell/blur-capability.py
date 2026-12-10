"""Report compositor blur capability changes for the current Wayland display."""

import os
import socket
import struct
import sys
import time


UINT = struct.Struct("=I")
HEADER = struct.Struct("=II")
PROTOCOL = b"ext_background_effect_manager_v1\0"
HANDSHAKE_TIMEOUT = 2
HANDSHAKE_WAIT_SLICE = 0.25
MAX_GLOBALS = 8192
FIRST_MANAGER_ID = 4
MAX_MANAGER_OBJECTS = 64


def request(connection, object_id, opcode, payload):
    connection.sendall(HEADER.pack(object_id, ((8 + len(payload)) << 16) | opcode) + payload)


def registry_global(payload):
    """Decode the padded Wayland string and the advertised protocol version."""
    name, length = HEADER.unpack_from(payload)
    end = 8 + ((length + 3) & ~3)
    if not length or len(payload) != end + UINT.size or payload[8 + length - 1] != 0:
        raise ValueError("Malformed registry global")
    interface = bytes(payload[8:8 + length])
    if b"\0" in interface[:-1]:
        raise ValueError("Embedded NUL in registry interface")
    return name, interface, UINT.unpack_from(payload, end)[0]


def handshake_clock():
    # Linux elapsed time includes suspend; never extend a pending handshake.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def remaining(deadline):
    if deadline is None:
        return None
    left = deadline - handshake_clock()
    if left <= 0:
        raise TimeoutError("Wayland handshake timed out")
    return left


def events(connection, deadline):
    """Yield complete messages, independent of socket read boundaries."""
    buffer = bytearray()
    while True:
        budget = remaining(deadline())
        # Relative socket waits pause during suspend. Only a pending handshake
        # needs short waits; a settled connection remains entirely event-driven.
        connection.settimeout(None if budget is None else min(HANDSHAKE_WAIT_SLICE, budget))
        try:
            chunk = connection.recv(65536)
        except TimeoutError:
            if budget is None:
                raise
            continue  # Recheck the elapsed deadline before another wait.
        remaining(deadline())
        if not chunk:
            break
        buffer.extend(chunk)
        while len(buffer) >= HEADER.size:
            remaining(deadline())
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
    managers = {}
    manager_global = manager_id = None
    next_id = FIRST_MANAGER_ID
    retired_ids = set()
    free_ids = []
    sync_deleted = False
    registry_deadline = handshake_clock() + HANDSHAKE_TIMEOUT
    capability_deadline = None

    def deadline():
        pending = [value for value in (registry_deadline, capability_deadline) if value is not None]
        return min(pending) if pending else None

    def send(object_id, opcode, payload):
        budget = remaining(deadline())
        connection.settimeout(HANDSHAKE_TIMEOUT if budget is None else budget)
        request(connection, object_id, opcode, payload)
        remaining(deadline())

    def bind_next():
        nonlocal manager_global, manager_id, next_id, capability_deadline
        if manager_id is not None or not managers:
            return
        manager_global = next(iter(managers))
        # Never reuse a client ID before the server acknowledges its deletion.
        if free_ids:
            manager_id = free_ids.pop()
        else:
            if next_id >= FIRST_MANAGER_ID + MAX_MANAGER_OBJECTS:
                raise ValueError("Too many outstanding blur manager objects")
            manager_id = next_id
            next_id += 1
        interface = PROTOCOL.ljust((len(PROTOCOL) + 3) & ~3, b"\0")
        args = HEADER.pack(manager_global, len(PROTOCOL)) + interface + HEADER.pack(1, manager_id)
        capability_deadline = handshake_clock() + HANDSHAKE_TIMEOUT
        send(2, 0, args)  # wl_registry.bind, version 1

    report(False)
    try:
        send(1, 1, UINT.pack(2))  # wl_display.get_registry
        send(1, 0, UINT.pack(3))  # wl_display.sync
        for sender, opcode, payload in events(connection, deadline):
            if sender == 1:
                if opcode == 0:  # wl_display.error is fatal
                    break
                if opcode != 1 or len(payload) != UINT.size:
                    raise ValueError("Malformed display event")
                object_id = UINT.unpack(payload)[0]  # wl_display.delete_id
                if object_id == 3 and registry_deadline is None and not sync_deleted:
                    sync_deleted = True
                elif object_id in retired_ids:
                    retired_ids.remove(object_id)
                    free_ids.append(object_id)
                else:
                    raise ValueError("Unexpected object deletion")
                continue
            if sender == 3 and opcode == 0:  # wl_callback.done
                if registry_deadline is None or len(payload) != UINT.size:
                    raise ValueError("Malformed registry sync")
                remaining(deadline())
                registry_deadline = None
            elif sender == 2 and opcode == 0:  # wl_registry.global
                name, interface, version = registry_global(payload)
                if name in globals_seen or len(globals_seen) >= MAX_GLOBALS or not version:
                    raise ValueError("Invalid or oversized Wayland registry")
                globals_seen[name] = True
                if interface == PROTOCOL:
                    managers[name] = True
                    bind_next()
            elif sender == 2 and opcode == 1:  # wl_registry.global_remove
                if len(payload) != UINT.size:
                    raise ValueError("Malformed global removal")
                name = UINT.unpack(payload)[0]
                globals_seen.pop(name, None)
                managers.pop(name, None)
                if name == manager_global:
                    report(False)
                    # Removed globals leave their bound objects alive until destroyed.
                    send(manager_id, 0, b"")
                    retired_ids.add(manager_id)
                    manager_global = manager_id = None
                    capability_deadline = None
                    bind_next()
            elif sender == manager_id:  # manager.capabilities
                if opcode != 0 or len(payload) != UINT.size:
                    raise ValueError("Malformed blur capabilities")
                value = bool(UINT.unpack(payload)[0] & 1)
                remaining(deadline())
                capability_deadline = None
                report(value)
            elif sender not in retired_ids:
                raise ValueError("Unexpected Wayland object or opcode")
            # In-flight events of retired managers have no current authority.
    finally:
        report(False)


def watch():
    name = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
    path = name if os.path.isabs(name) else os.path.join(os.environ["XDG_RUNTIME_DIR"], name)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(HANDSHAKE_TIMEOUT)
        connection.connect(path)
        watch_connection(connection, lambda value: print(value, flush=True))


if __name__ == "__main__":
    try:
        try:
            watch()
        except BrokenPipeError:
            raise
        except (KeyError, OSError, ValueError, struct.error):
            # stdout is a simple boolean stream; the consumer also clears on exit.
            print(0, flush=True)
    except BrokenPipeError:
        # The shell stopped consuming. Avoid both another write and the Python
        # shutdown flush retrying the broken descriptor.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
