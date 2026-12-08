"""Bounded local video queue and plain-text SubRip parsing, without Qt."""
from bisect import bisect_right
from pathlib import Path
import os
import re
import stat

MAX_QUEUE = 128
MAX_SUBTITLE_BYTES = 2 * 1024 * 1024
MAX_CUES = 5000
VIDEO_SUFFIXES = frozenset({'.mp4', '.m4v', '.mkv', '.webm', '.mov', '.avi', '.mpeg', '.mpg'})


def regular(path, suffixes):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() not in suffixes:
        raise ValueError('file-type')
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('file-type')
    return path, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


class VideoQueue:
    def __init__(self):
        self.entries = []

    def add(self, paths):
        if not paths or len(paths) > MAX_QUEUE:
            raise ValueError('queue-limit')
        rows = list(self.entries)
        seen = {path for path, _ in rows}
        for value in paths:
            path, identity = regular(value, VIDEO_SUFFIXES)
            if path not in seen:
                rows.append((path, identity))
                seen.add(path)
        if len(rows) > MAX_QUEUE:
            raise ValueError('queue-limit')
        self.entries = rows

    def rows(self):
        return [{'name': path.name, 'path': str(path)} for path, _ in self.entries]

    def source(self, index):
        if type(index) is not int or not 0 <= index < len(self.entries):
            raise ValueError('invalid-index')
        path, before = self.entries[index]
        _, current = regular(path, VIDEO_SUFFIXES)
        if before != current:
            raise ValueError('changed-file')
        return str(path)

    def remove(self, index):
        if type(index) is not int or not 0 <= index < len(self.entries):
            raise ValueError('invalid-index')
        del self.entries[index]


TIME = r'([0-9]{2}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})'
TIMING = re.compile(TIME + r' --> ' + TIME)


def _ms(parts):
    h, m, s, ms = map(int, parts)
    return ((h * 60 + m) * 60 + s) * 1000 + ms


class Subtitles:
    def __init__(self, raw):
        if len(raw) > MAX_SUBTITLE_BYTES:
            raise ValueError('subtitle-limit')
        text = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n').strip()
        if not text or '\0' in text:
            raise ValueError('subtitle-format')
        blocks = re.split(r'\n[ \t]*\n+', text)
        if len(blocks) > MAX_CUES:
            raise ValueError('subtitle-limit')
        self.cues = []
        for block in blocks:
            lines = block.split('\n')
            if len(lines) < 3 or not re.fullmatch(r'[0-9]{1,9}', lines[0].strip()):
                raise ValueError('subtitle-format')
            timing = TIMING.fullmatch(lines[1].strip())
            if not timing:
                raise ValueError('subtitle-format')
            start, end = _ms(timing.groups()[:4]), _ms(timing.groups()[4:])
            body = '\n'.join(lines[2:])
            if end <= start or not body.strip() or len(body) > 1000:
                raise ValueError('subtitle-format')
            self.cues.append((start, end, body))
        self.cues.sort()
        if any(a[1] > b[0] for a, b in zip(self.cues, self.cues[1:])):
            raise ValueError('subtitle-overlap')
        self.starts = [cue[0] for cue in self.cues]

    def at(self, position):
        i = bisect_right(self.starts, position) - 1
        if i >= 0 and position < self.cues[i][1]:
            return self.cues[i][2]
        return ''


def load_subtitles(value):
    path, identity = regular(value, {'.srt'})
    if identity[2] > MAX_SUBTITLE_BYTES:
        raise ValueError('subtitle-limit')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != identity or not stat.S_ISREG(info.st_mode):
            raise ValueError('changed-file')
        raw = stream.read(MAX_SUBTITLE_BYTES + 1)
        after = os.fstat(stream.fileno())
        if (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != identity:
            raise ValueError('changed-file')
    return Subtitles(raw)
