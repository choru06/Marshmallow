"""Bounded, read-only Linux process snapshot; no command lines or signals."""
import heapq
import os
import time
import unicodedata
from pathlib import Path

MAX_STAT = 8192
MAX_ROWS = 512
MAX_SCAN = 4096
MAX_SAMPLE_NS = 5_000_000_000


def parse_stat(text, pid, page_size, *, include_cpu=False):
    prefix = f"{pid} ("
    end = text.rfind(") ")
    if not text.startswith(prefix) or end < len(prefix):
        raise ValueError("invalid process identity")
    # Only fields through RSS are consumed; the remaining kernel counters
    # are not part of this snapshot.
    fields = text[end + 2:].split(None, 22)
    if len(fields) < 22 or fields[0] not in ("R", "S", "D", "Z", "T", "t", "X", "x", "K", "W", "P", "I"):
        raise ValueError("invalid process stat")
    rss = int(fields[21])
    start = int(fields[19])
    if rss < 0 or rss > (2**53 - 1) // page_size or start < 0:
        raise ValueError("invalid process counters")
    # Sanitization replaces one code point with one code point, so the
    # display limit can be applied first. Printable ASCII needs no repair.
    name = text[len(prefix):min(end, len(prefix) + 128)]
    if not (name.isascii() and name.isprintable()):
        name = "".join(" " if unicodedata.category(c).startswith("C") else c for c in name)
    row = {"pid": pid, "name": name, "state": fields[0], "rssBytes": rss * page_size}
    if include_cpu:
        user, system = int(fields[11]), int(fields[12])
        if min(user, system, start) < 0 or max(user, system, start) > 2**64 - 1:
            raise ValueError("invalid CPU counters")
        parent, threads = int(fields[1]), int(fields[17])
        if not 0 <= parent <= 2**31 - 1 or not 0 <= threads <= 2**31 - 1:
            raise ValueError("invalid process details")
        row.update(cpuTicks=user + system, startTicks=start, parentPid=parent, threads=threads)
    return row


def _read_stat(fd):
    """Read through EOF or the existing size cap without a buffered file wrapper."""
    raw = os.read(fd, MAX_STAT + 1)
    while len(raw) <= MAX_STAT:
        chunk = os.read(fd, MAX_STAT + 1 - len(raw))
        if not chunk:
            break
        raw += chunk
    return raw


def _observation_clock():
    try:
        stamp = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return None
    return stamp if type(stamp) is int and stamp >= 0 else None


def _read_snapshot(root=Path("/proc"), *, uid=None, page_size=None,
                   scan_limit=MAX_SCAN, include_cpu=False):
    uid = os.getuid() if uid is None else uid
    page_size = os.sysconf("SC_PAGE_SIZE") if page_size is None else page_size
    if page_size <= 0 or not 1 <= scan_limit <= MAX_SCAN:
        raise ValueError("invalid snapshot limits")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    root_fd = os.open(root, flags)
    rows, skipped, scanned, limited = [], 0, 0, False
    try:
        with os.scandir(root_fd) as entries:
            for entry in entries:
                name = entry.name
                if not name.isascii() or not name.isdecimal() or len(name) > 10:
                    continue
                pid = int(name)
                if not 0 < pid <= 2**31 - 1 or str(pid) != name:
                    continue
                if scanned >= scan_limit:
                    limited = True
                    break
                scanned += 1
                try:
                    fd = os.open(name, flags, dir_fd=root_fd)
                    try:
                        owner = os.fstat(fd)
                        if owner.st_uid != uid:
                            continue
                        stat_fd = os.open("stat", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                                          dir_fd=fd)
                        try:
                            started = _observation_clock() if include_cpu else None
                            raw = _read_stat(stat_fd)
                            stamp = _observation_clock() if include_cpu else None
                            if len(raw) > MAX_STAT or os.fstat(fd).st_uid != uid:
                                raise ValueError("invalid stat snapshot")
                            row = parse_stat(raw.decode("utf-8", errors="replace"), pid, page_size,
                                             include_cpu=include_cpu)
                            if include_cpu:
                                # A slow read can include suspended time after
                                # the counters were collected. Do not retain
                                # it as a fresh baseline for the next scan.
                                row["sampledNs"] = (stamp if started is not None and stamp is not None
                                                    and 0 <= stamp - started <= MAX_SAMPLE_NS else None)
                                row.update(uid=owner.st_uid, device=owner.st_dev, inode=owner.st_ino)
                            rows.append(row)
                        finally:
                            os.close(stat_fd)
                    finally:
                        os.close(fd)
                except (OSError, ValueError):
                    skipped += 1
    finally:
        os.close(root_fd)
    return {"rows": rows, "skipped": skipped, "limited": limited}


def read_processes(root=Path("/proc"), *, uid=None, page_size=None,
                   row_limit=MAX_ROWS, scan_limit=MAX_SCAN):
    if not 1 <= row_limit <= MAX_ROWS:
        raise ValueError("invalid row limit")
    snapshot = _read_snapshot(root, uid=uid, page_size=page_size, scan_limit=scan_limit)
    rows = snapshot["rows"]
    snapshot["limited"] = snapshot["limited"] or len(rows) > row_limit
    snapshot["rows"] = select_processes(rows, "", "memory", row_limit)
    return snapshot


def cpu_percent(before, after, clock_ticks):
    """One logical CPU = 100%; unknown is None, never a fabricated zero."""
    if before is None or clock_ticks <= 0 or before["pid"] != after["pid"] or before["startTicks"] != after["startTicks"]:
        return None
    if (before.get("uid") != after.get("uid") or before.get("device") != after.get("device")
            or before.get("inode") != after.get("inode")):
        return None
    start, end = before.get("sampledNs"), after.get("sampledNs")
    if type(start) is not int or type(end) is not int or min(start, end) < 0:
        return None
    elapsed = end - start
    ticks = after["cpuTicks"] - before["cpuTicks"]
    if not 100_000_000 <= elapsed <= MAX_SAMPLE_NS or ticks < 0:
        return None
    return round(ticks * 100_000_000_000 / (clock_ticks * elapsed), 1)


def sample_processes(root=Path("/proc"), *, clock_ticks=None, include_details=False):
    """Two bounded reads on a worker; retain all observed rows until UI selection."""
    clock_ticks = os.sysconf("SC_CLK_TCK") if clock_ticks is None else clock_ticks
    before = _read_snapshot(root, include_cpu=True)
    time.sleep(0.35)
    after = _read_snapshot(root, include_cpu=True)
    return combine_process_samples(before, after, clock_ticks, include_details=include_details)


def combine_process_samples(before, after, clock_ticks, *, include_details=False):
    """Combine actual observations without exposing raw counters to the view."""
    previous = {row["pid"]: row for row in before["rows"]}
    rows, identities = [], {}
    for row in after["rows"]:
        pid = row["pid"]
        public = {"pid": pid, "name": row["name"], "state": row["state"],
                  "rssBytes": row["rssBytes"],
                  "cpuPercent": cpu_percent(previous.get(pid), row, clock_ticks)}
        if include_details:
            public.update(parentPid=row["parentPid"], threads=row["threads"])
            identities[pid] = {"pid": pid, "uid": row["uid"], "name": row["name"],
                               "state": row["state"], "startTicks": row["startTicks"],
                               "device": row["device"], "inode": row["inode"],
                               "parentPid": row["parentPid"], "threads": row["threads"]}
        rows.append(public)
    result = {"rows": rows, "skipped": after["skipped"],
              "limited": before["limited"] or after["limited"]}
    if include_details:
        result["identities"] = identities
    return result


def search_text(value):
    return unicodedata.normalize("NFKC", value).casefold()


# Match the state groups displayed by Processes.qml, including both stop codes.
_STATE_GROUPS = {
    **dict.fromkeys(("r", "running", "실행", "실행중"), "R"),
    **dict.fromkeys(("s", "sleeping", "대기"), "S"),
    **dict.fromkeys(("d", "io", "입출력대기"), "D"),
    **dict.fromkeys(("z", "zombie", "종료대기"), "Z"),
    **dict.fromkeys(("t", "stopped", "정지"), "Tt"),
    **dict.fromkeys(("i", "idle", "유휴"), "I"),
    **dict.fromkeys(("other", "기타"), "XxKWP"),
}


def filter_processes(rows, query):
    terms = search_text(query).split()
    if not terms:
        return list(rows)

    # Compile structured constraints once, not once per process. Evaluate
    # them before normalizing names, even when the user types them last.
    exact_pid = None
    states = None
    text_terms = []
    for term in terms:
        if term.startswith("pid:"):
            value = term[4:]
            if exact_pid is not None and exact_pid != value:
                return []
            exact_pid = value
        elif term.startswith(("state:", "상태:")):
            allowed = set(_STATE_GROUPS.get(term.split(":", 1)[1], ""))
            states = allowed if states is None else states & allowed
            if not states:
                return []
        else:
            text_terms.append(term)

    if exact_pid is not None:
        # Snapshot PIDs are positive, canonical ASCII integers. Reject an
        # impossible constraint without scanning; do not broaden pid:0042.
        if (not 1 <= len(exact_pid) <= 10 or not exact_pid.isascii()
                or not exact_pid.isdecimal() or exact_pid.startswith("0")):
            return []
        pid = int(exact_pid)
        if pid > 2**31 - 1:
            return []
        text_terms = [term for term in text_terms if term not in exact_pid]
        # Terms not contained in the exact PID can only match the name.
        # Avoid allocating a string for every unrelated process.
        candidates = (row for row in rows if row["pid"] == pid)
        if states is not None:
            candidates = (row for row in candidates
                          if isinstance(state := row.get("state"), str) and state in states)
        if not text_terms:
            return list(candidates)
        def matches_name(row):
            name = search_text(row["name"])
            return all(term in name for term in text_terms)

        return [row for row in candidates if matches_name(row)]

    # State-only searches do not need a name or PID string.
    if not text_terms:
        return [row for row in rows if isinstance(state := row.get("state"), str) and state in states]

    # Apply state constraints before doing any name/PID work. Only ASCII
    # decimal terms can match a canonical Linux PID.
    if states is not None:
        rows = (row for row in rows if isinstance(state := row.get("state"), str) and state in states)
    pid_terms, name_terms = [], []
    for term in text_terms:
        (pid_terms if term.isascii() and term.isdecimal() else name_terms).append(term)

    if not pid_terms:
        if len(name_terms) == 1:
            term = name_terms[0]
            return [row for row in rows if term in search_text(row["name"])]
        def matches_name(row):
            name = search_text(row["name"])
            for term in name_terms:
                if term not in name:
                    return False
            return True
        return [row for row in rows if matches_name(row)]

    if not name_terms:
        def matches_pid(row):
            pid = str(row["pid"])
            for term in pid_terms:
                if term not in pid:
                    break
            else:
                return True
            name = search_text(row["name"])
            for term in pid_terms:
                if term not in name and term not in pid:
                    return False
            return True
        return [row for row in rows if matches_pid(row)]

    def matches(row):
        pid = None
        name = search_text(row["name"])
        for term in name_terms:
            if term not in name:
                return False
        for term in pid_terms:
            if term not in name:
                if pid is None:
                    pid = str(row["pid"])
                if term not in pid:
                    return False
        return True

    return [row for row in rows if matches(row)]


def select_processes(rows, query, order, limit=MAX_ROWS):
    matches = filter_processes(rows, query)
    if order == "cpu":
        key = lambda row: (row.get("cpuPercent") is None,
                           -(row.get("cpuPercent") or 0), row["pid"])
    elif order == "name":
        key = lambda row: (search_text(row["name"]), row["pid"])
    elif order == "pid":
        key = lambda row: row["pid"]
    else:
        key = lambda row: (-row["rssBytes"], row["pid"])
    if order != "pid" and 0 < limit <= len(matches) // 32:
        if limit == 1:
            return [min(matches, key=key)]
        # TimSort is particularly fast on already ordered input, while a
        # heap can replace its root on every row of a reverse-ordered input.
        # Probe a bounded, evenly spaced sample before choosing top-k.
        probe = [key(matches[i * (len(matches) - 1) // 8]) for i in range(9)]
        if (any(a < b for a, b in zip(probe, probe[1:]))
                and any(a > b for a, b in zip(probe, probe[1:]))):
            return heapq.nsmallest(limit, matches, key=key)
    matches.sort(key=key)
    return matches[:limit]
