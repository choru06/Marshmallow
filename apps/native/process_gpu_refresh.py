"""Join independent read-only resource and selected-process GPU observations."""
from concurrent.futures import ThreadPoolExecutor

from .process_tree import identity_key


def read_process_gpu_detail(target, read_drm, read_nvidia=None):
    """Overlap explicitly requested, independently identity-checked GPU reads."""
    if read_nvidia is None:
        return read_drm(target)
    # DRM fdinfo and NVIDIA pmon use independent read-only interfaces. Keep
    # DRM on the detail worker; join NVIDIA before returning or propagating
    # an error. The caller still validates the fresh process snapshot.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-nvidia-detail') as pool:
        nvidia = pool.submit(read_nvidia, target)
        detail = read_drm(target)
        return dict(detail, nvidia=nvidia.result())


def refresh_with_gpu_detail(reader, target, read_detail):
    # The resource sampler owns a mutable baseline and stays on its existing
    # worker. Only the explicit, independent GPU read gets a temporary worker.
    # Leaving this scope joins it even if the resource read fails or is closed.
    expected = identity_key(target)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-gpu-detail') as pool:
        gpu = pool.submit(read_detail, target)
        result = reader()
        try:
            detail = gpu.result()
        except (OSError, ValueError, RuntimeError):
            # Optional telemetry must not discard an otherwise valid fresh
            # CPU, memory and process snapshot. Never reuse old GPU counters.
            detail = None
    # The reads can observe different process lifetimes. Do not publish GPU
    # counters for a process absent from or replaced in the new snapshot.
    current = result.get('identities', {}).get(target['pid'])
    if detail is None or expected is None or identity_key(current) != expected:
        detail = dict(pid=target['pid'], name=target['name'], status='unavailable', clients=[])
    result['resources'] = dict(result.get('resources', {}), processGpu=detail)
    return result
