"""Bounded Linux disk/interface byte rates; never aggregate stacked devices."""
import math
import re
import time
from pathlib import Path

MAX_ROWS = 32
MAX_READ = 256 * 1024
MAX_COUNTER = 2**64 - 1
MAX_RATE = 2**53 - 1
_DEVICE_NAME = re.compile(r'[A-Za-z0-9_.!+@-]{1,64}')


def _counter(token):
    # isdecimal alone accepts non-ASCII digits; preserve the kernel grammar.
    if not (1 <= len(token) <= 20 and token.isascii() and token.isdecimal()):
        raise ValueError('invalid counter')
    value = int(token)
    if value > MAX_COUNTER:
        raise ValueError('counter range')
    return value


def _name(value):
    return _DEVICE_NAME.fullmatch(value) is not None


def _parse(text, disk):
    if text is None or len(text) > MAX_READ:
        return None
    lines = text.splitlines()
    if not disk:
        # A truncated stream can start with data rows instead of headers.
        headers = [tuple(' '.join(part.split()) for part in line.split('|'))
                   for line in lines[:2]]
        if headers != [
                ('Inter-', 'Receive', 'Transmit'),
                ('face', 'bytes packets errs drop fifo frame compressed multicast',
                 'bytes packets errs drop fifo colls carrier compressed')]:
            return None
        lines = lines[2:]
    rows = {}
    for line in lines:
        if not line or line.isspace():
            continue
        try:
            if disk:
                fields = line.split()
                if len(fields) < 14 or not _name(fields[2]):
                    raise ValueError('invalid disk row')
                name = fields[2]
                key = f'{_counter(fields[0])}:{_counter(fields[1])}:{name}'
                values = (_counter(fields[5]) * 512, _counter(fields[9]) * 512)
            else:
                name, sep, payload = line.rpartition(':')
                name = name.strip()
                fields = payload.split()
                if not sep or not _name(name) or len(fields) != 16:
                    raise ValueError('invalid network row')
                key = name
                values = (_counter(fields[0]), _counter(fields[8]))
            if key in rows:
                return None
            rows[key] = (name, *values)
        except ValueError:
            return None
    return rows


def _read(path):
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_READ + 1)
        return raw.decode('ascii') if len(raw) <= MAX_READ else None
    except (OSError, UnicodeError):
        return None


def rates(before, after, elapsed):
    if after is None:
        return {'status': 'unavailable', 'devices': []}
    valid = before is not None and math.isfinite(elapsed) and 0.1 <= elapsed <= 5
    devices = []
    for key in sorted(after)[:MAX_ROWS]:
        name, a, b = after[key]
        first = second = None
        if valid and key in before:
            old = before[key]
            delta = (a - old[1], b - old[2])
            if min(delta) >= 0 and max(delta) / elapsed <= MAX_RATE:
                first, second = (round(value / elapsed, 1) for value in delta)
        devices.append({'id': key, 'name': name, 'first': first, 'second': second})
    return {'status': 'limited' if len(after) > MAX_ROWS else 'ok', 'devices': devices}


def _observation_clock():
    # Expire rate baselines across long suspend gaps, independent of wall time.
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return float('nan')


class IoSampler:
    def __init__(self):
        self.previous = None

    def __call__(self, root=Path('/proc'), clock=None):
        clock = _observation_clock if clock is None else clock
        disk_text = _read(root / 'diskstats')
        disk_stamp = clock()
        net_text = _read(root / 'net/dev')
        net_stamp = clock()
        disk = _parse(disk_text, True)
        net = _parse(net_text, False)
        old_disk, old_net, old_disk_stamp, old_net_stamp = self.previous or (
            None, None, disk_stamp, net_stamp)
        self.previous = disk, net, disk_stamp, net_stamp
        return {'disk': rates(old_disk, disk, disk_stamp - old_disk_stamp),
                'network': rates(old_net, net, net_stamp - old_net_stamp)}
