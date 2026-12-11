"""Bounded local video queue and plain-text SubRip and WebVTT parsing, without Qt."""
from bisect import bisect_right
from itertools import groupby
from pathlib import Path
import os
import re
import stat

MAX_QUEUE = 128
MAX_SUBTITLE_BYTES = 2 * 1024 * 1024
MAX_CUES = 5000
MAX_ACTIVE_CUES = 4
VIDEO_SUFFIXES = frozenset({'.mp4', '.m4v', '.mkv', '.webm', '.mov', '.avi', '.mpeg', '.mpg'})


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def regular(path, suffixes):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() not in suffixes:
        raise ValueError('file-type')
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('file-type')
    return path, identity(info)


class VideoQueue:
    def __init__(self):
        self.entries = []

    def add(self, paths):
        if not paths or len(paths) > MAX_QUEUE:
            raise ValueError('queue-limit')
        rows = list(self.entries)
        indexes = {path: i for i, (path, _) in enumerate(rows)}
        observed = {}
        refreshed = []
        for value in paths:
            path, stamp = regular(value, VIDEO_SUFFIXES)
            if path in observed:
                if observed[path] != stamp:
                    raise ValueError('changed-file')
                continue
            observed[path] = stamp
            if path in indexes:
                index = indexes[path]
                if rows[index][1] != stamp:
                    rows[index] = (path, stamp)
                    refreshed.append(index)
            else:
                indexes[path] = len(rows)
                rows.append((path, stamp))
        if len(rows) > MAX_QUEUE:
            raise ValueError('queue-limit')
        # Commit only after the whole explicit selection has been validated.
        for path, stamp in observed.items():
            if regular(path, VIDEO_SUFFIXES)[1] != stamp:
                raise ValueError('changed-file')
        self.entries = rows
        return refreshed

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
TIMING = re.compile(TIME + r'[ \t]*-->[ \t]*' + TIME)


def _ms(parts):
    h, m, s, ms = map(int, parts)
    return ((h * 60 + m) * 60 + s) * 1000 + ms


VTT_TIME = r'(?:([0-9]{2}):)?([0-5][0-9]):([0-5][0-9])\.([0-9]{3})'
VTT_TIMING = re.compile(VTT_TIME + r'[ \t]+-->[ \t]+' + VTT_TIME + r'(?:[ \t]+[^\n]*)?')
VTT_ENTITY = re.compile(r'&(amp|lt|gt|lrm|rlm|nbsp);')
VTT_ENTITIES = {'amp': '&', 'lt': '<', 'gt': '>', 'lrm': '\u200e', 'rlm': '\u200f', 'nbsp': '\u00a0'}
VTT_TAG = re.compile(r'<(?:v[ \t]+([^<>\n]+)|/?(?:b|i|u|ruby|rt|c(?:\.[\w-]+)*|lang(?:[ \t]+[^<>\n]+)?|v))>')


def _vtt_ms(parts):
    return _ms((parts[0] or '0', *parts[1:]))


def _validate_vtt_header(header):
    # Accept only passive metadata used by caption exporters. Unknown fields
    # (notably HLS X-TIMESTAMP-MAP) must not silently change the timeline.
    lines = header.split('\n', 3)
    if (len(lines) > 3 or not re.fullmatch(r'WEBVTT(?:[ \t][^\n]*)?', lines[0])
            or '-->' in header):
        raise ValueError('subtitle-format')
    seen = set()
    for line in lines[1:]:
        key, colon, value = line.partition(':')
        value = value.strip(' \t')
        if not colon or key in seen or len(line) > 128:
            raise ValueError('subtitle-format')
        if key == 'Kind':
            valid = value in ('captions', 'subtitles')
        elif key == 'Language':
            # Bounded language-tag syntax, not a language registry lookup.
            valid = re.fullmatch(r'[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*', value)
        else:
            valid = False
        if not valid:
            raise ValueError('subtitle-format')
        seen.add(key)


def _vtt_cues(text):
    # A bounded number of metadata/comment blocks as well as cue blocks.
    # A timestamp map describes a different timeline, so do not guess it.
    # Consume one run of whitespace-only separator lines, but leave the
    # next block's leading indentation untouched. A flat character class
    # avoids a repeated-group backtracking stack on long blank runs.
    # Strip only the final line break and trailing blank separator lines.
    # Keep horizontal whitespace on the last nonblank caption line; rstrip
    # of the entire caption would alter its text. The bounded suffix scan
    # avoids treating exporter padding as an empty cue or a huge cue body.
    last_content = len(text.rstrip(' \t\n'))
    end = text.find('\n', last_content)
    if end != -1:
        text = text[:end]
    blocks = re.split(r'\n[ \t]*\n[ \t\n]*(?<=\n)', text, maxsplit=MAX_CUES * 2 + 1)
    if len(blocks) > MAX_CUES * 2 + 1:
        raise ValueError('subtitle-limit')
    _validate_vtt_header(blocks[0])
    cues = []
    for block in blocks[1:]:
        lines = block.split('\n', 2)
        first = lines[0]
        if first == 'NOTE' or first.startswith(('NOTE ', 'NOTE\t')):
            continue
        if first in ('STYLE', 'REGION') and not any('-->' in line for line in lines):
            continue
        if '-->' in first:
            timing = first
            body = '\n'.join(lines[1:])
        elif len(lines) == 3:
            timing, body = lines[1:]
        else:
            raise ValueError('subtitle-format')
        match = VTT_TIMING.fullmatch(timing.strip(' \t'))
        if not match or timing.count('-->') != 1 or len(body) > 1000:
            raise ValueError('subtitle-format')
        start, end = _vtt_ms(match.groups()[:4]), _vtt_ms(match.groups()[4:])
        # Inline timestamps need a separate karaoke timeline. Reject instead
        # of showing text at the wrong moment. Render all supported tags as
        # plain text, preserving the speaker label and decoding once.
        if re.search(r'<[0-9][^<>\n]*>', body):
            raise ValueError('subtitle-format')
        body = VTT_TAG.sub(lambda tag: tag[1] + ': ' if tag[1] else '', body)
        body = VTT_ENTITY.sub(lambda entity: VTT_ENTITIES[entity[1]], body)
        if end <= start or not body.strip():
            raise ValueError('subtitle-format')
        if len(cues) >= MAX_CUES:
            raise ValueError('subtitle-limit')
        cues.append((start, end, body))
    if not cues:
        raise ValueError('subtitle-format')
    return cues


class Subtitles:
    def __init__(self, raw, *, webvtt=False):
        if len(raw) > MAX_SUBTITLE_BYTES:
            raise ValueError('subtitle-limit')
        text = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        if not webvtt:
            text = text.strip()
        if not text or '\0' in text:
            raise ValueError('subtitle-format')
        if webvtt:
            self.cues = _vtt_cues(text)
        else:
            # Reject an over-limit cue count without materializing all blocks.
            # Consume all blank lines, including whitespace-only lines, with a
            # flat character class to avoid a per-line regex backtracking stack.
            blocks = re.split(r'\n[ \t]*\n[ \t\n]*', text, maxsplit=MAX_CUES)
            if len(blocks) > MAX_CUES:
                raise ValueError('subtitle-limit')
            self.cues = []
            for block in blocks:
                lines = block.split('\n', 2)
                if len(lines) < 3 or not re.fullmatch(r'[0-9]{1,9}', lines[0].strip()):
                    raise ValueError('subtitle-format')
                timing = TIMING.fullmatch(lines[1].strip())
                if not timing:
                    raise ValueError('subtitle-format')
                start, end = _ms(timing.groups()[:4]), _ms(timing.groups()[4:])
                body = lines[2]
                if end <= start or len(body) > 1000 or not body.strip():
                    raise ValueError('subtitle-format')
                self.cues.append((start, end, body))
        # Build a bounded interval index once. End boundaries are exclusive;
        # simultaneous starts retain the original file order.
        self.cues.sort(key=lambda cue: cue[0])
        edges = sorted((time, kind, index) for index, (start, end, _) in enumerate(self.cues)
                       for time, kind in ((start, 1), (end, 0)))
        self.starts = []
        self.active = []
        active = set()
        for time, changes in groupby(edges, key=lambda edge: edge[0]):
            for _, kind, index in changes:
                if kind:
                    active.add(index)
                else:
                    active.remove(index)
            if len(active) > MAX_ACTIVE_CUES:
                raise ValueError('subtitle-overlap-limit')
            self.starts.append(time)
            self.active.append(tuple(sorted(active)))
        # Playback polls repeatedly within the same interval. Retain only
        # the last joined result, never a copy of every interval's text.
        self._last = (-1, '')

    def at(self, position):
        i = bisect_right(self.starts, position) - 1
        if i < 0:
            return ''
        last, text = self._last
        if i != last:
            text = '\n'.join(self.cues[index][2] for index in self.active[i])
            self._last = (i, text)
        return text


def load_subtitles(value):
    path, expected = regular(value, {'.srt', '.vtt'})
    if expected[2] > MAX_SUBTITLE_BYTES:
        raise ValueError('subtitle-limit')
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode) or identity(info) != expected:
            raise ValueError('changed-file')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                if identity(os.fstat(stream.fileno())) != expected:
                    raise ValueError('changed-file')
                raw = stream.read(expected[2] + 1)
                if (len(raw) != expected[2] or identity(os.fstat(stream.fileno())) != expected
                        or identity(path.lstat()) != expected):
                    raise ValueError('changed-file')
        finally:
            os.close(fd)
    finally:
        os.close(pinned)
    return Subtitles(raw, webvtt=path.suffix.lower() == '.vtt')
