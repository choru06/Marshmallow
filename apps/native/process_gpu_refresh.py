"""Join independent read-only resource and selected-process GPU observations."""
from concurrent.futures import ThreadPoolExecutor

from .process_tree import identity_key


def unavailable_detail(target):
    return dict(pid=target['pid'], name=target['name'], status='unavailable', clients=[])


def _submit_optional(pool, reader, target):
    # These are fresh one-worker pools. A failed Thread.start can leave an
    # unowned work item queued by submit; cancel it rather than retrying it.
    try:
        return pool.submit(reader, target)
    except (OSError, RuntimeError):
        pool.shutdown(wait=True, cancel_futures=True)
        return None


def read_process_gpu_detail(target, read_drm, read_nvidia=None):
    """Overlap explicitly requested, independently identity-checked GPU reads."""
    if read_nvidia is None:
        return read_drm(target)
    # DRM fdinfo and NVIDIA pmon use independent read-only interfaces. Keep
    # DRM on the detail worker; join NVIDIA even on a provider failure.
    # The caller still validates the fresh process snapshot.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-nvidia-detail') as pool:
        nvidia = _submit_optional(pool, read_nvidia, target)
        try:
            detail = read_drm(target)
        except (OSError, ValueError, RuntimeError):
            detail = unavailable_detail(target)
        try:
            sample = nvidia.result() if nvidia is not None else None
        except (OSError, ValueError, RuntimeError):
            sample = None
        if sample is None:
            sample = {'status': 'unavailable', 'devices': []}
        return dict(detail, nvidia=sample)


def refresh_with_gpu_detail(reader, target, read_detail):
    # The resource sampler owns a mutable baseline and stays on its existing
    # worker. Only the explicit, independent GPU read gets a temporary worker.
    # Leaving this scope joins it even if the resource read fails or is closed.
    expected = identity_key(target)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-gpu-detail') as pool:
        gpu = _submit_optional(pool, read_detail, target)
        result = reader()
        try:
            detail = gpu.result() if gpu is not None else None
        except (OSError, ValueError, RuntimeError):
            # Optional telemetry must not discard an otherwise valid fresh
            # CPU, memory and process snapshot. Never reuse old GPU counters.
            detail = None
    # The reads can observe different process lifetimes. Do not publish GPU
    # counters for a process absent from or replaced in the new snapshot.
    current = result.get('identities', {}).get(target['pid'])
    if (expected is None or identity_key(current) != expected
            or not isinstance(detail, dict) or type(detail.get('pid')) is not int
            or detail['pid'] != target['pid'] or detail.get('name') != target['name']):
        detail = unavailable_detail(target)
    result['resources'] = dict(result.get('resources', {}), processGpu=detail)
    return result
