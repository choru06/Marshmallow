"""Optional bounded NVIDIA query; PCI identity rather than GPU index."""
import os
import re
import selectors
import stat
import subprocess
import threading
import time
from pathlib import Path

MAX_OUTPUT = 8192
REAP_TIMEOUT = 0.2
QUERY_TIMEOUT = 1.5
WAIT_SLICE = 0.25
_smi_gate = threading.Lock()
_stalled_child = None
SMI = Path('/usr/bin/nvidia-smi')
ARGS = ('--query-gpu=pci.bus_id,utilization.gpu,memory.used,memory.total',
        '--format=csv,noheader,nounits')


def pci_key(value):
    match = re.fullmatch(r'([0-9a-fA-F]{4}|[0-9a-fA-F]{8}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\.([0-7])', value)
    if not match or int(match[1], 16) > 65535 or int(match[3], 16) > 31:
        return None
    return f'{int(match[1],16):04x}:{match[2].lower()}:{match[3].lower()}.{match[4]}'


def _number(text, maximum):
    if not re.fullmatch(r'[0-9]{1,12}', text):
        return None
    value = int(text)
    return value if value <= maximum else None


def parse_nvidia(text):
    if len(text) > MAX_OUTPUT:
        return {}
    result, seen = {}, set()
    for line in text.splitlines():
        fields = [v.strip() for v in line.split(',')]
        key = pci_key(fields[0])
        if key is None:
            continue
        # Even a malformed row makes a repeated PCI identity ambiguous.
        if key in seen:
            result.pop(key, None)
            continue
        seen.add(key)
        if len(fields) != 4:
            continue
        busy = _number(fields[1], 100)
        used, total = (_number(v, (2**53-1)//1048576) for v in fields[2:])
        if total is None or total == 0 or used is None or used > total:
            used = total = None
        result[key] = (busy, None if used is None else used*1048576,
                       None if total is None else total*1048576)
    return result


def _query_clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _run_smi(args):
    """Only the installed system binary, no shell, bounded output and deadline."""
    global _stalled_child
    # Optional telemetry must not queue behind a driver stuck in the kernel.
    # Keep one outstanding child per Python process, even after a failed reap.
    if not _smi_gate.acquire(blocking=False):
        return None
    try:
        if _stalled_child is not None:
            if _stalled_child.poll() is None:
                return None
            _stalled_child = None
        info = SMI.stat()
        if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
            return None
        # Charge process launch and time spent suspended to the same budget.
        deadline = _query_clock() + QUERY_TIMEOUT
        child = subprocess.Popen([str(SMI), *args], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 cwd='/', env={'PATH':'/usr/bin:/bin', 'LC_ALL':'C'})
        output = bytearray()
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - _query_clock()
                    if remaining <= 0:
                        return None
                    # Relative waits can keep counting after resume. Limit
                    # each wait so it returns control to the boot-time clock.
                    ready = selector.select(min(WAIT_SLICE, remaining))
                    if _query_clock() >= deadline:
                        return None
                    if not ready:
                        continue
                    data = os.read(child.stdout.fileno(), min(4096, MAX_OUTPUT+1-len(output)))
                    if _query_clock() >= deadline:
                        return None
                    if not data:
                        break
                    output.extend(data)
                    if len(output) > MAX_OUTPUT:
                        return None
            while True:
                remaining = deadline - _query_clock()
                if remaining <= 0:
                    return None
                try:
                    code = child.wait(timeout=min(WAIT_SLICE, remaining))
                except subprocess.TimeoutExpired:
                    continue
                if code != 0:
                    return None
                break
        finally:
            # Popen's context manager calls wait() without a timeout on exit.
            # A SIGKILL may not reap a task in uninterruptible kernel sleep.
            try:
                child.stdout.close()
            finally:
                if child.poll() is None:
                    try:
                        child.kill()
                        child.wait(timeout=REAP_TIMEOUT)
                    except (OSError, subprocess.TimeoutExpired):
                        _stalled_child = child
        text = output.decode('ascii')
        return text if _query_clock() < deadline else None
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None
    finally:
        _smi_gate.release()


def query_nvidia():
    output = _run_smi(ARGS)
    return parse_nvidia(output) if output is not None else {}
