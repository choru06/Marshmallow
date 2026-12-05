"""Bounded, read-only Linux process snapshot; no command lines or signals."""
import os
import unicodedata
from pathlib import Path

MAX_STAT = 8192
MAX_ROWS = 512
MAX_SCAN = 4096


def parse_stat(text, pid, page_size):
    prefix = f"{pid} ("
    end = text.rfind(") ")
    if not text.startswith(prefix) or end < len(prefix):
        raise ValueError("invalid process identity")
    fields = text[end + 2:].split()
    if len(fields) < 22 or fields[0] not in ("R", "S", "D", "Z", "T", "t", "X", "x", "K", "W", "P", "I"):
        raise ValueError("invalid process stat")
    rss = int(fields[21])
    if rss < 0 or rss > (2**53 - 1) // page_size or int(fields[19]) < 0:
        raise ValueError("invalid process counters")
    name = "".join(" " if unicodedata.category(c).startswith("C") else c
                   for c in text[len(prefix):end])[:128]
    return {"pid": pid, "name": name, "state": fields[0], "rssBytes": rss * page_size}


def read_processes(root=Path("/proc"), *, uid=None, page_size=None,
                   row_limit=MAX_ROWS, scan_limit=MAX_SCAN):
    uid = os.getuid() if uid is None else uid
    page_size = os.sysconf("SC_PAGE_SIZE") if page_size is None else page_size
    if page_size <= 0 or not 1 <= row_limit <= MAX_ROWS or not 1 <= scan_limit <= MAX_SCAN:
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
                        if os.fstat(fd).st_uid != uid:
                            continue
                        stat_fd = os.open("stat", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                                          dir_fd=fd)
                        try:
                            with os.fdopen(stat_fd, "rb", closefd=False) as source:
                                raw = source.read(MAX_STAT + 1)
                            if len(raw) > MAX_STAT or os.fstat(fd).st_uid != uid:
                                raise ValueError("invalid stat snapshot")
                            rows.append(parse_stat(raw.decode("utf-8", errors="replace"), pid, page_size))
                        finally:
                            os.close(stat_fd)
                    finally:
                        os.close(fd)
                except (OSError, ValueError):
                    skipped += 1
    finally:
        os.close(root_fd)
    rows.sort(key=lambda row: (-row["rssBytes"], row["pid"]))
    return {"rows": rows[:row_limit], "skipped": skipped, "limited": limited or len(rows) > row_limit}


def filter_processes(rows, query):
    query = unicodedata.normalize("NFC", query.strip()).casefold()
    return [row for row in rows if not query or query in str(row["pid"])
            or query in unicodedata.normalize("NFC", row["name"]).casefold()]
