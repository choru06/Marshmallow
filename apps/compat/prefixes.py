# SPDX-License-Identifier: MIT
"""Explicit, private managed Wine prefix directories; no resident worker."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from .core import CompatError, command, guarded_plan, validate_plan_identity
from .inventory import bounded_query
from .engines import MARKER, read_binding, publish_binding, capture_bundle
from .identity import optional_fingerprint

NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
MAX_ENTRIES = 4096
MAX_WAIT_SECONDS = 30
MARKERS = {"drive_c": "directory", "system.reg": "file", "user.reg": "file"}


def root_path():
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not base.is_absolute():
        raise CompatError("XDG_DATA_HOME은 절대 경로여야 합니다.")
    return base / "marshmallow-compat-prefixes"


def valid_name(name):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise CompatError("환경 이름은 영문·숫자로 시작하는 1~64자의 영문·숫자·밑줄·하이픈이어야 합니다.")
    return name


def private_directory(fd):
    info = os.fstat(fd)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise CompatError("Wine 관리 폴더는 현재 사용자가 소유한 0700 디렉터리여야 합니다.")
    return info


def prefix_state(fd):
    """Empty or layout hints only. Never claims that Wine is ready or idle."""
    # A directory opened before files were created can have a stale readdir
    # boundary on Btrfs. Reopen the pinned directory for the current listing.
    listing = os.open(".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC, dir_fd=fd)
    try:
        with os.scandir(listing) as items:
            if not any(item.name != MARKER for item in items):
                return "empty"
    finally:
        os.close(listing)
    for name, kind in MARKERS.items():
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return "partial-or-unknown"
        if info.st_uid != os.getuid() or (kind == "directory" and not stat.S_ISDIR(info.st_mode)) \
                or (kind == "file" and not stat.S_ISREG(info.st_mode)):
            return "partial-or-unknown"
    return "layout-present"


def wine_environment(path, engine_dir=None):
    env = os.environ.copy()
    for key in ("WINEARCH", "WINELOADER", "WINESERVER", "WINEDLLPATH", "WINEDLLOVERRIDES"):
        env.pop(key, None)
    env["WINEPREFIX"] = path
    if engine_dir:
        env["PATH"] = engine_dir + os.pathsep + env.get("PATH", os.defpath)
    return env


class PrefixManager:
    def __init__(self, root=None, lookup=shutil.which):
        self.root = Path(root) if root is not None else root_path()
        if not self.root.is_absolute():
            raise CompatError("관리 경로는 절대 경로여야 합니다.")
        self.lookup = lookup

    @contextmanager
    def open_root(self, create=False):
        fd = None
        try:
            if create:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            except FileNotFoundError:
                if create:
                    raise
                yield None
                return
            private_directory(fd)
            yield fd
        except OSError as exc:
            raise CompatError("Wine 관리 폴더 작업을 완료하지 못했습니다.") from exc
        finally:
            if fd is not None:
                os.close(fd)

    @staticmethod
    @contextmanager
    def open_prefix(root_fd, name):
        valid_name(name)
        fd = None
        try:
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=root_fd)
            private_directory(fd)
            yield fd
        except OSError as exc:
            raise CompatError("Wine 환경을 열 수 없습니다.") from exc
        finally:
            if fd is not None:
                os.close(fd)

    @staticmethod
    def names(root_fd):
        names = []
        with os.scandir(root_fd) as entries:
            for count, item in enumerate(entries, 1):
                if count > MAX_ENTRIES * 2 + 16:
                    raise CompatError("Wine 관리 폴더 항목이 너무 많습니다.")
                if NAME.fullmatch(item.name):
                    names.append(item.name)
        if len(names) > MAX_ENTRIES:
            raise CompatError("Wine 관리 환경 수가 한도를 초과했습니다.")
        return sorted(names, key=lambda name: (name.casefold(), name))

    def checked_path(self, root_fd, fd, name):
        # Descriptor-relative checks detect ordinary replacement, not all races.
        path = self.root / name
        canonical = path.resolve(strict=True)
        root_info, child_info = os.fstat(root_fd), os.fstat(fd)
        current_root, current_child = self.root.stat(), canonical.stat()
        if ((root_info.st_dev, root_info.st_ino) != (current_root.st_dev, current_root.st_ino)
                or (child_info.st_dev, child_info.st_ino) != (current_child.st_dev, current_child.st_ino)
                or path.is_symlink() or self.root.is_symlink()):
            raise CompatError("Wine 관리 경로가 바뀌었습니다. 다시 확인해 주세요.")
        return str(canonical)

    def list(self):
        with self.open_root() as root_fd:
            if root_fd is None:
                return {"prefixes": [], "invalid_count": 0, "verification": "layout-only"}
            prefixes, invalid = [], 0
            for name in self.names(root_fd):
                try:
                    with self.open_prefix(root_fd, name) as fd:
                        prefixes.append({"name": name, "state": prefix_state(fd)})
                except CompatError:
                    invalid += 1
            return {"prefixes": prefixes, "invalid_count": invalid, "verification": "layout-only"}

    def detail(self, name):
        valid_name(name)
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                return {"name": name, "path": self.checked_path(root_fd, fd, name),
                        "state": prefix_state(fd), "verification": "layout-only"}

    def create(self, name):
        valid_name(name)
        if os.geteuid() == 0:
            raise CompatError("관리자(root) 계정에서는 Wine 환경을 만들지 않습니다.")
        with self.open_root(create=True) as root_fd:
            if len(self.names(root_fd)) >= MAX_ENTRIES:
                raise CompatError("Wine 환경 수가 한도에 도달했습니다.")
            try:
                os.mkdir(name, mode=0o700, dir_fd=root_fd)
            except FileExistsError as exc:
                raise CompatError("같은 이름의 환경이 이미 있습니다. 기존 데이터를 보존했습니다.") from exc
            with self.open_prefix(root_fd, name) as fd:
                path = self.checked_path(root_fd, fd, name)
                os.fsync(fd)
                os.fsync(root_fd)
                return {"name": name, "path": path, "state": "empty",
                        "verification": "directory-created"}

    def plan_bind(self, name, bin_dir):
        """Read-only preview; a matching snapshot is required by GUI approval."""
        valid_name(name)
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                return self.build_bind_plan(root_fd, fd, name, bin_dir)

    def build_bind_plan(self, root_fd, fd, name, bin_dir):
        if prefix_state(fd) != "empty":
            raise CompatError("비어 있는 새 환경에만 엔진을 연결할 수 있습니다.")
        path = self.checked_path(root_fd, fd, name)
        if read_binding(root_fd, self.root, name, path, fd) is not None:
            raise CompatError("Wine 엔진이 이미 연결되어 있습니다.")
        folder, entries = capture_bundle(bin_dir)
        identity = optional_fingerprint(path, True)
        if identity is None:
            raise CompatError("Wine 환경 식별 정보를 확인하지 못했습니다.")
        return (path, identity, folder, entries)

    def bind(self, name, bin_dir, *, expected_plan=None):
        valid_name(name)
        if os.geteuid() == 0:
            raise CompatError("관리자(root) 계정에서는 Wine 엔진을 연결하지 않습니다.")
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise CompatError("Wine 환경 작업이 진행 중입니다.") from exc
                if prefix_state(fd) != "empty":
                    raise CompatError("비어 있는 새 환경에만 엔진을 연결할 수 있습니다.")
                path = self.checked_path(root_fd, fd, name)
                if expected_plan is not None:
                    current = self.build_bind_plan(root_fd, fd, name, bin_dir)
                    if current != expected_plan:
                        raise CompatError("Wine 엔진 연결 계획이 변경되었습니다. 다시 확인해 주세요.")
                binding = publish_binding(root_fd, self.root, name, path, fd, bin_dir,
                                          expected_plan=expected_plan)
                return {"name": name, **binding.public()}

    def engine(self, name):
        valid_name(name)
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                path = self.checked_path(root_fd, fd, name)
                binding = read_binding(root_fd, self.root, name, path, fd)
                return {"name": name, **(binding.public() if binding else {
                    "engine": "system-path", "verification": "not-queried", "version": None})}

    def version(self, name, runner=bounded_query):
        """Explicit bounded version query, not proof of a coherent ABI."""
        valid_name(name)
        if os.geteuid() == 0:
            raise CompatError("관리자(root) 계정에서는 Wine 버전을 조회하지 않습니다.")
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise CompatError("Wine 환경 작업이 진행 중입니다.") from exc
                path = self.checked_path(root_fd, fd, name)
                binding = read_binding(root_fd, self.root, name, path, fd)
                binary = binding.binary("wine") if binding else command("wine", self.lookup)
                plan = guarded_plan("wine", "query-version", (binary, "--version"),
                                    (("WINEPREFIX", path),), prefix=path)
                if binding:
                    plan = binding.decorate(plan)
                validate_plan_identity(plan)
                env = wine_environment(path, plan.wine_engine_dir)
                env.update(dict(plan.environment))
                status, output = runner(plan.argv, timeout=4, limit=4096, env=env)
                validate_plan_identity(plan)
                if self.checked_path(root_fd, fd, name) != path:
                    raise CompatError("Wine 환경이 변경되었습니다.")
                version = output.strip(" \r\n") if status == "ok" else None
                if status == "ok" and not re.fullmatch(r"wine-[0-9][A-Za-z0-9._+~() /-]{0,155}", version):
                    status, version = "unrecognized-version", None
                return {"name": name, "status": status, "version": version,
                        "verification": "reported-version-only"}

    def build_init_plan(self, root_fd, fd, name):
        if prefix_state(fd) != "empty":
            raise CompatError("비어 있는 새 환경만 초기화할 수 있습니다. 기존 데이터는 변경하지 않습니다.")
        path = self.checked_path(root_fd, fd, name)
        binding = read_binding(root_fd, self.root, name, path, fd)
        binary = binding.binary("wineboot") if binding else command("wineboot", self.lookup)
        plan = guarded_plan("wine", "initialize-prefix", (binary, "--init"),
                            (("WINEPREFIX", path),), prefix=path)
        if binding:
            plan = binding.decorate(plan)
        validate_plan_identity(plan)
        return plan

    def plan_init(self, name):
        valid_name(name)
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                return self.build_init_plan(root_fd, fd, name)

    def initialize(self, name, *, expected_plan=None):
        valid_name(name)
        if os.geteuid() == 0:
            raise CompatError("관리자(root) 계정에서는 Wine 환경을 초기화하지 않습니다.")
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                try:
                    # Locks cooperating Mallow Compat invocations only. Does not
                    # establish exclusive ownership against Wine or other tools.
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise CompatError("이 환경의 초기화가 이미 진행 중입니다.") from exc
                plan = self.build_init_plan(root_fd, fd, name)
                if expected_plan is not None and plan != expected_plan:
                    raise CompatError("Wine 초기화 계획이 변경되었습니다. 다시 확인해 주세요.")
                validate_plan_identity(plan)
                if prefix_state(fd) != "empty" or self.checked_path(root_fd, fd, name) != dict(plan.environment)["WINEPREFIX"]:
                    raise CompatError("초기화 대상을 다시 확인해 주세요.")
                env = wine_environment(dict(plan.environment)["WINEPREFIX"], plan.wine_engine_dir)
                env.update(dict(plan.environment))
                try:
                    result = subprocess.run(plan.argv, env=env, shell=False, check=False)
                except OSError as exc:
                    raise CompatError("Wine 초기화 명령을 시작하지 못했습니다.") from exc
                state = prefix_state(fd)
                return {"name": name, "returncode": result.returncode, "state": state,
                        "verification": "invocation-returned",
                        "warning": "초기화 명령 결과와 파일 구조만 확인했습니다. 앱 실행 가능 상태는 미검증입니다."}


    def wait(self, name, seconds=4, runner=bounded_query):
        """Wait for the selected system wineserver, with no kill/stop command.

        A zero exit is a momentary upstream observation, not proof that an
        external writer cannot start or that a prefix is safe to back up.
        """
        valid_name(name)
        if type(seconds) is not int or not 1 <= seconds <= MAX_WAIT_SECONDS:
            raise CompatError("대기 시간은 1~30초 정수여야 합니다.")
        if os.geteuid() == 0:
            raise CompatError("관리자(root) 계정에서는 Wine 환경을 조회하지 않습니다.")
        with self.open_root() as root_fd:
            if root_fd is None:
                raise CompatError("Wine 관리 환경이 없습니다.")
            with self.open_prefix(root_fd, name) as fd:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return {"name": name, "status": "managed-invocation-active",
                            "verification": "cooperative-lock-only", "safe_to_backup": False}
                if prefix_state(fd) != "layout-present":
                    return {"name": name, "status": "layout-not-confirmed",
                            "verification": "not-queried", "safe_to_backup": False}
                path = self.checked_path(root_fd, fd, name)
                binding = read_binding(root_fd, self.root, name, path, fd)
                binary = binding.binary("wineserver") if binding else command("wineserver", self.lookup)
                plan = guarded_plan("wine", "wait-server", (binary, "--wait"),
                                    (("WINEPREFIX", path),), prefix=path)
                if binding:
                    plan = binding.decorate(plan)
                validate_plan_identity(plan)
                env = wine_environment(path, plan.wine_engine_dir)
                env.update(dict(plan.environment))
                status, _ = runner(plan.argv, timeout=seconds, env=env)
                validate_plan_identity(plan)
                if self.checked_path(root_fd, fd, name) != path or prefix_state(fd) != "layout-present":
                    raise CompatError("대기 중 Wine 환경이 바뀌었습니다.")
                return {"name": name, "status": "wait-returned" if status == "ok" else status,
                        "verification": "bound-wineserver-invocation-only" if binding else "system-wineserver-invocation-only",
                        "safe_to_backup": False,
                        "warning": "선택된 wineserver 대기 결과입니다. 외부 실행·다른 엔진·새로운 쓰기를 배제하지 않습니다."}


def managed_location(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise CompatError("Wine 실행 환경을 확인해 주세요.")
    path = Path(value)
    manager = PrefixManager()
    try:
        canonical_root = manager.root.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise CompatError("Wine 관리 경로를 확인할 수 없습니다.") from exc
    if path in (canonical_root, manager.root):
        raise CompatError("Wine 관리 폴더 자체가 아닌 개별 환경을 선택해 주세요.")
    if canonical_root not in path.parents and manager.root not in path.parents:
        return None, None
    if path.parent != canonical_root and path.parent != manager.root:
        raise CompatError("관리 환경 자체를 선택해 주세요. 하위 폴더를 Wine 환경으로 사용할 수 없습니다.")
    return manager, valid_name(path.name)


def managed_binding(value):
    manager, name = managed_location(value)
    if manager is None:
        return None
    with manager.open_root() as root_fd:
        if root_fd is None:
            raise CompatError("Wine 관리 환경이 없습니다.")
        with manager.open_prefix(root_fd, name) as fd:
            path = manager.checked_path(root_fd, fd, name)
            if path != value:
                raise CompatError("Wine 관리 환경이 변경되었습니다.")
            return read_binding(root_fd, manager.root, name, path, fd)


@contextmanager
def managed_launch_guard(value, expected_engine_dir=None):
    """Coordinate with init for our own direct child prefixes only.

    External prefix usage remains backward compatible. A shared flock lasts
    for this immediate invocation, not necessarily all detached Wine children.
    """
    manager, name = managed_location(value)
    if manager is None:
        if expected_engine_dir is not None:
            raise CompatError("연결된 Wine 관리 환경을 확인할 수 없습니다.")
        yield False
        return
    with manager.open_root() as root_fd:
        if root_fd is None:
            raise CompatError("Wine 관리 환경이 없습니다.")
        with manager.open_prefix(root_fd, name) as fd:
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise CompatError("Wine 환경 초기화가 진행 중입니다. 완료 상태를 확인해 주세요.") from exc
            if manager.checked_path(root_fd, fd, name) != value:
                raise CompatError("Wine 관리 환경이 변경되었습니다.")
            if prefix_state(fd) != "layout-present":
                raise CompatError("관리 환경의 초기화 상태를 확인해 주세요. 빈 환경은 prefix init으로 초기화합니다.")
            binding = read_binding(root_fd, manager.root, name, value, fd)
            if (binding.folder if binding else None) != expected_engine_dir:
                raise CompatError("Wine 엔진 선택이 변경되었습니다. 다시 실행 계획을 만들어 주세요.")
            yield True
