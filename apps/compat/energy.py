# SPDX-License-Identifier: MIT
"""Explicit, bounded whole-device battery discharge measurements. No policy writes."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

from .core import CompatError

ROOT = Path("/sys/class/power_supply")
DEVICES = Path("/sys/devices")
MAX_SUPPLIES = 64
MAX_READ = 256
MAX_UWH = 10 ** 10
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def field(fd, name):
    try:
        child = os.open(name, READ_FLAGS, dir_fd=fd)
        with os.fdopen(child, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            raw = stream.read(MAX_READ + 1)
        if len(raw) > MAX_READ:
            return None
        return raw.decode("ascii").strip()
    except (OSError, UnicodeError):
        return None


def number(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,11}", raw):
        return None
    value = int(raw)
    return value if value <= MAX_UWH else None


@dataclass(frozen=True)
class Sample:
    status: str
    identity: tuple = ()
    energy: int = None
    full: int = None
    power: int = None
    external: str = "unknown"

    def public(self):
        def units(value):
            return None if value is None else value / 1000000
        return {"status": self.status, "energy_wh": units(self.energy),
                "full_wh": units(self.full), "reported_power_w": units(self.power),
                "external_power": self.external, "verification": "kernel-reported-only"}


def supply_names(root):
    with os.scandir(root) as entries:
        names = []
        for count, item in enumerate(entries, 1):
            if count > MAX_SUPPLIES:
                raise CompatError("전원 장치 수가 검사 한도를 초과했습니다.")
            if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", item.name) or item.name in (".", ".."):
                raise CompatError("전원 장치 경로가 지원 범위를 벗어났습니다.")
            names.append(item.name)
    return tuple(sorted(names))


def observe(root=ROOT, devices=DEVICES):
    """Read only fixed attributes; class links must resolve under sys/devices.

    One supported system battery, explicit discharging status, and at least
    one observable offline external supply. Charge-only and multiple battery
    systems are deliberately unsupported. No model/serial/path is output.
    """
    try:
        names = supply_names(root)
        batteries, external, identities, checks = [], [], [], {}
        for name in names:
            entry = root / name
            resolved = entry.resolve(strict=True)
            if devices not in resolved.parents:
                return Sample("unsupported-device-path")
            fd = os.open(resolved, DIR_FLAGS)
            try:
                info = os.fstat(fd)
                identity = (name, str(resolved), info.st_dev, info.st_ino)
                kind, scope = field(fd, "type"), field(fd, "scope")
                if not kind or scope not in (None, "Unknown", "System", "Device"):
                    return Sample("unavailable")
                checks[identity] = {"type": kind, "scope": scope}
                if scope != "Device":
                    if kind == "Battery":
                        present, status = field(fd, "present"), field(fd, "status")
                        if present not in ("0", "1"):
                            return Sample("unavailable")
                        checks[identity]["present"] = present
                        if present == "1":
                            energy, full, power = (number(field(fd, key)) for key in
                                                   ("energy_now", "energy_full", "power_now"))
                            if (field(fd, "present") != present or field(fd, "status") != status
                                    or number(field(fd, "energy_full")) != full):
                                return Sample("changed-during-read")
                            checks[identity].update(status=status, energy_full=field(fd, "energy_full"))
                            if number(checks[identity]["energy_full"]) != full:
                                return Sample("changed-during-read")
                            batteries.append((identity, status, energy, full, power))
                    else:
                        online = field(fd, "online")
                        if online not in ("0", "1") or field(fd, "online") != online:
                            return Sample("external-power-unknown")
                        checks[identity]["online"] = online
                        external.append(online)
                current = entry.resolve(strict=True)
                current_info = current.stat()
                if current != resolved or (current_info.st_dev, current_info.st_ino) != identity[2:]:
                    return Sample("changed-during-read")
                identities.append(identity)
            finally:
                os.close(fd)
        if supply_names(root) != names:
            return Sample("changed-during-read")
        for identity in identities:
            name, resolved, dev, ino = identity
            current = (root / name).resolve(strict=True)
            if str(current) != resolved:
                return Sample("changed-during-read")
            fd = os.open(current, DIR_FLAGS)
            try:
                info = os.fstat(fd)
                if (info.st_dev, info.st_ino) != (dev, ino):
                    return Sample("changed-during-read")
                if any(field(fd, key) != value for key, value in checks[identity].items()):
                    return Sample("changed-during-read")
            finally:
                os.close(fd)
        if supply_names(root) != names:
            return Sample("changed-during-read")
        if len(batteries) != 1:
            return Sample("no-battery" if not batteries else "multiple-batteries-unsupported")
        identity, status, energy, full, power = batteries[0]
        supply = "online" if "1" in external else "offline" if external else "unknown"
        if supply != "offline":
            return Sample("external-power-" + supply, external=supply)
        if status != "Discharging":
            return Sample("not-discharging", external=supply)
        if energy is None or full is None or not 0 < full or energy > full:
            return Sample("energy-unavailable", external=supply)
        return Sample("discharging", tuple(identities), energy, full, power, supply)
    except (OSError, RuntimeError, CompatError):
        return Sample("unavailable")


def clocks():
    # BOOTTIME includes suspend; monotonic does not. Never use wall time.
    return time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)


def measure(duration, interval, *, reader=observe, clock=clocks, sleep=time.sleep):
    if type(duration) is not int or not 10 <= duration <= 3600:
        raise CompatError("측정 시간은 10~3600초 정수여야 합니다.")
    if type(interval) is not int or not 5 <= interval <= 60 or interval > duration:
        raise CompatError("측정 간격은 5~60초이며 전체 시간 이하여야 합니다.")

    def result(status, count=0, elapsed=None, delta=None):
        # No zero-watt claim when the fuel gauge did not change.
        return {"status": status, "samples": count, "elapsed_seconds": elapsed,
                "discharged_wh": delta / 1000000 if delta is not None else None,
                "average_w": delta * 3600 / (1000000 * elapsed) if delta is not None and elapsed else None,
                "verification": "whole-device-battery-gauge-interval",
                "app_attribution_verified": False, "policy_changed": False}

    before, boot_before = clock()
    first = reader()
    start, boot_start = clock()
    if start < before or abs((boot_start - boot_before) - (start - before)) > 1:
        return result("suspend-or-clock-discontinuity")
    if first.status != "discharging":
        return result(first.status)
    last = first
    count = 1
    try:
        # At most 721 samples. A slow read can make elapsed exceed duration;
        # never continue indefinitely or create a resident worker.
        for _ in range(1, 721):
            now, boot = clock()
            elapsed = now - start
            if elapsed < 0 or abs((boot - boot_start) - elapsed) > 1:
                return result("suspend-or-clock-discontinuity", count, elapsed)
            if elapsed < duration:
                sleep(min(interval, duration - elapsed))
            now, boot = clock()
            elapsed = now - start
            if elapsed < 0 or abs((boot - boot_start) - elapsed) > 1:
                return result("suspend-or-clock-discontinuity", count, elapsed)
            current = reader()
            now, boot = clock()
            elapsed = now - start
            count += 1
            if elapsed <= 0 or abs((boot - boot_start) - elapsed) > 1:
                return result("suspend-or-clock-discontinuity", count, elapsed)
            if current.status != "discharging":
                return result(current.status, count, elapsed)
            if current.identity != first.identity or current.full != first.full:
                return result("battery-or-supply-changed", count, elapsed)
            if current.energy > last.energy:
                return result("energy-increased-or-gauge-recalibrated", count, elapsed)
            last = current
            if elapsed >= duration:
                delta = first.energy - last.energy
                return result("measured-discharge" if delta > 0 else "below-gauge-resolution",
                              count, elapsed, delta if delta > 0 else None)
        return result("sample-limit", count)
    except KeyboardInterrupt:
        return result("interrupted", count)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("snapshot", help="read once; no periodic worker")
    run = sub.add_parser("measure", help="explicit foreground measurement")
    run.add_argument("--duration", type=int, required=True)
    run.add_argument("--interval", type=int, help="default: min(15, duration)")
    args = parser.parse_args(argv)
    try:
        output = observe().public() if args.action == "snapshot" else measure(args.duration, args.interval if args.interval is not None else min(15, args.duration))
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except CompatError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
