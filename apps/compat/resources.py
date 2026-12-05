# SPDX-License-Identifier: MIT
"""One-shot host RAM advisory and pure idle-policy contract.

Never changes cgroups, power settings, or any runtime state. Host memory is
not necessarily a container's available memory. An estimate is not a guarantee.
"""
from dataclasses import dataclass
from pathlib import Path
import re

from .core import CompatError

_MAX_MIB = 1 << 30


def checked_mib(value, label):
    if type(value) is not int or not 0 <= value <= _MAX_MIB:
        raise CompatError(label + " 값은 0 이상의 정수 MiB여야 합니다.")
    return value


def parse_meminfo(text):
    """Return (total, available) in MiB or None for missing/malformed data."""
    if not isinstance(text, str) or len(text) > 65536:
        return None
    data = {}
    for line in text.splitlines():
        key = line.partition(":")[0]
        if key not in ("MemTotal", "MemAvailable"):
            continue
        match = re.fullmatch(r"(MemTotal|MemAvailable):\s+([0-9]{1,13})\s+kB\s*", line)
        if not match or key in data:
            return None
        data[key] = int(match.group(2))
    if set(data) != {"MemTotal", "MemAvailable"}:
        return None
    if not 0 < data["MemTotal"] <= _MAX_MIB * 1024 or data["MemAvailable"] > data["MemTotal"]:
        return None
    return data["MemTotal"] // 1024, data["MemAvailable"] // 1024


def read_host_memory():
    try:
        with Path("/proc/meminfo").open(encoding="ascii") as stream:
            return parse_meminfo(stream.read(65537))
    except (OSError, UnicodeError):
        return None


def assess_budget(memory, peak_mib=None, reserve_mib=None):
    """Compare host availability with a measured/explicit incremental peak.

    No default per-engine numbers, no admission guarantee or automatic stop.
    """
    if peak_mib is not None:
        checked_mib(peak_mib, "예상 추가 최대 메모리")
    if reserve_mib is not None:
        checked_mib(reserve_mib, "보존할 여유 메모리")
    total = available = None
    if memory is not None:
        total, available = memory
        checked_mib(total, "전체 메모리")
        checked_mib(available, "가용 메모리")
        if total == 0 or available > total:
            raise CompatError("메모리 측정값이 올바르지 않습니다.")
    required = None if peak_mib is None or reserve_mib is None else peak_mib + reserve_mib
    if available is None or required is None:
        status = "unknown"
    elif available < required:
        status = "warn-insufficient-headroom"
    else:
        status = "estimated-headroom"
    return {"status": status, "host_total_mib": total, "host_available_mib": available,
            "incremental_peak_mib": peak_mib, "reserve_mib": reserve_mib,
            "required_mib": required,
            "margin_mib": None if available is None or required is None else available - required,
            "advisory_only": True, "cgroup_limit_checked": False,
            "warning": "호스트 RAM의 순간 추정입니다. cgroup·GPU·PSI·동시 실행은 검증하지 않으며 실행을 허가하거나 차단하지 않습니다."}


@dataclass(frozen=True)
class IdleEvidence:
    # All fields must come from a trusted runtime supervisor, never window
    # visibility alone. None denotes unknown; lack of evidence protects work.
    owned: bool = False
    exclusive: bool = False
    ready_idle: bool = False
    leases: int = -1
    background_work: bool = True
    user_opt_in: bool = False
    idle_seconds: int = -1
    idle_threshold: int = -1
    battery_saver: bool = False
    sustained_pressure: bool = False


def idle_offer(evidence):
    """Only recommend a graceful stop confirmation, never issue a stop.

    Shared Waydroid, Steam, externally started Wine etc. stay untouched.
    This model is not a live supervisor and is not called by run.
    """
    if not isinstance(evidence, IdleEvidence):
        return "keep"
    if not all(x is True for x in (evidence.owned, evidence.exclusive,
                                  evidence.ready_idle, evidence.user_opt_in)):
        return "keep"
    if type(evidence.leases) is not int or evidence.leases != 0 or evidence.background_work is not False:
        return "keep"
    if type(evidence.idle_seconds) is not int or type(evidence.idle_threshold) is not int:
        return "keep"
    if not 0 < evidence.idle_threshold <= 86400 or not 0 <= evidence.idle_seconds:
        return "keep"
    if evidence.idle_seconds < evidence.idle_threshold:
        return "keep"
    if evidence.battery_saver is not True and evidence.sustained_pressure is not True:
        return "keep"
    return "offer-graceful-stop"
