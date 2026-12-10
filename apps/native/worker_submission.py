"""Admission boundary for idle, single-worker executor lanes."""
from concurrent.futures import Future, ThreadPoolExecutor


class WorkerStartError(RuntimeError):
    """The executor could not accept a job; no work was performed."""


def submit_lane(pool, prefix, work, /, *args, **kwargs):
    """Return the owning executor and a future, even on admission failure."""
    try:
        return pool, pool.submit(work, *args, **kwargs)
    except (OSError, RuntimeError):
        # CPython may queue the job before starting the thread. Never reuse
        # that queue after a failed submission, even for a different job.
        pool.shutdown(wait=False, cancel_futures=True)
        replacement = ThreadPoolExecutor(max_workers=1, thread_name_prefix=prefix)
        failed = Future()
        failed.set_exception(WorkerStartError('worker-start-failed'))
        return replacement, failed
