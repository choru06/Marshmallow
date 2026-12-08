"""Read-only host resource counters and optional AMDGPU sysfs metrics."""
from concurrent.futures import ThreadPoolExecutor
import os
import re
import time
from .processes import _read_snapshot, combine_process_samples
from .process_gpu import pci_key, query_nvidia
from .process_intel import query_intel
from pathlib import Path

MAX_GPUS = 16
MAX_HISTORY = 60
MAX_VALUE = 2**53 - 1


def _read(path, limit):
    try:
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        return raw.decode('ascii') if len(raw) <= limit else None
    except (OSError, UnicodeError):
        return None


def parse_cpu(text):
    fields = (text or '').split()
    if not 5 <= len(fields) <= 11 or fields[0] != 'cpu':
        return None
    if any(not re.fullmatch(r'[0-9]{1,20}', v) for v in fields[1:]):
        return None
    values = tuple(map(int, fields[1:9]))
    return values + (0,) * (8 - len(values))


def read_cpu(root=Path('/proc')):
    try:
        with (root/'stat').open('rb') as stream:
            line = stream.readline(1025)
        return parse_cpu(line.decode('ascii')) if len(line) <= 1024 else None
    except (OSError, UnicodeError):
        return None


def cpu_usage(before, after):
    if before is None or after is None or len(before) != 8 or len(after) != 8:
        return None
    delta = [b-a for a, b in zip(before, after)]
    total = sum(delta)
    if min(delta) < 0 or total <= 0:
        return None
    return round(100 * (total-delta[3]-delta[4]) / total, 1)


def parse_memory(text):
    values = {}
    for line in (text or '').splitlines():
        key = line.partition(':')[0]
        if key not in ('MemTotal', 'MemAvailable'):
            continue
        match = re.fullmatch(r'(MemTotal|MemAvailable):\s+([0-9]{1,13})\s+kB\s*', line)
        if not match or key in values:
            return None
        values[key] = int(match[2]) * 1024
    total, available = values.get('MemTotal', 0), values.get('MemAvailable', -1)
    if not 0 < total <= MAX_VALUE or not 0 <= available <= total:
        return None
    return {'totalBytes': total, 'usedBytes': total-available,
            'percent': round(100*(total-available)/total, 1)}


def _number(path, limit):
    text = (_read(path, 128) or '').strip()
    if not re.fullmatch(r'[0-9]{1,16}', text):
        return None
    value = int(text)
    return value if value <= limit else None


def _hex(path):
    text = (_read(path, 32) or '').strip().lower()
    return text if re.fullmatch(r'0x[0-9a-f]{4}', text) else ''


def _nvidia_identity(device):
    try:
        resolved = device.resolve(strict=True)
        key = pci_key(resolved.name)
        info = resolved.stat()
        return (key, resolved, info.st_dev, info.st_ino) if key is not None else None
    except (OSError, RuntimeError):
        return None


def read_gpus(root=Path('/sys/class/drm'), *, nvidia=False, intel=False):
    try:
        cards = []
        with os.scandir(root) as entries:
            for i, entry in enumerate(entries):
                if i >= 4096:
                    return {'status': 'limited', 'devices': []}
                if re.fullmatch(r'card[0-9]{1,6}', entry.name):
                    cards.append(entry.name)
    except OSError:
        return {'status': 'unavailable', 'devices': []}
    devices = []
    nvidia_targets = []
    intel_targets = []
    for card in sorted(cards, key=lambda x: int(x[4:]))[:MAX_GPUS]:
        device = root/card/'device'
        vendor, product = _hex(device/'vendor'), _hex(device/'device')
        try:
            driver = Path(os.readlink(device/'driver')).name
        except OSError:
            driver = ''
        busy = used = total = clock = None
        if vendor == '0x1002' and driver == 'amdgpu':
            busy = _number(device/'gpu_busy_percent', 100)
            used = _number(device/'mem_info_vram_used', MAX_VALUE)
            total = _number(device/'mem_info_vram_total', MAX_VALUE)
            if total is None or total == 0 or used is None or used > total:
                used = total = None
        elif vendor == '0x8086' and driver == 'i915':
            clock = _number(root/card/'gt'/'gt0'/'rps_act_freq_mhz', 10000)
            if clock is None:
                clock = _number(root/card/'gt_act_freq_mhz', 10000)
        elif vendor == '0x8086' and driver == 'xe':
            clock = _number(device/'tile0'/'gt0'/'freq0'/'act_freq', 10000)
        row = {'card': card, 'vendor': vendor, 'device': product,
               'clockMHz': clock, 'busyPercent': busy, 'vramUsedBytes': used, 'vramTotalBytes': total}
        if nvidia and vendor == '0x10de' and driver == 'nvidia':
            nvidia_targets.append((row, device, _nvidia_identity(device)))
        if intel and vendor == '0x8086' and driver in ('i915', 'xe') and len(intel_targets) < 4:
            intel_targets.append((row, card, driver))
        devices.append(row)
    def apply_nvidia(observations):
        for row, device, identity in nvidia_targets:
            # Do not attribute a sample to a card that was replaced while
            # the optional readers were running.
            if identity is not None and _nvidia_identity(device) == identity:
                busy, used, total = observations.get(identity[0], (None, None, None))
                row.update(busyPercent=busy, vramUsedBytes=used, vramTotalBytes=total)

    # One bounded NVIDIA query and at most four independent Intel queries.
    # Overlap them only when there is more than one job; the default and
    # single-job paths do not start additional workers.
    jobs = len(intel_targets) + bool(nvidia_targets)
    if jobs > 1:
        with ThreadPoolExecutor(max_workers=jobs, thread_name_prefix='mallow-gpu-detail') as pool:
            nvidia_future = pool.submit(query_nvidia) if nvidia_targets else None
            pending = [(row, pool.submit(query_intel, root, card, driver))
                       for row, card, driver in intel_targets]
            nvidia_rows = nvidia_future.result() if nvidia_future is not None else None
            for row, future in pending:
                row.update(future.result())
                row['intelSampled'] = True
        if nvidia_rows is not None:
            apply_nvidia(nvidia_rows)
    elif nvidia_targets:
        apply_nvidia(query_nvidia())
    elif intel_targets:
        row, card, driver = intel_targets[0]
        row.update(query_intel(root, card, driver))
        row['intelSampled'] = True
    return {'status': 'limited' if len(cards) > MAX_GPUS else 'ok' if devices else 'empty',
            'devices': devices}


def _resource_values(cpu, proc_root=Path('/proc'), drm_root=Path('/sys/class/drm'), *,
                     nvidia=False, intel=False, gpu_future=None):
    return {'cpuPercent': cpu,
            'memory': parse_memory(_read(proc_root/'meminfo', 65536)),
            'gpu': (read_gpus(drm_root, nvidia=nvidia, intel=intel)
                    if gpu_future is None else gpu_future.result())}


def read_resources(before, proc_root=Path('/proc'), drm_root=Path('/sys/class/drm'), *, nvidia=False, intel=False):
    return _resource_values(cpu_usage(before, read_cpu(proc_root)), proc_root, drm_root,
                            nvidia=nvidia, intel=intel)


class ProcessResourceSampler:
    """One worker-owned baseline; refresh only when explicitly requested."""

    def __init__(self):
        self._previous = None

    def __call__(self, *, nvidia=False, intel=False):
        previous, self._previous = self._previous, None
        started = time.monotonic()
        # Leave margin for a slow scan before the existing five-second
        # per-process validity limit. Too early or stale: take a fresh pair.
        if previous is not None and 0.1 <= started - previous[2] <= 4.0:
            return self._finish_sample(*previous, nvidia=nvidia, intel=intel)
        before_stamp = time.monotonic()
        before_cpu = read_cpu()
        before = _read_snapshot(include_cpu=True)
        if nvidia or intel:
            # Explicit GPU telemetry can block for its own sample interval.
            # Overlap it with the fresh CPU pair, keeping the process baseline
            # on this worker. Join the GPU reader even if the CPU read fails.
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-gpu-sample') as pool:
                gpu = pool.submit(read_gpus, nvidia=nvidia, intel=intel)
                time.sleep(0.35)
                return self._finish_sample(before, before_cpu, before_stamp,
                                           nvidia=nvidia, intel=intel, gpu_future=gpu)
        time.sleep(0.35)
        return self._finish_sample(before, before_cpu, before_stamp, nvidia=nvidia, intel=intel)

    def _finish_sample(self, before, before_cpu, before_stamp, **resource_options):
        after_stamp = time.monotonic()
        after_cpu = read_cpu()
        after = _read_snapshot(include_cpu=True)
        result = combine_process_samples(before, after, os.sysconf('SC_CLK_TCK'), include_details=True)
        elapsed = after_stamp - before_stamp
        cpu = cpu_usage(before_cpu, after_cpu) if 0.1 <= elapsed <= 5.0 else None
        result['resources'] = _resource_values(cpu, **resource_options)
        result['resourceStamp'] = time.monotonic()
        # Commit only a completed observation; exceptions invalidate the old
        # baseline. Memory/GPU and process identities always come from now.
        self._previous = after, after_cpu, after_stamp
        return result


def append_history(history, resources, stamp):
    history = list(history)
    if history and stamp <= history[-1]['stamp']:
        history = []
    if history and stamp - history[-1]['stamp'] > 5:
        history.append({'stamp': stamp-0.001, 'cpu': None, 'memory': None})
    history.append({'stamp': stamp, 'cpu': resources.get('cpuPercent'),
                    'memory': (resources.get('memory') or {}).get('percent')})
    return history[-MAX_HISTORY:]
