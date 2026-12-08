"""Bounded Linux disk/interface byte rates; never aggregate stacked devices."""
import math
import re
import time
from pathlib import Path

MAX_ROWS = 32
MAX_READ = 256 * 1024
MAX_COUNTER = 2**64 - 1
MAX_RATE = 2**53 - 1


def _counter(token):
    if not re.fullmatch(r'[0-9]{1,20}', token):
        raise ValueError('invalid counter')
    value = int(token)
    if value > MAX_COUNTER:
        raise ValueError('counter range')
    return value


def _name(value):
    return re.fullmatch(r'[A-Za-z0-9_.!+@-]{1,64}', value) is not None


def _parse(text, disk):
    if text is None or len(text) > MAX_READ:
        return None
    rows = {}
    for line in text.splitlines() if disk else text.splitlines()[2:]:
        if not line.strip():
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


class IoSampler:
    def __init__(self):
        self.previous = None

    def __call__(self, root=Path('/proc'), clock=time.monotonic):
        disk = _parse(_read(root / 'diskstats'), True)
        net = _parse(_read(root / 'net/dev'), False)
        stamp = clock()
        old_disk, old_net, old_stamp = self.previous or (None, None, stamp)
        self.previous = disk, net, stamp
        return {'disk': rates(old_disk, disk, stamp - old_stamp),
                'network': rates(old_net, net, stamp - old_stamp)}
