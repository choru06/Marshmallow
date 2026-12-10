# SPDX-License-Identifier: MIT
"""Private single-owner QMP control, without arbitrary commands or reconnect."""
import json
import select
import socket
import tempfile
import time
from pathlib import Path

from .core import CompatError

MAX_MESSAGE = 65536
MAX_EVENTS = 128
WAIT_SLICE_MS = 250
ACTIONS = {"status": "query-status", "pause": "stop", "resume": "cont",
           "shutdown": "system_powerdown", "reset": "system_reset"}


class QMPError(CompatError):
    pass


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise QMPError("QMP 응답에 중복 키가 있습니다.")
        result[key] = value
    return result


def reject_constant(_):
    raise QMPError("QMP 응답에 올바르지 않은 JSON 숫자가 있습니다.")


def checked_status(result):
    if (not isinstance(result, dict) or not isinstance(result.get("status"), str)
            or type(result.get("running")) is not bool):
        raise QMPError("QMP 실행 상태를 확인할 수 없습니다.")
    status = result["status"]
    if status not in ("running", "paused", "shutdown", "prelaunch", "inmigrate",
                      "internal-error", "io-error", "guest-panicked", "suspended",
                      "watchdog", "debug", "save-vm", "restore-vm", "postmigrate",
                      "finish-migrate", "colo"):
        status = "unknown"
    if (status == "running" and not result["running"]) or (status == "paused" and result["running"]):
        raise QMPError("QMP 실행 상태와 실행 플래그가 일치하지 않습니다.")
    return {"status": status, "running": result["running"]}


def open_channel():
    """Connect before unlinking the private Unix listener name."""
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client = None
    try:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        with tempfile.TemporaryDirectory(prefix="mallow-qmp-", dir="/tmp") as directory:
            path = str(Path(directory) / "control")
            listener.bind(path)
            listener.listen(1)
            client.settimeout(2)
            client.connect(path)
        return client, listener
    except BaseException:
        try:
            listener.close()
        finally:
            if client is not None:
                client.close()
        raise


def monitor_options(fd):
    if type(fd) is not int or fd < 3:
        raise QMPError("QMP 제어 FD가 올바르지 않습니다.")
    try:
        with socket.fromfd(fd, socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            if (not isinstance(listener.getsockname(), str)
                    or listener.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_STREAM
                    or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
                raise QMPError("QMP 전용 Unix 수신 소켓이 필요합니다.")
    except OSError as exc:
        raise QMPError("QMP 제어 FD를 확인할 수 없습니다.") from exc
    return ("-chardev", f"socket,id=mallowqmp,fd={fd},server=on,wait=off",
            "-mon", "chardev=mallowqmp,mode=control")


class QMPClient:
    """Serial requests bounded by deadline, message size and event count.

    A failed command may have been applied: close the channel, never retry.
    Only the caller's worker uses action().
    """
    def __init__(self, channel, timeout=3.0, startup_timeout=None):
        self.channel = channel
        self.channel.setblocking(False)
        self.timeout = timeout
        self.startup_timeout = timeout if startup_timeout is None else startup_timeout
        self.closed = False
        self.ready = False
        self.sequence = 0
        self.buffer = bytearray()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.channel.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.channel.close()

    def seconds_left(self, deadline):
        # BOOTTIME includes system suspend; stale actions must not resume.
        remaining = deadline - time.clock_gettime(time.CLOCK_BOOTTIME)
        if remaining <= 0:
            raise QMPError("QMP 응답 시간이 초과되었습니다.")
        return remaining

    def wait_ready(self, event, deadline):
        poller = select.poll()
        poller.register(self.channel, event)
        while True:
            # Relative waits may pause during suspend. Recheck the elapsed
            # deadline before attempting another nonblocking syscall.
            ready = poller.poll(min(WAIT_SLICE_MS, int(self.seconds_left(deadline) * 1000) + 1))
            self.seconds_left(deadline)
            if ready:
                return

    def send_frame(self, frame, deadline):
        view = memoryview(frame)
        while view:
            self.seconds_left(deadline)
            try:
                count = self.channel.send(view)
            except BlockingIOError:
                self.wait_ready(select.POLLOUT, deadline)
                continue
            if not count:
                raise QMPError("QMP 연결이 종료되었습니다.")
            view = view[count:]
        self.seconds_left(deadline)

    def message(self, deadline):
        searched = 0
        while True:
            self.seconds_left(deadline)
            index = self.buffer.find(b"\n", searched)
            if index >= 0:
                if index > MAX_MESSAGE:
                    raise QMPError("QMP 응답 크기가 한도를 초과했습니다.")
                data = self.buffer[:index]
                del self.buffer[:index + 1]
                obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=reject_constant)
                if not isinstance(obj, dict):
                    raise QMPError("QMP 응답 형식이 올바르지 않습니다.")
                self.seconds_left(deadline)
                return obj
            searched = len(self.buffer)
            if searched > MAX_MESSAGE:
                raise QMPError("QMP 응답 크기가 한도를 초과했습니다.")
            try:
                data = self.channel.recv(min(4096, MAX_MESSAGE + 1 - searched))
            except BlockingIOError:
                self.wait_ready(select.POLLIN, deadline)
                continue
            self.seconds_left(deadline)
            if not data:
                raise QMPError("QMP 연결이 종료되었습니다.")
            self.buffer.extend(data)

    def request(self, command, deadline):
        self.sequence += 1
        identity = self.sequence
        self.send_frame(json.dumps({"execute": command, "id": identity},
                                   separators=(",", ":")).encode("ascii") + b"\r\n", deadline)
        for _ in range(MAX_EVENTS + 1):
            response = self.message(deadline)
            if "event" in response:
                if (any(key in response for key in ("id", "return", "error", "QMP"))
                        or not isinstance(response["event"], str) or not response["event"]):
                    raise QMPError("QMP 이벤트 형식이 올바르지 않습니다.")
                continue
            if type(response.get("id")) is not int or response["id"] != identity:
                raise QMPError("QMP 응답 ID가 일치하지 않습니다.")
            if "error" in response or "return" not in response or "QMP" in response:
                raise QMPError("QEMU가 제어 요청을 거절했습니다.")
            value = response["return"]
            # All commands exposed here have object replies (void commands
            # return {}). Ignore future object members, not a wrong type.
            if not isinstance(value, dict):
                raise QMPError("QMP 성공 응답 형식이 올바르지 않습니다. 요청 적용 여부는 알 수 없습니다.")
            return value
        raise QMPError("QMP 이벤트가 응답 한도를 초과했습니다.")

    def action(self, action):
        if not isinstance(action, str) or action not in ACTIONS:
            raise QMPError("허용되지 않은 가상 머신 제어 요청입니다.")
        if self.closed:
            raise QMPError("QMP 제어 연결이 종료되었습니다. 게스트 상태는 알 수 없습니다.")
        try:
            deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + (self.timeout if self.ready else self.startup_timeout)
            if not self.ready:
                greeting = self.message(deadline)
                if (not isinstance(greeting.get("QMP"), dict)
                        or any(key in greeting for key in ("id", "event", "return", "error"))):
                    raise QMPError("QMP 초기 응답을 확인할 수 없습니다.")
                self.request("qmp_capabilities", deadline)
                self.ready = True
            # The cached UI state is not an execution precondition. Requery
            # immediately before each mutation; this is not atomic with QEMU.
            current = checked_status(self.request("query-status", deadline))
            if action == "status":
                return current
            required = "paused" if action == "resume" else "running"
            if current["status"] != required or current["running"] != (required == "running"):
                return dict(current, action_applied=False)
            self.request(ACTIONS[action], deadline)
            if action in ("shutdown", "reset"):
                return {"status": action + "-requested"}
            return checked_status(self.request("query-status", deadline))
        except (OSError, ValueError, RecursionError) as exc:
            self.close()
            if isinstance(exc, QMPError):
                raise
            raise QMPError("QMP 연결 오류 또는 시간 초과: 요청 적용 여부는 알 수 없습니다.") from exc
