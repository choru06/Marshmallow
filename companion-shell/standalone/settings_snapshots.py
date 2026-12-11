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
MAX_DIRECTORY_ENTRIES = 256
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
    # Inspect the inode without opening an unexpected device or FIFO.
    pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder)
    try:
        info = os.fstat(pinned)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > LIMIT
                or info.st_mode & (0o077 if private else 0o022)):
            raise ValueError('unsafe settings file')
        stamp = _stamp(info)
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                if _stamp(os.fstat(fd)) != stamp:
                    raise ValueError('settings changed during read')
                # The observed size is a hint, not a replacement for the byte limit.
                raw = stream.read(min(info.st_size, LIMIT) + 1)
                if len(raw) > info.st_size and len(raw) <= LIMIT:
                    raw += stream.read(LIMIT + 1 - len(raw))
                if (len(raw) > LIMIT or stamp != _stamp(os.fstat(fd))
                        or stamp != _stamp(os.stat(name, dir_fd=folder, follow_symlinks=False))):
                    raise ValueError('settings changed during read')
        finally:
            os.close(fd)
        return raw, stamp
    finally:
        os.close(pinned)


def _verify_stage(folder, name, fd, written):
    if (_stamp(os.fstat(fd)) != written
            or _stamp(os.stat(name, dir_fd=folder, follow_symlinks=False)) != written):
        raise ValueError('staged settings changed')


def _sync_published(folder, name, fd, written):
    # Publication and cleanup can change ctime, but not the content stamp.
    # Sync even if observing the new receipt fails after publication.
    try:
        receipt = _stamp(os.fstat(fd))
    finally:
        os.fsync(folder)
    if (receipt[:4] != written[:4] or receipt[5] != written[5]
            or _stamp(os.fstat(fd)) != receipt
            or _stamp(os.stat(name, dir_fd=folder, follow_symlinks=False)) != receipt):
        raise ValueError('published settings changed')
    return receipt


@contextmanager
def _stage(folder, raw):
    name = '.stage-' + uuid.uuid4().hex
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=folder)
    removed = False

    def remove():
        nonlocal removed
        if removed:
            return
        removed = True
        try:
            named = os.stat(name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return
        if not os.path.samestat(os.fstat(fd), named):
            raise ValueError('staged settings replaced; not removed')
        os.unlink(name, dir_fd=folder)

    try:
        with os.fdopen(fd, 'wb', closefd=False) as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(raw)
            stream.flush()
            written = _stamp(os.fstat(fd))
            os.fsync(fd)
        _verify_stage(folder, name, fd, written)
        yield name, fd, written, remove
    finally:
        try:
            remove()
        finally:
            os.close(fd)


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
        self.config = Path(config)
        if not self.config.is_absolute():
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

    def _verify_config(self):
        info = os.fstat(self.fd)
        if (not os.path.samestat(info, self.config.lstat())
                or info.st_uid != os.getuid() or info.st_mode & 0o022):
            raise ValueError('config directory changed')

    def _verify_folder(self, folder):
        self._verify_config()
        info = os.fstat(folder)
        if (not os.path.samestat(info, os.stat(FOLDER, dir_fd=self.fd, follow_symlinks=False))
                or info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError('snapshot directory changed or not private')

    @contextmanager
    def _folder(self, create=False):
        self._verify_config()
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
            self._verify_folder(folder)
            yield folder
            self._verify_folder(folder)
        finally:
            os.close(folder)

    def _list(self, folder, *, reserve_entries=0):
        rows = []
        with os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_DIRECTORY_ENTRIES - reserve_entries:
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

    def _check_archive_capacity(self, folder, *, reserve_entries=0, reserve_snapshots=0):
        if len(self._list(folder, reserve_entries=reserve_entries)) > MAX_SNAPSHOTS - reserve_snapshots:
            raise ValueError('snapshot limit reached; archive copies manually before retrying')

    def _archive(self, raw):
        with self._folder(create=True) as folder:
            # Reserve both names: the stage and its published hard link can
            # coexist after a crash. Even that state must remain listable.
            self._check_archive_capacity(folder, reserve_entries=2, reserve_snapshots=1)
            name = 'snap-' + uuid.uuid4().hex + '.json'
            with _stage(folder, raw) as (temp, fd, written, remove):
                # The stage already occupies one slot. Recheck before linking
                # in case a writer outside our settings lock added entries.
                self._check_archive_capacity(folder, reserve_entries=1, reserve_snapshots=1)
                self._verify_folder(folder)
                _verify_stage(folder, temp, fd, written)
                # Use the existing pinned-inode publication pattern. The
                # archive must never link a replacement staging pathname.
                os.link(f'/proc/self/fd/{fd}', name, dst_dir_fd=folder, follow_symlinks=True)
                try:
                    remove()
                finally:
                    receipt = _sync_published(folder, name, fd, written)
                self._check_archive_capacity(folder)
                self._verify_folder(folder)
                info = os.fstat(folder)
                return name, (info.st_dev, info.st_ino), receipt

    def _verify_archive(self, archive):
        name, folder_id, receipt = archive
        with self._folder() as folder:
            if folder is None:
                raise ValueError('rollback snapshot disappeared')
            self._check_archive_capacity(folder)
            info = os.fstat(folder)
            if ((info.st_dev, info.st_ino) != folder_id
                    or _stamp(os.stat(name, dir_fd=folder, follow_symlinks=False)) != receipt):
                raise ValueError('rollback snapshot changed')

    def create(self):
        with settings_lock(self.runtime, exclusive=True):
            _no_live_shell()
            self._verify_config()
            raw, _ = _read(self.fd, SETTINGS)
            parse(raw)
            return self._archive(raw)[0]

    def _plan(self, name, groups):
        if not NAME.fullmatch(name) or not groups or len(groups) != len(set(groups)) or set(groups) - GROUPS.keys():
            raise ValueError('invalid snapshot or groups')
        with self._folder() as folder:
            if folder is None:
                raise ValueError('no snapshots')
            source, _ = _read(folder, name, private=True)
        raw, stamp = _read(self.fd, SETTINGS)
        self._verify_config()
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
            with _stage(self.fd, payload) as (temp, fd, written, remove):
                archive = self._archive(raw)
                _no_live_shell()
                self._verify_config()
                if _read(self.fd, SETTINGS) != (raw, stamp):
                    raise ValueError('settings changed; original preserved')
                self._verify_archive(archive)
                _verify_stage(self.fd, temp, fd, written)
                # Rename still requires a pathname. Recheck the published
                # receipt after syncing; never undo a concurrent replacement.
                os.replace(temp, SETTINGS, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                try:
                    remove()
                finally:
                    _sync_published(self.fd, SETTINGS, fd, written)
                self._verify_archive(archive)
            return {'changed': plan['changed'], 'before': archive[0]}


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
