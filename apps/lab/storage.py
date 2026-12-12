# SPDX-License-Identifier: MIT
"""Atomic private state; never writes an installed app or icon theme."""
from contextlib import contextmanager
from pathlib import Path
import fcntl
import hashlib
import json
import math
import os
import re
import stat
import errno
import uuid

from .catalog import xdg_path
from .file_io import read_regular
from .icon_renderer import validate_rendered_svg


class LabError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


MAX_JSON_DEPTH = 64


def too_deep(value, limit=MAX_JSON_DEPTH):
    """Bound JSON depth without allocating a stack proportional to its width."""
    # Keep one iterator per level, not a tuple for every pending child.
    # An empty container at the depth limit is still valid.
    stack = [iter((value,))]
    while stack:
        for item in stack[-1]:
            if len(stack) > limit:
                return True
            if isinstance(item, dict):
                stack.append(iter(item.values()))
                break
            if isinstance(item, list):
                stack.append(iter(item))
                break
        else:
            stack.pop()
    return False


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate app-lab state key.")
        result[key] = value
    return result


def _reject_constant(token):
    raise ValueError("Nonstandard JSON constant.")


def _finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("Nonfinite JSON number.")
    return value


def _validate_strings(value):
    # Depth is checked first; walk keys and values without a wide work queue.
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _validate_strings(item)
    elif isinstance(value, list):
        for item in value:
            _validate_strings(item)


def strict_json(text):
    """Use the same unambiguous UTF-8 JSON boundary for requests and state."""
    value = json.loads(text, object_pairs_hook=_unique_object,
                       parse_constant=_reject_constant, parse_float=_finite_float)
    if too_deep(value):
        raise ValueError("JSON nesting limit.")
    _validate_strings(value)
    return value


def checked_path(path):
    # XDG anchors are resolved once by Store. Below that anchor our own folder
    # names must never redirect reads, mkdir, chmod, or writes through a link.
    for ancestor in (*reversed(path.parents), path):
        if ancestor.is_symlink():
            raise LabError("storage-path", "실험실 저장 경로가 링크로 바뀌었습니다. 기존 파일은 유지했습니다.")
    return path


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private_dir(path, *, durable=False):
    checked_path(path)
    # Remember newly created directory links before mkdir. Sync their
    # parents from the leaf towards the existing ancestor.
    missing = []
    if durable:
        current = path
        while not current.exists():
            missing.append(current)
            current = current.parent
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.is_dir():
        raise LabError("storage-path", "실험실 저장 폴더를 사용할 수 없습니다.")
    path.chmod(0o700)
    for created in missing:
        _sync_directory(created.parent)
    return path


def _entry_stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _named_stamp(directory, name):
    try:
        return _entry_stamp(os.stat(name, dir_fd=directory, follow_symlinks=False))
    except FileNotFoundError:
        return None


def _check_write_parent(path, directory):
    checked_path(path.parent)
    if not os.path.samestat(os.fstat(directory), path.parent.lstat()):
        raise OSError(errno.ESTALE, 'App Lab storage directory changed', path.parent)


def atomic_write(path, data, *, durable=True):
    private_dir(path.parent, durable=durable)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        _check_write_parent(path, directory)
        previous = _named_stamp(directory, path.name)
        if previous is not None and not stat.S_ISREG(previous[2]):
            raise LabError("storage-path", "실험실 저장 파일을 사용할 수 없습니다.")
        name = '.pending-' + uuid.uuid4().hex
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        published = False
        written = None
        try:
            with os.fdopen(fd, "wb", closefd=False) as stream:
                stream.write(data)
                stream.flush()
                written = _entry_stamp(os.fstat(fd))
                if durable:
                    os.fsync(fd)
            _check_write_parent(path, directory)
            if (_entry_stamp(os.fstat(fd)) != written or _named_stamp(directory, name) != written
                    or _named_stamp(directory, path.name) != previous):
                raise OSError(errno.ESTALE, 'App Lab storage entry changed before publication', path)
            if previous is None:
                # Exclusive first publication cannot overwrite a file that
                # appeared after preflight, or resolve a substituted stage.
                os.link(f'/proc/self/fd/{fd}', path.name, dst_dir_fd=directory,
                        follow_symlinks=True)
                published = True
                linked = _entry_stamp(os.fstat(fd))
                if (linked[:-1] != written[:-1] or _named_stamp(directory, name) != linked
                        or _named_stamp(directory, path.name) != linked):
                    if durable:
                        os.fsync(directory)
                    raise OSError(errno.ESTALE, 'App Lab initial publication changed', path)
                os.unlink(name, dir_fd=directory)
            else:
                # Existing state is serialized by Store.locked(). This check
                # is not a compare-and-swap against noncooperating writers.
                os.replace(name, path.name, src_dir_fd=directory, dst_dir_fd=directory)
                published = True
            # Link/unlink/rename change ctime; capture the published stamp.
            receipt = _entry_stamp(os.fstat(fd))
            if durable:
                os.fsync(directory)
            _check_write_parent(path, directory)
            if receipt[:-1] != written[:-1] or _named_stamp(directory, path.name) != receipt:
                raise OSError(errno.ESTALE, 'App Lab storage publication changed', path)
        finally:
            try:
                # Never unlink a replacement or remove a successfully published file.
                if not published:
                    named = _named_stamp(directory, name)
                    if (named is not None and named[:2] == _entry_stamp(os.fstat(fd))[:2]
                            and (written is None or named == written)):
                        os.unlink(name, dir_fd=directory)
            finally:
                os.close(fd)
    finally:
        os.close(directory)


class Store:
    def __init__(self, environment=None):
        env = os.environ if environment is None else environment
        home = Path(env.get("HOME") or Path.home())
        self.root = xdg_path(env, "XDG_DATA_HOME", home / ".local/share").resolve() / "marshmallow/app-lab"
        self.cache = xdg_path(env, "XDG_CACHE_HOME", home / ".cache").resolve() / "marshmallow/app-lab"
        self.path = self.root / "state.json"

    @contextmanager
    def locked(self):
        private_dir(self.root, durable=True)
        directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            # A renamed state.lock must not allow a second current helper
            # to acquire an independent lock in the same storage directory.
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise LabError("storage-busy", "다른 실험실 작업이 설정을 저장 중입니다. 잠시 뒤 다시 시도해 주세요.") from error
            if not os.path.samestat(os.fstat(directory), self.root.lstat()):
                raise LabError("storage-path", "실험실 저장 폴더가 변경되었습니다.")
            # Retain the legacy file lock for older running helpers. Open it
            # relative to the pinned directory, never a newly resolved path.
            fd = os.open("state.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                         0o600, dir_fd=directory)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise LabError("storage-path", "실험실 잠금 파일을 사용할 수 없습니다. 기존 파일은 유지했습니다.")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as error:
                    raise LabError("storage-busy", "다른 실험실 작업이 설정을 저장 중입니다. 잠시 뒤 다시 시도해 주세요.") from error
                if (not os.path.samestat(os.fstat(directory), self.root.lstat())
                        or not os.path.samestat(os.fstat(fd), os.stat("state.lock", dir_fd=directory, follow_symlinks=False))):
                    raise LabError("storage-path", "실험실 잠금 파일 또는 저장 폴더가 변경되었습니다.")
                yield
            finally:
                os.close(fd)
        finally:
            os.close(directory)


    def read(self):
        checked_path(self.path)
        try:
            state = strict_json(read_regular(self.path, 2 * 1024 * 1024).decode("utf-8"))
        except FileNotFoundError:
            return {"version": 1, "icons": {}, "profiles": {}}
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            raise LabError("state-invalid", "저장된 실험실 설정을 읽을 수 없습니다. 기존 파일은 유지했습니다.") from exc
        if not isinstance(state, dict) or state.get("version") != 1 or type(state.get("version")) is not int:
            raise LabError("state-version", "다른 버전의 실험실 설정입니다. 파일을 바꾸지 않았습니다.")
        if any(not isinstance(state.get(key), dict) or len(state[key]) > 4096 for key in ("icons", "profiles")):
            raise LabError("state-invalid", "저장된 실험실 설정 형식을 확인해 주세요.")
        return state

    def write(self, state):
        try:
            if too_deep(state):
                raise ValueError("JSON nesting limit.")
            raw = json_bytes(state)
        except (ValueError, TypeError, RecursionError) as exc:
            raise LabError("state-invalid", "실험실 설정 형식을 확인해 주세요. 기존 파일은 유지했습니다.") from exc
        if len(raw) > 2 * 1024 * 1024 or any(len(state[key]) > 4096 for key in ("icons", "profiles")):
            raise LabError("state-full", "앱 설정 저장 공간이 가득 찼습니다. 사용하지 않는 프로필을 원복해 주세요.")
        atomic_write(self.path, raw)

    def icon_path(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
            raise LabError("invalid-token", "아이콘을 다시 미리 본 뒤 적용해 주세요.")
        return checked_path(self.root / "icons" / (token + ".svg"))

    def collect_icons(self, state):
        """Only after committing state, remove unused generated hash files."""
        keep = {record["token"] for record in state["icons"].values()
                if isinstance(record, dict) and isinstance(record.get("token"), str)}
        try:
            folder = checked_path(self.root / "icons")
            for path in folder.glob("*.svg"):
                if re.fullmatch(r"[0-9a-f]{64}\.svg", path.name) and path.stem not in keep and not path.is_symlink():
                    path.unlink()
        except (OSError, LabError):
            # A committed setting remains successful if a stale asset cannot be
            # collected. A subsequent apply/reset retries this bounded cleanup.
            pass

    def icon_url(self, record):
        if not isinstance(record, dict):
            return ""
        try:
            path = self.icon_path(record.get("token"))
            content = read_regular(path, 4 * 1024 * 1024)
            if digest(content) != record.get("sha256"):
                return ""
            validate_rendered_svg(content)
            return path.as_uri()
        except (OSError, ValueError):
            return ""
