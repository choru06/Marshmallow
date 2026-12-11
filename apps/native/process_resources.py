"""Read-only host resource counters and optional AMDGPU sysfs metrics."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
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


def _parse_cpu_fields(fields):
    # Linux counters are ASCII decimal, including leading zeroes. Check all
    # fields (even guest counters) before excluding guest time from the result.
    if not 5 <= len(fields) <= 11:
        return None
    if any(len(v) > 20 or not v.isascii() or not v.isdecimal() for v in fields[1:]):
        return None
    values = tuple(map(int, fields[1:9]))
    return values + (0,) * (8 - len(values))


def parse_cpu(text):
    fields = (text or '').split()
    return _parse_cpu_fields(fields) if fields and fields[0] == 'cpu' else None


def read_cpu(root=Path('/proc')):
    try:
        with (root/'stat').open('rb') as stream:
            line = stream.readline(1025)
        return parse_cpu(line.decode('ascii')) if len(line) <= 1024 else None
    except (OSError, UnicodeError):
        return None


def read_cpu_rows(root=Path('/proc')):
    result = {}
    # /proc/stat puts CPU counters before IRQ and scheduler counters. Those
    # unrelated lines can be very large, especially on many-device hosts.
    try:
        with (root/'stat').open('rb') as stream:
            while len(result) < 257:
                raw = stream.readline(1025)
                first = raw.split(None, 1)
                if not first or not re.fullmatch(rb'cpu(?:[0-9]{1,6})?', first[0]):
                    break
                if len(raw) > 1024:
                    return {}
                fields = raw.decode('ascii').split()
                key = fields[0]
                values = _parse_cpu_fields(fields)
                if key in result or values is None:
                    return {}
                result[key] = values
    except (OSError, UnicodeError):
        return {}
    return result


def cpu_core_usage(before, after):
    before = before or {}
    return [{'name': key, 'percent': cpu_usage(before.get(key), after[key])}
            for key in sorted((k for k in after if k != 'cpu'), key=lambda k:int(k[3:]))]


def parse_swap(text):
    values = {}
    for line in (text or '').splitlines():
        key = line.partition(':')[0]
        if key not in ('SwapTotal', 'SwapFree'):
            continue
        match = re.fullmatch(r'(SwapTotal|SwapFree):\s+([0-9]{1,13})\s+kB\s*', line)
        if not match or key in values:
            return None
        values[key] = int(match[2])*1024
    total, free = values.get('SwapTotal', -1), values.get('SwapFree', -1)
    if not 0 <= free <= total <= MAX_VALUE:
        return None
    return {'totalBytes':total, 'usedBytes':total-free,
            'percent':round(100*(total-free)/total, 1) if total else None}


def parse_load(text):
    fields = (text or '').split()
    if len(fields) < 3:
        return None
    if any(not re.fullmatch(r'[0-9]{1,8}\.[0-9]{2}', s) for s in fields[:3]):
        return None
    return [float(s) for s in fields[:3]]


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


def _nvidia_identity(device, product):
    try:
        resolved = device.resolve(strict=True)
        key = pci_key(resolved.name)
        if key is None or Path(os.readlink(resolved/'driver')).name != 'nvidia':
            return None
        if _hex(resolved/'vendor') != '0x10de' or _hex(resolved/'device') != product:
            return None
        info = resolved.stat()
        return key, resolved, info.st_dev, info.st_ino
    except (OSError, RuntimeError):
        return None


def _intel_identity(device, product, driver):
    try:
        resolved = device.resolve(strict=True)
        if (Path(os.readlink(resolved/'driver')).name != driver
                or _hex(resolved/'vendor') != '0x8086' or _hex(resolved/'device') != product):
            return None
        info = resolved.stat()
        return resolved, info.st_dev, info.st_ino
    except (OSError, RuntimeError):
        return None


def _optional_gpu_read(reader, *args):
    try:
        return reader(*args)
    except (OSError, ValueError, RuntimeError):
        # A failed optional reader must not erase other devices' observations.
        return None


def _submit_gpu_read(pool, reader, *args):
    # submit() can enqueue work before failing to start another thread.
    # Existing workers must not run that unowned provider invocation.
    gate = Event()
    accepted = False

    def observe():
        gate.wait()
        if accepted:
            return _optional_gpu_read(reader, *args)

    try:
        future = pool.submit(observe)
    except (OSError, RuntimeError):
        return None
    else:
        accepted = True
        return future
    finally:
        gate.set()


def _gpu_inventory_stamp(card):
    # The clock may be under the DRM card rather than its PCI device. Both
    # identities, including the driver link, must survive the observation.
    try:
        card_info = card.stat()
        device_info = (card/'device').stat()
        driver_info = (card/'device'/'driver').lstat()
    except OSError:
        return None
    return (card_info.st_dev, card_info.st_ino, device_info.st_dev, device_info.st_ino,
            driver_info.st_dev, driver_info.st_ino, driver_info.st_ctime_ns)


def _gpu_inventory_current(card, stamp, vendor, product, driver):
    if stamp is None:
        return False
    device = card/'device'
    try:
        return (_hex(device/'vendor') == vendor and _hex(device/'device') == product
                and Path(os.readlink(device/'driver')).name == driver
                and _gpu_inventory_stamp(card) == stamp)
    except OSError:
        return False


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
    inventory = []
    for card in sorted(cards, key=lambda x: int(x[4:]))[:MAX_GPUS]:
        card_path = root/card
        stamp = _gpu_inventory_stamp(card_path)
        device = card_path/'device'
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
            nvidia_targets.append((row, device, _nvidia_identity(device, product)))
        if intel and vendor == '0x8086' and driver in ('i915', 'xe') and len(intel_targets) < 4:
            intel_targets.append((row, card, driver, _intel_identity(device, product, driver)))
        devices.append(row)
        inventory.append((row, card_path, stamp, vendor, product, driver))
    def apply_nvidia(observations):
        for row, device, identity in nvidia_targets:
            # A replacement or driver rebind invalidates the observation.
            if identity is not None and _nvidia_identity(device, row['device']) == identity:
                busy, used, total = observations.get(identity[0], (None, None, None))
                row.update(busyPercent=busy, vramUsedBytes=used, vramTotalBytes=total)

    def apply_intel(target, observation):
        row, card, driver, identity = target
        # The inventory and the optional reader are separate observations.
        # A reused card name or driver rebind cannot inherit stale metrics.
        if (observation is not None and identity is not None
                and _intel_identity(root/card/'device', row['device'], driver) == identity):
            row.update(observation)
            row['intelSampled'] = True

    # One bounded NVIDIA query and at most four independent Intel queries.
    # Overlap them only when there is more than one job; the default and
    # single-job paths do not start additional workers.
    jobs = len(intel_targets) + bool(nvidia_targets)
    if jobs > 1:
        with ThreadPoolExecutor(max_workers=jobs, thread_name_prefix='mallow-gpu-detail') as pool:
            nvidia_future = _submit_gpu_read(pool, query_nvidia) if nvidia_targets else None
            pending = []
            # Stop starting more workers on resource exhaustion. Join every
            # accepted job and retain direct metrics for unsampled devices.
            if not nvidia_targets or nvidia_future is not None:
                for target in intel_targets:
                    future = _submit_gpu_read(pool, query_intel, root, target[1], target[2])
                    if future is None:
                        break
                    pending.append((target, future))
            nvidia_rows = nvidia_future.result() if nvidia_future is not None else None
            intel_rows = [(target, future.result()) for target, future in pending]
        # Apply all observations after all readers have finished, so a slow
        # sibling cannot defer publication of an already retired device.
        if nvidia_rows is not None:
            apply_nvidia(nvidia_rows)
        for target, observation in intel_rows:
            apply_intel(target, observation)
    elif nvidia_targets:
        observations = _optional_gpu_read(query_nvidia)
        if observations is not None:
            apply_nvidia(observations)
    elif intel_targets:
        target = intel_targets[0]
        apply_intel(target, _optional_gpu_read(query_intel, root, target[1], target[2]))
    # Direct sysfs metrics can also outlive a card replacement, including
    # while another card's optional reader is running. Retire all metrics
    # from that row, without dropping stable siblings or inventing zeroes.
    for row, card_path, stamp, vendor, product, driver in inventory:
        if (row.get('intelSampled') or any(row[key] is not None for key in
                ('clockMHz', 'busyPercent', 'vramUsedBytes', 'vramTotalBytes'))):
            if not _gpu_inventory_current(card_path, stamp, vendor, product, driver):
                row.clear()
                row.update(card=card_path.name, vendor=vendor, device=product,
                           clockMHz=None, busyPercent=None, vramUsedBytes=None, vramTotalBytes=None)
    return {'status': 'limited' if len(cards) > MAX_GPUS else 'ok' if devices else 'empty',
            'devices': devices}


def _resource_values(cpu, proc_root=Path('/proc'), drm_root=Path('/sys/class/drm'), *,
                     nvidia=False, intel=False, gpu_future=None):
    memory_text = _read(proc_root/'meminfo', 65536)
    memory = parse_memory(memory_text)
    swap = parse_swap(memory_text)
    load = parse_load(_read(proc_root/'loadavg', 1024))
    try:
        gpu = (read_gpus(drm_root, nvidia=nvidia, intel=intel)
               if gpu_future is None else gpu_future.result())
    except (OSError, ValueError, RuntimeError):
        # Optional GPU telemetry must not discard fresh CPU and RAM observations.
        gpu = {'status': 'unavailable', 'devices': []}
    return {'cpuPercent': cpu, 'memory': memory, 'swap': swap, 'load': load, 'gpu': gpu}


def read_resources(before, proc_root=Path('/proc'), drm_root=Path('/sys/class/drm'), *, nvidia=False, intel=False):
    return _resource_values(cpu_usage(before, read_cpu(proc_root)), proc_root, drm_root,
                            nvidia=nvidia, intel=intel)


def resource_clock():
    """Use elapsed boot time so a suspended machine cannot retain stale baselines."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class ProcessResourceSampler:
    """One worker-owned baseline; refresh only when explicitly requested."""

    def __init__(self):
        self._previous = None

    def __call__(self, *, nvidia=False, intel=False):
        previous, self._previous = self._previous, None
        started = resource_clock()
        # Leave margin for a slow scan before the existing five-second
        # per-process validity limit. Too early or stale: take a fresh pair.
        reuse = previous is not None and 0.1 <= started - previous[2] <= 4.0
        baseline = previous if reuse else None
        if nvidia or intel:
            # Start the independent GPU query before either CPU scan, not
            # after the initial scan. Keep the CPU baseline on this worker
            # and join the GPU reader even if the first observation fails.
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-gpu-sample') as pool:
                try:
                    gpu = pool.submit(read_gpus, nvidia=nvidia, intel=intel)
                except (OSError, RuntimeError):
                    # Cancel any queued but unowned job. Continue with cheap
                    # direct sysfs inventory, not synchronous vendor queries.
                    pool.shutdown(wait=True, cancel_futures=True)
                    return self._sample(baseline, nvidia=False, intel=False)
                return self._sample(baseline, nvidia=nvidia, intel=intel, gpu_future=gpu)
        return self._sample(baseline, nvidia=nvidia, intel=intel)

    def _sample(self, baseline, **resource_options):
        if baseline is not None:
            before, before_cpu, before_stamp = baseline
        else:
            before_stamp = resource_clock()
            before_cpu = read_cpu_rows()
            if not 0 <= resource_clock() - before_stamp <= 5.0:
                before_cpu = {}
            before = _read_snapshot(include_cpu=True)
            time.sleep(0.35)
        return self._finish_sample(before, before_cpu, before_stamp, **resource_options)

    def _finish_sample(self, before, before_cpu, before_stamp, **resource_options):
        after_stamp = resource_clock()
        after_cpu = read_cpu_rows()
        after_end = resource_clock()
        current_valid = 0 <= after_end - after_stamp <= 5.0
        after = _read_snapshot(include_cpu=True)
        result = combine_process_samples(before, after, os.sysconf('SC_CLK_TCK'), include_details=True)
        elapsed = after_stamp - before_stamp
        # Bound the entire CPU counter observation, not just the interval
        # between read starts. Retain core names even when rates are unknown.
        valid = current_valid and 0.1 <= elapsed and after_end - before_stamp <= 5.0
        cpu = cpu_usage(before_cpu.get('cpu'), after_cpu.get('cpu')) if valid else None
        result['resources'] = _resource_values(cpu, **resource_options)
        result['resources']['cores'] = cpu_core_usage(before_cpu if valid else {}, after_cpu)
        result['resourceStamp'] = resource_clock()
        # Commit only a completed observation; exceptions invalidate the old
        # baseline. Memory/GPU and process identities always come from now.
        self._previous = after, after_cpu if current_valid else {}, after_stamp
        return result


def append_history(history, resources, stamp):
    history = list(history)
    if history and stamp <= history[-1]['stamp']:
        history = []
    if history and stamp - history[-1]['stamp'] > 5:
        history.append({'stamp': stamp-0.001, 'cpu': None, 'memory': None})
    history.append({'stamp': stamp, 'cpu': resources.get('cpuPercent'),
                    'memory': (resources.get('memory') or {}).get('percent'),
                    'io': resources.get('io', {})})
    return history[-MAX_HISTORY:]
