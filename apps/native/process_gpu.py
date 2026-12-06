"""Optional bounded NVIDIA query; PCI identity rather than GPU index."""
import os
import re
import selectors
import stat
import subprocess
import time
from pathlib import Path

MAX_OUTPUT = 8192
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
    result, duplicates = {}, set()
    for line in text.splitlines():
        fields = [v.strip() for v in line.split(',')]
        if len(fields) != 4:
            continue
        key = pci_key(fields[0])
        if key is None:
            continue
        if key in result:
            duplicates.add(key)
        busy = _number(fields[1], 100)
        used, total = (_number(v, (2**53-1)//1048576) for v in fields[2:])
        if total is None or total == 0 or used is None or used > total:
            used = total = None
        result[key] = (busy, None if used is None else used*1048576,
                       None if total is None else total*1048576)
    return {k:v for k,v in result.items() if k not in duplicates}


def _run_smi(args):
    """Only the installed system binary, no shell, bounded output and deadline."""
    try:
        info = SMI.stat()
        if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
            return None
        with subprocess.Popen([str(SMI), *args], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              cwd='/', env={'PATH':'/usr/bin:/bin', 'LC_ALL':'C'}) as child:
            deadline = time.monotonic() + 1.5
            output = bytearray()
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(child.stdout, selectors.EVENT_READ)
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not selector.select(remaining):
                            return None
                        data = os.read(child.stdout.fileno(), min(4096, MAX_OUTPUT+1-len(output)))
                        if not data:
                            break
                        output.extend(data)
                        if len(output) > MAX_OUTPUT:
                            return None
                if child.wait(timeout=max(0, deadline-time.monotonic())) != 0:
                    return None
                return output.decode('ascii')
            finally:
                if child.poll() is None:
                    child.kill()
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None


def query_nvidia():
    output = _run_smi(ARGS)
    return parse_nvidia(output) if output is not None else {}
