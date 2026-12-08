#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline, explicit settings snapshots and selective restoration."""
import argparse
from contextlib import contextmanager
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import uuid

from session_start_guard import DIR_FLAGS, settings_lock

SETTINGS = 'marshmallow-touch.json'
FOLDER = 'marshmallow-settings-snapshots'
LIMIT = 4 * 1024 * 1024
MAX_SNAPSHOTS = 32
NAME = re.compile(r'snap-[0-9a-f]{32}\.json')
SCHEMA = 5
GROUPS = {
    'appearance': ('flavour', 'appearanceMode', 'nightStartHour', 'nightEndHour', 'fontChoice'),
    'accessibility': ('textScale', 'highContrast', 'reduceTransparency'),
    'graphics': ('animationsEnabled', 'reducedMotion', 'fades', 'graphicsQuality', 'graphicsOnBattery'),
}
CHOICES = {'flavour': ('Strawberry', 'Cream', 'Lavender', 'Mint'),
           'appearanceMode': ('system', 'light', 'dark', 'evening'),
           'fontChoice': ('rounded', 'suit', 'system'),
           'graphicsQuality': ('simple', 'balanced', 'detail')}


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _number(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('nonfinite JSON number')
    return result


def parse(raw):
    if not 0 < len(raw) <= LIMIT:
        raise ValueError('settings size outside limit')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                           parse_float=_number, parse_constant=_number)
    except (ValueError, RecursionError) as error:
        raise ValueError('invalid settings JSON') from error
    if not isinstance(value, dict) or type(value.get('schemaVersion')) is not int or value['schemaVersion'] != SCHEMA:
        raise ValueError('only schemaVersion 5 is supported')
    return value


def _valid(key, value):
    if key in CHOICES:
        return isinstance(value, str) and value in CHOICES[key]
    if key in ('nightStartHour', 'nightEndHour'):
        return type(value) is int and 0 <= value <= 23
    if key == 'textScale':
        return type(value) in (int, float) and 0.9 <= value <= 1.3
    return type(value) is bool


def _replace_fields(raw, updates):
    """Replace only selected top-level values in already validated settings JSON."""
    text = raw.decode('utf-8')
    decoder = json.JSONDecoder()
    skip = re.compile(r'[ \t\r\n]*').match
    remaining = dict(updates)
    pieces = []
    start = 0
    # parse() has verified a nonempty object with unique keys. Use the JSON
    # decoder for complete value boundaries, including nested objects/escapes.
    cursor = skip(text, skip(text, 0).end() + 1).end()
    while True:
        key, key_end = decoder.raw_decode(text, cursor)
        value_start = skip(text, skip(text, key_end).end() + 1).end()
        _, value_end = decoder.raw_decode(text, value_start)
        if key in remaining:
            pieces.extend((text[start:value_start], json.dumps(remaining.pop(key), allow_nan=False)))
            start = value_end
        if not remaining:
            break
        cursor = skip(text, value_end).end()
        if text[cursor] == '}':
            # Missing selected fields are appended before the final whitespace.
            pieces.append(text[start:value_end])
            pieces.extend(', ' + json.dumps(key) + ': ' + json.dumps(value, allow_nan=False)
                          for key, value in sorted(remaining.items()))
            start = value_end
            break
        cursor = skip(text, cursor + 1).end()
    pieces.append(text[start:])
    return ''.join(pieces).encode('utf-8')


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode)


def _read(folder, name, *, private=False):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > LIMIT
                or info.st_mode & (0o077 if private else 0o022)):
            raise ValueError('unsafe settings file')
        # The observed size is a hint, not a replacement for the byte limit.
        raw = stream.read(min(info.st_size, LIMIT) + 1)
        if len(raw) > info.st_size and len(raw) <= LIMIT:
            raw += stream.read(LIMIT + 1 - len(raw))
        if len(raw) > LIMIT or _stamp(info) != _stamp(os.fstat(stream.fileno())):
            raise ValueError('settings changed during read')
    return raw, _stamp(info)


@contextmanager
def _stage(folder, raw):
    name = '.stage-' + uuid.uuid4().hex
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, 'wb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        yield name
    finally:
        try:
            os.unlink(name, dir_fd=folder)
        except FileNotFoundError:
            pass


def _no_live_shell():
    # Best effort for legacy/manual launches that do not hold our lock.
    with os.scandir('/proc') as entries:
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            try:
                if entry.stat(follow_symlinks=False).st_uid != os.getuid():
                    continue
                with open(f'/proc/{entry.name}/comm', 'rb') as stream:
                    comm = stream.read(64).strip()
                if comm in (b'qs', b'quickshell'):
                    raise ValueError('close all Quickshell instances first')
            except (FileNotFoundError, ProcessLookupError):
                continue


class Store:
    def __init__(self, config, runtime):
        self.runtime = Path(runtime)
        if not Path(config).is_absolute():
            raise ValueError('config directory must be absolute')
        self.fd = os.open(config, DIR_FLAGS)
        info = os.fstat(self.fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            self.close()
            raise ValueError('config directory must be user-owned and not shared-writable')

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    @contextmanager
    def _folder(self, create=False):
        if create:
            try:
                os.mkdir(FOLDER, mode=0o700, dir_fd=self.fd)
                os.fsync(self.fd)
            except FileExistsError:
                pass
        try:
            folder = os.open(FOLDER, DIR_FLAGS, dir_fd=self.fd)
        except FileNotFoundError:
            if create:
                raise
            yield None
            return
        try:
            info = os.fstat(folder)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('snapshot folder must be private')
            yield folder
        finally:
            os.close(folder)

    def _list(self, folder):
        rows = []
        with os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if index >= 256:
                    raise ValueError('snapshot directory entry limit reached')
                if not NAME.fullmatch(entry.name):
                    continue
                info = entry.stat(follow_symlinks=False)
                rows.append({'id': entry.name, 'mtime': int(info.st_mtime),
                             'fileEligible': stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                             and not info.st_mode & 0o077 and 0 < info.st_size <= LIMIT})
        return sorted(rows, key=lambda row: (row['mtime'], row['id']), reverse=True)

    def list(self):
        with self._folder() as folder:
            return [] if folder is None else self._list(folder)

    def _archive(self, raw):
        with self._folder(create=True) as folder:
            if len(self._list(folder)) >= MAX_SNAPSHOTS:
                raise ValueError('snapshot limit reached; archive copies manually before retrying')
            name = 'snap-' + uuid.uuid4().hex + '.json'
            with _stage(folder, raw) as temp:
                os.link(temp, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
                os.fsync(folder)
            return name

    def create(self):
        with settings_lock(self.runtime, exclusive=True):
            _no_live_shell()
            raw, _ = _read(self.fd, SETTINGS)
            parse(raw)
            return self._archive(raw)

    def _plan(self, name, groups):
        if not NAME.fullmatch(name) or not groups or len(groups) != len(set(groups)) or set(groups) - GROUPS.keys():
            raise ValueError('invalid snapshot or groups')
        with self._folder() as folder:
            if folder is None:
                raise ValueError('no snapshots')
            source, _ = _read(folder, name, private=True)
        raw, stamp = _read(self.fd, SETTINGS)
        current, saved = parse(raw), parse(source)
        changed = {}
        for group in sorted(groups):
            for key in GROUPS[group]:
                if key not in saved:
                    continue
                if not _valid(key, saved[key]):
                    raise ValueError('invalid selected field: ' + key)
                if key not in current or type(current[key]) != type(saved[key]) or current[key] != saved[key]:
                    changed[key] = saved[key]
        token = hashlib.sha256(json.dumps([name, sorted(groups), hashlib.sha256(raw).hexdigest(),
                                           hashlib.sha256(source).hexdigest()]).encode('ascii')).hexdigest()
        plan = {'changed': sorted(changed), 'token': token}
        if not changed:
            # A no-op publishes nothing and preserves the original inode.
            return plan, raw, stamp, raw
        # Keep untouched data byte-for-byte, including Korean UTF-8 text,
        # numeric lexemes, unknown fields and original formatting.
        del current, saved
        payload = _replace_fields(raw, changed)
        parse(payload)
        return plan, raw, stamp, payload

    def preview(self, name, groups):
        return self._plan(name, groups)[0]

    def restore(self, name, groups, token):
        with settings_lock(self.runtime, exclusive=True):
            _no_live_shell()
            plan, raw, stamp, payload = self._plan(name, groups)
            if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{64}', token) or not hmac.compare_digest(plan['token'], token):
                raise ValueError('preview is stale; preview again')
            if not plan['changed']:
                return {'changed': [], 'before': None}
            with _stage(self.fd, payload) as temp:
                before = self._archive(raw)
                _no_live_shell()
                if _read(self.fd, SETTINGS) != (raw, stamp):
                    raise ValueError('settings changed; original preserved')
                os.replace(temp, SETTINGS, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                os.fsync(self.fd)
            return {'changed': plan['changed'], 'before': before}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('list')
    actions.add_parser('create')
    for action in ('preview', 'restore'):
        sub = actions.add_parser(action)
        sub.add_argument('snapshot')
        sub.add_argument('groups', nargs='+', choices=tuple(GROUPS))
        if action == 'restore':
            sub.add_argument('--token', required=True)
            sub.add_argument('--apply', required=True, action='store_true')
    args = parser.parse_args(argv)
    store = None
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError('run as the ordinary desktop user')
        config = Path(os.environ.get('XDG_CONFIG_HOME', ''))
        if not config.is_absolute():
            config = Path.home() / '.config'
        store = Store(config, os.environ.get('XDG_RUNTIME_DIR', ''))
        if args.action == 'list':
            result = store.list()
        elif args.action == 'create':
            result = {'id': store.create()}
        elif args.action == 'preview':
            result = store.preview(args.snapshot, args.groups)
        else:
            result = store.restore(args.snapshot, args.groups, args.token)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RecursionError) as error:
        print('설정 스냅샷 작업을 완료하지 못했습니다: ' + str(error), file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()


if __name__ == '__main__':
    sys.exit(main())
