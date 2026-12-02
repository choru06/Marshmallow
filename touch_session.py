#!/usr/bin/python3 -B
# SPDX-License-Identifier: MIT
"""Inspect, install, update, remove or recover the optional Marshmallow touch session."""

import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import uuid

sys.dont_write_bytecode = True
from manage import fingerprint, identity, move_new, valid_fingerprint, valid_identity

SOURCE = Path(__file__).resolve().parent
VERSION = "0.1.0"
PRODUCT = "marshmallow-touch"
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
FONT_FILES = ("NanumSquareRoundR.ttf", "NanumSquareRoundB.ttf", "LICENSE-NanumSquareRound.txt")
BUNDLE_FILES = (
    "companion-shell", "native-notifications", "source/dark-palettes.json", "source/palettes.json",
    "apps/__init__.py", "apps/run_app.py", "apps/styles", "apps/lab", "apps/gtk3/gtk.css.in",
    "data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather", "typography/SUIT-Variable.ttf",
    "typography/OFL-SUIT.txt", *("typography/rounded/" + name for name in FONT_FILES),
    "LICENSE", "THIRD_PARTY.md", "touch_session.py", "manage.py", "docs/TOUCH-SESSION.ko.md", "docs/UPDATES.ko.md",
)
RECEIPT = f".{VERSION}.touch-receipt.json"
JOURNAL = f".{VERSION}.touch-transaction.json"
OPTIONS = {"autostart", "desktop-font", "gtk3"}
UNIT_LABELS = {"bundle": "터치 셸", "autostart": "자동 시작", "desktop-font": "사용자 글꼴",
               **{"gtk3-" + flavour: "GTK 3 · " + flavour for flavour in FLAVOURS}}


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def present(path):
    return os.path.lexists(path)


def desktop_entry(start):
    # Exec has two escaping layers, desktop-string unescaping and quoted argv parsing.
    value = str(start)
    if any(c in value for c in "\r\n\t"):
        raise ValueError("자동 시작 파일 경로에 탭이나 줄바꿈을 사용할 수 없습니다.")
    value = "".join("\\" + c if c in '\\"$`' else c for c in value).replace("%", "%%")
    quoted = '"' + value.replace("\\", "\\\\") + '"'
    return ("[Desktop Entry]\nType=Application\nName=Marshmallow Touch\nName[ko]=마시멜로 터치\n"
            f"Exec=/bin/sh {quoted} --run\nOnlyShowIn=KDE;\nTerminal=false\n"
            "Icon=org.marshmallow.launcher\n").encode("utf-8")


def source_contents(path):
    if path.is_symlink() or not path.is_dir():
        return fingerprint(path)
    return {p.name: source_contents(p) for p in sorted(path.iterdir())
            if p.name != "__pycache__" and p.suffix not in {".pyc", ".pyo"}}


class Layout:
    def __init__(self, data, config):
        self.data, self.config = data, config
        self.base = data / PRODUCT
        self.bundle = self.base / VERSION
        self.autostart = config / "autostart/org.marshmallow.touch.desktop"
        self.fonts = data / "fonts/MarshmallowRounded"
        self.receipt = self.base / RECEIPT
        self.journal = self.base / JOURNAL
        self.start = self.bundle / "companion-shell/start.sh"
        self.targets = {"bundle": self.bundle, "desktop-font": self.fonts,
                        "autostart": self.autostart, "receipt": self.receipt}
        for flavour in FLAVOURS:
            self.targets["gtk3-" + flavour] = data / f"themes/Marshmallow-{flavour}"


def content_item(payload):
    if isinstance(payload, bytes):
        return hashlib.sha256(payload).hexdigest()
    if isinstance(payload, Path):
        return source_contents(payload)
    result = {}
    for relative, path in payload.items():
        dst = result
        pieces = Path(relative).parts
        for part in pieces[:-1]:
            dst = dst.setdefault(part, {})
        dst[pieces[-1]] = source_contents(path)
    return result


def content_paths(contents, prefix="."):
    """Flatten an inventory without treating every changed parent as a change."""
    yield prefix, None if isinstance(contents, dict) else contents
    if isinstance(contents, dict):
        for name, child in contents.items():
            yield from content_paths(child, name if prefix == "." else prefix + "/" + name)


def source_item(payload):
    """Only source-backed paths own modes; generated parents retain umask semantics."""
    contents = content_item(payload)
    modes = {}
    paths = {".": payload} if isinstance(payload, Path) else payload if isinstance(payload, dict) else {}
    for relative, source in paths.items():
        tree = contents
        if relative != ".":
            for part in Path(relative).parts:
                tree = tree[part]
        for child, _ in content_paths(tree):
            name = relative if child == "." else child if relative == "." else relative + "/" + child
            path = source if child == "." else source / child
            modes[name] = path.lstat().st_mode & 0o7777
    return {"contents": contents, "modes": modes}


def matches_source(item, source):
    return (item["contents"] == source["contents"]
            and all(item["modes"].get(path) == mode for path, mode in source["modes"].items()))


def changes_between(before, after):
    old, new = dict(content_paths(before["contents"])), dict(content_paths(after["contents"]))
    common = old.keys() & new.keys()
    return {
        "add": sorted(new.keys() - old.keys()),
        "modify": sorted(path for path in common if old[path] != new[path]),
        "remove": sorted(old.keys() - new.keys()),
        "permission": sorted(path for path in common if path in after["modes"]
                             and before["modes"].get(path) != after["modes"][path]),
    }


def format_changes(before, after, details, *, limit=None):
    labels = {"add": "추가", "modify": "수정", "remove": "제거", "permission": "권한"}
    changes = changes_between(before, after)
    lines = ["  변경 내역: " + " · ".join(f"{labels[kind]} {len(paths)}" for kind, paths in changes.items())]
    if details:
        entries = []
        for kind, paths in changes.items():
            for path in paths:
                suffix = (f" ({before['modes'][path]:04o} → {after['modes'][path]:04o})"
                          if kind == "permission" else "")
                entries.append(f"    {labels[kind]} {json.dumps(path, ensure_ascii=False)}{suffix}")
        lines.extend(entries if limit is None else entries[:limit])
        if limit is not None and len(entries) > limit:
            lines.append(f"    그 밖의 변경 {len(entries) - limit}개")
    return "\n".join(lines)


def print_changes(before, after, details):
    print(format_changes(before, after, details))


def signature(path):
    """Track the permission bits as well as file names and contents."""
    modes = {".": path.lstat().st_mode & 0o7777}
    contents = fingerprint(path)
    if isinstance(contents, dict):
        for child in path.rglob("*"):
            modes[child.relative_to(path).as_posix()] = child.lstat().st_mode & 0o7777
    return {"identity": identity(path), "contents": contents, "modes": modes}


def recorded(item):
    """The receipt outlives a restored or migrated home, where device and inode numbers change."""
    return {"contents": item["contents"], "modes": item["modes"]}


def valid_item(item, *, transaction=False):
    """Validate every recorded file and mode before recovery changes the disk."""
    if (not isinstance(item, dict) or set(item) - {"identity"} != {"contents", "modes"}
            or not valid_fingerprint(item["contents"]) or not isinstance(item["modes"], dict)
            or ((transaction or "identity" in item) and not valid_identity(item.get("identity")))):
        return False

    def paths(contents, prefix="."):
        yield prefix
        if isinstance(contents, dict):
            for name, child in contents.items():
                yield from paths(child, name if prefix == "." else prefix + "/" + name)

    return (set(item["modes"]) == set(paths(item["contents"]))
            and all(type(mode) is int and 0 <= mode <= 0o7777 for mode in item["modes"].values()))


def verify_installed(path, item):
    actual = recorded(signature(path))
    if actual != recorded(item):
        message = f"설치 이후 내용이나 권한이 변경됐습니다. {path}"
        try:
            message += "\n" + format_changes(item, actual, True, limit=8)
        except (AttributeError, KeyError, TypeError, ValueError):
            # A damaged receipt must still fail closed when its optional
            # diagnostic details cannot be formatted.
            message += "\n설치 기록의 파일 목록이나 권한 정보를 표시할 수 없습니다."
        raise ValueError(message + "\n개인 수정본과 설치 기록을 별도 보관한 뒤 원래 상태로 복원하고 다시 실행하세요.")


class ConfigurationMismatch(ValueError):
    pass


def check_configuration(layout, record, path):
    config = record.get("config")
    if isinstance(config, str) and Path(config).is_absolute() and config != str(layout.config):
        raise ConfigurationMismatch(f"설치 당시 설정 경로와 다릅니다. {path}\n"
                                    "기존 --data-home을 유지하고 다음 설정 경로로 다시 실행하세요: "
                                    + shlex.join(["--config-home", config]))


def require_distribution(layout):
    if SOURCE == layout.bundle:
        raise ValueError("설치된 번들을 업데이트 원본으로 사용할 수 없습니다. "
                         "새로 받은 배포 폴더에서 python3 touch_session.py update를 실행하세요.")


def sources(layout, requested):
    result = {"bundle": {name: SOURCE / name for name in BUNDLE_FILES}}
    if "desktop-font" in requested:
        result["desktop-font"] = {name: SOURCE / "typography/rounded" / name for name in FONT_FILES}
    if "gtk3" in requested:
        for flavour in FLAVOURS:
            result["gtk3-" + flavour] = SOURCE / "apps/gtk3/themes" / ("Marshmallow-" + flavour)
    if "autostart" in requested:
        result["autostart"] = desktop_entry(layout.start)
    return result


def copy_payload(payload, dest):
    if isinstance(payload, bytes):
        dest.write_bytes(payload)
    elif isinstance(payload, dict):
        dest.mkdir()
        for relative, source in payload.items():
            child = dest / relative
            child.parent.mkdir(parents=True, exist_ok=True)
            copy_payload(source, child)
    elif payload.is_dir():
        shutil.copytree(payload, dest, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
    else:
        shutil.copy2(payload, dest, follow_symlinks=False)


def check_parent(path):
    for directory in reversed(path.parents):
        if present(directory) and (directory.is_symlink() or not directory.is_dir()):
            raise ValueError(f"대상 경로의 디렉터리를 확인하세요. {directory}")


def load_receipt(layout):
    if not present(layout.receipt):
        return {}, None
    if layout.receipt.is_symlink() or not layout.receipt.is_file():
        raise ValueError(f"설치 기록이 일반 파일이 아닙니다. {layout.receipt}")
    raw = layout.receipt.read_bytes()
    record = json.loads(raw)
    if isinstance(record, dict) and record.get("format") == "marshmallow-touch-1":
        check_configuration(layout, record, layout.receipt)
    if (not isinstance(record, dict) or record.get("format") != "marshmallow-touch-1"
            or record.get("version") != VERSION or record.get("config") != str(layout.config)
            or not isinstance(record.get("units"), dict)):
        raise ValueError(f"설치 기록이 이 경로와 일치하지 않습니다. {layout.receipt}")
    units = record["units"]
    if ("bundle" not in units or set(units) - (layout.targets.keys() - {"receipt"})
            # Receipts written before this change also carry an "identity" entry, which is ignored.
            or any(not valid_item(item) for item in units.values())):
        raise ValueError(f"예상하지 않은 설치 기록입니다. {layout.receipt}")
    for key, item in units.items():
        path = layout.targets[key]
        check_parent(path)
        verify_installed(path, item)
    return units, raw


def plan(layout, action, flags):
    if action == "update":
        require_distribution(layout)
    units, old_receipt = load_receipt(layout)
    if action == "remove":
        return {}, [key for key in reversed(layout.targets) if key in units], units, old_receipt
    if action in ("update", "status"):
        if not units:
            if action == "update":
                raise ValueError("이 버전의 설치 기록이 없습니다. 먼저 install로 설치하세요.")
            return {}, [], units, old_receipt
        if action == "status" and SOURCE == layout.bundle:
            # The installed bundle intentionally omits optional GTK source trees.
            # Its receipt can still validate every installed unit on its own.
            return {}, [], units, old_receipt
        # The receipt is authoritative: update exactly the installed units, even
        # when an older receipt has only part of the optional GTK theme set.
        installed_options = {key for key in ("autostart", "desktop-font") if key in units}
        if any(key.startswith("gtk3-") for key in units):
            installed_options.add("gtk3")
        changed = {}
        for key, payload in sources(layout, installed_options).items():
            if key not in units:
                continue
            item = source_item(payload)
            if not matches_source(units[key], item):
                changed[key] = (payload, item)
        return changed, list(changed), units, old_receipt
    added = {}
    for key, payload in sources(layout, flags).items():
        path = layout.targets[key]
        check_parent(path)
        item = source_item(payload)
        if key in units:
            if not matches_source(units[key], item):
                raise ValueError(f"배포 원본이 설치된 베타와 다릅니다. 새 배포 폴더에서 update로 갱신하세요. {path}")
            continue
        if present(path):
            raise ValueError(f"같은 이름의 사용자 파일을 보존합니다. {path}")
        added[key] = (payload, item)
    return added, [], units, old_receipt


def store_for(layout, target, token):
    # Stage each unit beside its destination, including on separately mounted XDG trees.
    return layout.targets[target].parent / (".marshmallow-touch-" + token)


def verify_item(path, item):
    if signature(path) != item:
        raise ValueError(f"내용, 권한 또는 파일 식별 정보가 변경됐습니다. {path}")


def stage_item(source, dest, item):
    verify_item(source, item)
    move_new(source, dest)
    try:
        verify_item(dest, item)
    except BaseException:
        move_new(dest, source)
        raise


def remaining(path, item, subpath="."):
    """A committed cleanup can resume after some children have already been removed."""
    info = path.lstat()
    if info.st_mode & 0o7777 != item["modes"].get(subpath):
        raise ValueError(f"임시 파일의 권한이 변경됐습니다. {path}")
    expected = item["contents"]
    if isinstance(expected, dict):
        if path.is_symlink() or not path.is_dir():
            raise ValueError(f"복구 디렉터리 종류가 변경됐습니다. {path}")
        for child in path.iterdir():
            if child.name not in expected:
                raise ValueError(f"추가된 사용자 파일을 보존합니다. {child}")
            child_rel = child.name if subpath == "." else subpath + "/" + child.name
            yield from remaining(child, {"contents": expected[child.name], "modes": item["modes"]}, child_rel)
    elif fingerprint(path) != expected:
        raise ValueError(f"변경된 임시 파일을 보존합니다. {path}")
    yield path, identity(path)


def recover(layout, *, apply=True):
    mark = layout.journal
    if not present(mark):
        return
    if mark.is_symlink() or not mark.is_file():
        raise ValueError(f"확인할 수 없는 복구 기록입니다. {mark}")
    record = json.loads(mark.read_bytes())
    if isinstance(record, dict) and record.get("format") == "marshmallow-touch-transaction-1":
        check_configuration(layout, record, mark)
    if (not isinstance(record, dict) or record.get("format") != "marshmallow-touch-transaction-1"
            or record.get("config") != str(layout.config) or record.get("base") != identity(layout.base)
            or not isinstance(record.get("token"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", record["token"])
            or not isinstance(record.get("steps"), list) or not isinstance(record.get("stores"), dict)
            or not isinstance(record.get("committed"), bool)):
        raise ValueError(f"복구 기록이 이 설치와 일치하지 않습니다. {mark}")
    token, steps = record["token"], record["steps"]
    operations = set()
    for step in steps:
        if (not isinstance(step, dict) or not isinstance(step.get("key"), str)
                or step["key"] not in layout.targets
                or step.get("direction") not in ("add", "remove")
                or not valid_item(step.get("item"), transaction=True)):
            raise ValueError(f"알 수 없는 변경이 기록되어 있습니다. {mark}")
        operation = (step["key"], step["direction"])
        if operation in operations:
            raise ValueError(f"중복된 변경이 기록되어 있습니다. {mark}")
        operations.add(operation)
    stores = {store_for(layout, s["key"], token) for s in steps}
    if (set(record["stores"]) != {str(p) for p in stores}
            or not all(valid_identity(value) for value in record["stores"].values())):
        raise ValueError(f"임시 경로를 검증할 수 없습니다. {mark}")
    for store in stores:
        check_parent(store)
        if present(store) and (store.is_symlink() or not store.is_dir()
                               or identity(store) != record["stores"][str(store)]):
            raise ValueError(f"다른 임시 디렉터리가 생겼습니다. 보존합니다. {store}")
    for store in stores:
        allowed = {str(i) for i, s in enumerate(steps) if store_for(layout, s["key"], token) == store}
        if present(store) and any(p.name not in allowed for p in store.iterdir()):
            raise ValueError(f"임시 디렉터리 안에 별도 파일이 있습니다. {store}")
    if not apply:
        return record
    for i in reversed(range(len(steps))):
        step = steps[i]
        key, item = step["key"], step["item"]
        target = layout.targets[key]
        saved = store_for(layout, key, token) / str(i)
        check_parent(target)
        if not record["committed"]:
            if step["direction"] == "add" and not present(saved):
                stage_item(target, saved, item)
            elif step["direction"] == "remove" and present(saved):
                stage_item(saved, target, item)
    if not record["committed"]:
        # Recovery has finished; cleanup below is independently retryable.
        record["committed"] = True
        publish_update(mark, record)
    for i, step in enumerate(steps):
        saved = store_for(layout, step["key"], token) / str(i)
        if not present(saved):
            continue
        item = step["item"]
        if identity(saved) != item["identity"]:
            raise ValueError(f"다른 파일이 임시 경로에 있습니다. 보존합니다. {saved}")
        for entry, original in list(remaining(saved, item)):
            if identity(entry) != original:
                raise ValueError(f"삭제 전에 파일이 바뀌었습니다. {entry}")
            if entry.is_dir():
                entry.rmdir()
            else:
                entry.unlink()
    for store in stores:
        if present(store):
            store.rmdir()
    mark.unlink()


def publish_update(path, record):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".touch-marker-", delete=False) as handle:
        new = Path(handle.name)
        handle.write(json_bytes(record))
    try:
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)


def transact(layout, added, removed, current, old_receipt):
    token = uuid.uuid4().hex
    stores, steps = {}, []
    units = dict(current)
    if old_receipt is not None:
        previous = signature(layout.receipt)
        if previous["contents"] != content_item(old_receipt):
            raise ValueError(f"실행 중 설치 기록이 변경됐습니다. {layout.receipt}")
    specs = [(k, "remove") for k in removed] + [(k, "add") for k in added]
    if old_receipt is not None:
        specs.append(("receipt", "remove"))
    if added:
        specs.append(("receipt", "add"))
    published = False
    try:
        for i, (key, direction) in enumerate(specs):
            destination = layout.targets[key]
            check_parent(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            store = store_for(layout, key, token)
            if store not in stores:
                store.mkdir(mode=0o700)
                stores[store] = identity(store)
            saved = store / str(i)
            if direction == "remove":
                if key == "receipt":
                    item = previous
                    verify_item(destination, item)
                else:
                    # The journal pins this run's inode. The receipt only vouches for contents.
                    verify_installed(destination, units.pop(key))
                    item = signature(destination)
            else:
                if key == "receipt":
                    payload = json_bytes({"format": "marshmallow-touch-1", "version": VERSION,
                                          "config": str(layout.config), "units": units})
                    expected = source_item(payload)
                else:
                    payload, expected = added[key]
                copy_payload(payload, saved)
                item = signature(saved)
                if not matches_source(item, expected):
                    raise ValueError(f"복사 중 원본이 바뀌었습니다. {destination}")
                if key != "receipt":
                    units[key] = recorded(item)
            steps.append({"key": key, "direction": direction, "item": item})
        record = {"format": "marshmallow-touch-transaction-1", "token": token,
                  "base": identity(layout.base), "config": str(layout.config), "steps": steps,
                  "stores": {str(p): original for p, original in stores.items()}, "committed": False}
        draft = store_for(layout, "receipt", token) / "new-journal"
        draft.write_bytes(json_bytes(record))
        move_new(draft, layout.journal)
        published = True
        for i, step in enumerate(steps):
            key = step["key"]
            target, saved = layout.targets[key], store_for(layout, key, token) / str(i)
            check_parent(target)
            source, dest = (saved, target) if step["direction"] == "add" else (target, saved)
            stage_item(source, dest, step["item"])
        record["committed"] = True
        publish_update(layout.journal, record)
    finally:
        if published:
            recover(layout)
        else:
            for store, original in stores.items():
                if identity(store) == original:
                    shutil.rmtree(store)


@contextmanager
def locks(layout, apply):
    with ExitStack() as stack:
        # These existing XDG roots coordinate separate invocations, even when data/config coincide.
        roots = {layout.data, layout.config}
        for root in sorted(roots):
            if root.is_dir():
                fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
                stack.callback(os.close, fd)
                fcntl.flock(fd, fcntl.LOCK_EX if apply else fcntl.LOCK_SH)
        yield


def recovery_hint(layout):
    command = shlex.join(["python3", "touch_session.py", "recover", "--apply",
                          "--data-home", str(layout.data), "--config-home", str(layout.config)])
    return ("설치된 도구가 이동됐을 수 있습니다. 새로 받은 배포 폴더에서 중단 작업만 복구하세요:\n  "
            + command)


@contextmanager
def recovery_guidance(layout):
    try:
        yield
    except ConfigurationMismatch:
        # This error already identifies the recorded config root. Do not append
        # a retry command containing the caller's mismatched config root.
        raise
    except (OSError, ValueError) as error:
        if present(layout.journal):
            raise ValueError(str(error) + "\n" + recovery_hint(layout)) from None
        raise


def run():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("install", "update", "status", "remove", "recover"))
    parser.add_argument("--apply", action="store_true", help="실제 설치, 업데이트, 제거 또는 중단 작업 복구")
    parser.add_argument("--details", action="store_true", help="status/update의 추가·수정·제거·권한 변경 경로 표시")
    parser.add_argument("--autostart", action="store_true", help="KDE 로그인 자동 시작 설치")
    parser.add_argument("--desktop-font", action="store_true", help="나눔스퀘어라운드 사용자 글꼴 설치")
    parser.add_argument("--gtk3", action="store_true", help="GTK 3 사용자 테마 네 가지 설치")
    parser.add_argument("--data-home", type=Path, default=Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"))
    parser.add_argument("--config-home", type=Path, default=Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"))
    args = parser.parse_args()
    if not args.data_home.is_absolute() or not args.config_home.is_absolute():
        parser.error("XDG 경로에는 절대 경로를 사용하세요.")
    flags = {f for f in OPTIONS if getattr(args, f.replace("-", "_"))}
    if args.action == "remove" and flags:
        parser.error("remove는 이 버전에서 설치한 옵션을 설치 기록에 따라 함께 제거합니다.")
    if args.action == "recover" and flags:
        parser.error("recover는 중단된 작업만 복구합니다. 설치 옵션을 받지 않습니다.")
    if args.action in ("update", "status") and flags:
        parser.error("update와 status는 설치 기록의 옵션을 그대로 사용합니다. 옵션 추가는 install을 사용하세요.")
    if args.action == "status" and args.apply:
        parser.error("status는 읽기 전용입니다. --apply 없이 실행하세요.")
    if args.details and args.action not in ("status", "update"):
        parser.error("--details는 status와 update의 변경 내역을 보여줍니다.")
    layout = Layout(args.data_home.resolve(), args.config_home.resolve())
    if args.action == "update":
        # Reject a self-update before even recovering a pending transaction.
        require_distribution(layout)
    if args.apply and args.action == "install":
        layout.data.mkdir(parents=True, exist_ok=True)
        if args.autostart:
            layout.config.mkdir(parents=True, exist_ok=True)
    with recovery_guidance(layout), locks(layout, args.apply):
        check_parent(layout.receipt)
        if args.action == "recover":
            record = recover(layout, apply=False)
            if record is None:
                print("복구할 중단 작업이 없습니다.")
                return
            print("복구 기록", layout.journal)
            print("완료된 작업의 임시 파일을 정리합니다." if record["committed"]
                  else "중단된 작업 이전의 설치 상태로 되돌립니다.")
            print("새 설치·업데이트·제거를 시작하지 않습니다.")
            if args.apply:
                recover(layout)
                print("중단 작업의 복구를 완료했습니다.")
            else:
                print("미리보기입니다. 복구만 적용하려면 recover --apply를 실행하세요.")
            return
        if present(layout.journal):
            if not args.apply:
                recover(layout, apply=False)
                raise ValueError(f"중단된 변경이 있습니다. {layout.journal}")
            recover(layout)
        added, removed, current, previous = plan(layout, args.action, flags)
        if args.action == "status":
            print("설치 상태:", "설치됨" if current else "설치되지 않음")
            print("대상 버전:", VERSION)
            if current:
                print("설치 항목:", ", ".join(UNIT_LABELS[key] for key in layout.targets if key in current))
                print("설치 파일: 기록과 내용·권한이 일치합니다.")
                print("셸 실행 명령", shlex.join([str(layout.start), "--run"]))
                for key in added:
                    print("업데이트 가능", layout.targets[key])
                    print_changes(current[key], added[key][1], args.details)
                if SOURCE == layout.bundle:
                    print("설치된 번들의 파일만 검증했습니다. 새 배포본과 비교하지 않았습니다.")
                    print("새로 받은 배포 폴더에서 python3 touch_session.py status --details로 비교하세요.")
                elif not added:
                    print("현재 배포 원본과 같습니다.")
                elif not args.details:
                    print("변경 경로는 --details로 확인할 수 있습니다.")
            return
        print("셸 실행 명령", shlex.join([str(layout.start), "--run"]))
        for key in added or removed:
            verb = "갱신" if args.action == "update" else "추가" if added else "제거"
            print(verb, layout.targets[key])
            if args.action == "update":
                print_changes(current[key], added[key][1], args.details)
        if args.action == "update" and added and not args.details:
            print("변경 경로는 --details로 확인할 수 있습니다.")
        if not added and not removed:
            print("변경할 설치 항목이 없습니다.")
        elif args.apply:
            transact(layout, added, removed, current, previous)
            print("업데이트를 완료했습니다." if args.action == "update" else "설치를 완료했습니다." if added else "제거를 완료했습니다.")
        else:
            print("미리보기입니다. 실행하려면 --apply를 추가하세요.")


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError) as error:
        sys.exit(f"중단했습니다. {error}")
