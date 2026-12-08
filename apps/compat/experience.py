# SPDX-License-Identifier: MIT
"""Bounded private per-registration observations; never infer app compatibility."""
from dataclasses import asdict
import hashlib
import json
import os
import re
import stat
import sys
import time
import uuid

from .core import CompatError

LIMIT = 20
MAX_BYTES = 32768
ID = re.compile(r'[0-9a-f]{32}')
DIGEST = re.compile(r'[0-9a-f]{64}')
VERDICTS = ('untested', 'works', 'partial', 'fails')


def plan_digest(plan):
    data = asdict(plan)
    # Preserve legacy observations for plans without custom launch settings.
    for key in ("arguments", "cwd", "python_venv"):
        if not data.get(key):
            data.pop(key, None)
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True,
                                     separators=(',', ':')).encode('ascii')).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompatError('Duplicate experience field.')
        result[key] = value
    return result


def valid_row(row):
    return (isinstance(row, dict) and set(row) == {'id', 'plan', 'ended_at', 'duration_ms', 'returncode', 'verdict'}
            and isinstance(row['id'], str) and ID.fullmatch(row['id'])
            and isinstance(row['plan'], str) and DIGEST.fullmatch(row['plan'])
            and type(row['ended_at']) is int and 0 <= row['ended_at'] <= 253402300799
            and type(row['duration_ms']) is int and 0 <= row['duration_ms'] <= 2**53 - 1
            and type(row['returncode']) is int and -255 <= row['returncode'] <= 255
            and isinstance(row['verdict'], str) and row['verdict'] in VERDICTS)


class History:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def directory(fd, create=False):
        if create:
            try:
                os.mkdir('.experience', 0o700, dir_fd=fd)
                os.fsync(fd)
            except FileExistsError:
                pass
        try:
            child = os.open('.experience', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            return None
        info = os.fstat(child)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            os.close(child)
            raise CompatError('Experience folder must be private (0700).')
        return child

    @staticmethod
    def name(app_id):
        if not isinstance(app_id, str) or not ID.fullmatch(app_id):
            raise CompatError('Invalid app ID.')
        return app_id + '.json'

    @staticmethod
    def read(fd, name):
        try:
            child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            return []
        try:
            with os.fdopen(child, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > MAX_BYTES):
                    raise CompatError('Invalid experience file.')
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise CompatError('Experience file too large.')
            data = json.loads(raw, object_pairs_hook=unique_object)
            if (not isinstance(data, dict) or set(data) != {'version', 'runs'} or type(data['version']) is not int
                    or data['version'] != 1 or not isinstance(data['runs'], list) or len(data['runs']) > LIMIT
                    or not all(valid_row(row) for row in data['runs'])
                    or len({row['id'] for row in data['runs']}) != len(data['runs'])):
                raise CompatError('Invalid experience data.')
            return data['runs']
        except (OSError, ValueError, UnicodeError, RecursionError) as exc:
            raise CompatError('Cannot read experience data; not overwritten.') from exc

    @staticmethod
    def publish(fd, name, rows):
        temp = '.tmp-' + uuid.uuid4().hex
        created = False
        try:
            child = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                            0o600, dir_fd=fd)
            created = True
            with os.fdopen(child, 'wb') as stream:
                stream.write(json.dumps({'version': 1, 'runs': rows}, separators=(',', ':')).encode('ascii'))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
            created = False
            os.fsync(fd)
        finally:
            if created:
                os.unlink(temp, dir_fd=fd)

    def _access(self, app_id, operation, *, write=False, create=False):
        name = self.name(app_id)
        if write and os.geteuid() == 0:
            raise CompatError('Do not change experience data as root.')
        fd = self.store.open_dir()
        if fd is None:
            raise CompatError('App not registered.')
        try:
            if write:
                self.store.lock_write(fd)
            self.store.read(fd, app_id)
            child = self.directory(fd, create=create)
            try:
                return operation(child, name)
            finally:
                if child is not None:
                    os.close(child)
        except OSError as exc:
            raise CompatError('Cannot access private experience data.') from exc
        finally:
            os.close(fd)

    def append(self, app_id, digest, code, duration_ms):
        row = {'id': uuid.uuid4().hex, 'plan': digest, 'ended_at': int(time.time()),
               'duration_ms': duration_ms, 'returncode': code, 'verdict': 'untested'}
        if not valid_row(row):
            raise CompatError('Invalid invocation observation.')
        def change(fd, name):
            rows = self.read(fd, name)
            self.publish(fd, name, ([row] + rows)[:LIMIT])
            return row
        return self._access(app_id, change, write=True, create=True)

    def rate(self, app_id, run_id, verdict):
        if not isinstance(run_id, str) or not ID.fullmatch(run_id) or not isinstance(verdict, str) or verdict not in VERDICTS:
            raise CompatError('Invalid run or verdict.')
        def change(fd, name):
            rows = self.read(fd, name) if fd is not None else []
            for row in rows:
                if row['id'] == run_id:
                    row['verdict'] = verdict
                    self.publish(fd, name, rows)
                    return row
            raise CompatError('Run no longer exists.')
        return self._access(app_id, change, write=True)

    def view(self, app_id):
        rows = self._access(app_id, lambda fd, name: self.read(fd, name) if fd is not None else [])
        current = None
        if rows:
            try:
                current = plan_digest(self.store.plan(app_id))
            except (OSError, CompatError):
                pass
        return {'runs': [dict(row, current_plan=None if current is None else row['plan'] == current) for row in rows],
                'limit': LIMIT, 'verification': 'local-invocation-and-user-report-only'}

    @staticmethod
    def clear_locked(fd, app_id):
        name = History.name(app_id)
        child = History.directory(fd)
        if child is None:
            return
        try:
            History.unlink(child, name)
        finally:
            os.close(child)

    @staticmethod
    def unlink(fd, name):
        if fd is not None:
            try:
                os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                return
            os.fsync(fd)

    def clear(self, app_id):
        self._access(app_id, self.unlink, write=True)
        return {'id': app_id, 'cleared': True}


def recorded_execute(store, app_id, plan, executor):
    """Record only returned invocations; recording cannot alter the exit code."""
    digest = plan_digest(plan)
    start = time.monotonic_ns()
    code = executor(plan)
    duration = max(0, (time.monotonic_ns() - start) // 1000000)
    try:
        History(store).append(app_id, digest, code, duration)
    except (OSError, CompatError):
        # Best effort; never retry execution or claim recording succeeded.
        try:
            print('Mallow Compat: local experience record not saved.', file=sys.stderr)
        except OSError:
            pass
    return code
