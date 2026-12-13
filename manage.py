#!/usr/bin/env python3
"""Install/remove Marshmallow resources in a user's XDG data directory, or recover an interrupted run."""
import argparse
import ctypes
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

VERSION = "0.1.0"
DATA = Path(__file__).resolve().parent / "data"
RECEIPT = ".marshmallow-0.1.0.receipt.json"
JOURNAL = "transaction.json"
FINISHED = "finished.json"
WORK_PREFIX = ".marshmallow-work-"
STAGE_PREFIX = ".marshmallow-stage-"
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
UNITS = [Path("aurorae/themes/MarshmallowTouch"),
         Path("plasma/desktoptheme/org.marshmallow.soft"),
         Path("plasma/layout-templates/org.marshmallow.islands"),
         Path("icons/hicolor/scalable/apps/org.marshmallow.launcher.svg")]
for flavour in FLAVOURS:
    ident = "org.marshmallow." + flavour.lower()
    UNITS.extend([Path("color-schemes") / f"Marshmallow{flavour}.colors",
                  Path("plasma/look-and-feel") / ident, Path("wallpapers") / (ident + ".wallpaper")])


# Older 0.1.0 receipts must retain their original unit order for rollback.
INITIAL_UNITS = UNITS.copy()
ICON_THEME = Path("icons/MarshmallowPaper")
UNITS.append(ICON_THEME)
ICON_UNITS = UNITS.copy()
UNITS.extend(Path("aurorae/themes") / ("MarshmallowTouch" + flavour)
             for flavour in FLAVOURS if flavour != "Strawberry")
DECORATION_UNITS = UNITS.copy()
UNITS.extend((Path("kwin/tabbox/org.marshmallow.switcher"),
              Path("plasma/wallpapers/org.marshmallow.lockscreen")))
NATIVE_UNITS = UNITS.copy()
UNITS.extend(Path("color-schemes") / f"Marshmallow{flavour}Dark.colors" for flavour in FLAVOURS)
DARK_COLOR_UNITS = UNITS.copy()
for flavour in FLAVOURS:
    UNITS.extend((Path("aurorae/themes") / f"MarshmallowTouch{flavour}Dark",
                  Path("plasma/look-and-feel") / f"org.marshmallow.{flavour.lower()}.dark"))


def recorded_units(keys):
    paths = set(keys)
    for version_units in (UNITS, DARK_COLOR_UNITS, NATIVE_UNITS, DECORATION_UNITS, ICON_UNITS, INITIAL_UNITS):
        if paths == {str(rel) for rel in version_units}:
            return version_units
    raise ValueError("설치 기록과 패키지 경로가 일치하지 않습니다.")


def journal_units(keys):
    """A transaction can move part of a receipt; keep the packaged order for rollback."""
    paths = set(keys)
    if not paths <= {str(rel) for rel in UNITS}:
        raise ValueError("설치 기록과 패키지 경로가 일치하지 않습니다.")
    # Earlier unit lists are prefixes of UNITS, so this order matches every receipt.
    return [rel for rel in UNITS if str(rel) in paths]


def xdg_home(name, default):
    """The XDG spec and Qt ignore a relative value and use the default, and so do we."""
    value = os.environ.get(name)
    return Path(value) if value and Path(value).is_absolute() else Path.home() / default


BOOT_ID = Path("/proc/sys/kernel/random/boot_id")


def boot_id():
    try:
        value = BOOT_ID.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None
    return value if re.fullmatch(r"[0-9a-f-]{36}", value) else None


def same_boot(record):
    current = boot_id()
    return current is not None and record.get("boot") == current


def same_identity(actual, expected, strict):
    """Btrfs, dm and NVMe device numbers can change across reboots; inode numbers persist.

    Recovery after a power loss is a reboot, so a journal from an earlier boot
    (or one written before boots were recorded) pins only the inode."""
    return actual == expected if strict else actual[1] == expected[1]


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_synced(path, data):
    """Create a new file whose contents reach the disk before it is published."""
    with open(path, "xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def flush_to_disk():
    # Staged payloads span several XDG trees; one barrier makes every copy and
    # rename durable before the journal that describes them is published.
    os.sync()


def check_parents(root, rel):
    for parent in reversed(rel.parents):
        path = root / parent
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f"일반 디렉터리가 아닙니다: {path}")


def fingerprint(path):
    """Include every regular file and directory, including empty additions."""
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f"심볼릭 링크 발견: {path}")
    if stat.S_ISREG(info.st_mode):
        # Bound memory to one chunk even if a user added a large file. Check
        # the opened descriptor so a replaced FIFO cannot block or a symlink
        # redirect the scan after lstat.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as handle:
            opened = os.fstat(handle.fileno())
            def stamp(value):
                return (value.st_dev, value.st_ino, value.st_size,
                        value.st_mtime_ns, value.st_ctime_ns)
            if not stat.S_ISREG(opened.st_mode) or stamp(opened) != stamp(info):
                raise ValueError(f"검사 중 파일이 바뀌었습니다: {path}")
            digest = hashlib.sha256()
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
            if stamp(opened) != stamp(os.fstat(handle.fileno())) or stamp(opened) != stamp(path.lstat()):
                raise ValueError(f"검사 중 파일이 바뀌었습니다: {path}")
            return digest.hexdigest()
    if stat.S_ISDIR(info.st_mode):
        return {child.name: fingerprint(child) for child in sorted(path.iterdir())}
    raise ValueError(f"파일 유형이 다르거나 파일이 없습니다: {path}")


def valid_identity(value):
    return (isinstance(value, list) and len(value) == 2
            and all(type(number) is int and number >= 0 for number in value))


def valid_fingerprint(value, depth=0):
    """Reject malformed recovery data before moving or removing any payload."""
    if isinstance(value, str):
        return re.fullmatch(r"[0-9a-f]{64}", value) is not None
    if not isinstance(value, dict) or depth > 128:
        return False
    return all(isinstance(name, str) and name not in ("", ".", "..") and "/" not in name
               and "\0" not in name and valid_fingerprint(contents, depth + 1)
               for name, contents in value.items())


def move_new(src, dst):
    # Linux renameat2 atomically reserves the destination without replacing it.
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as error:
        raise OSError(errno.ENOSYS, "이 환경은 안전한 renameat2를 지원하지 않습니다.") from error
    if rename(-100, os.fsencode(src), -100, os.fsencode(dst), 1):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), dst)


def exchange(first, second):
    # RENAME_EXCHANGE swaps two existing paths in one step, so each name
    # always holds one complete directory, even across a crash.
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as error:
        raise OSError(errno.ENOSYS, "이 환경은 안전한 renameat2를 지원하지 않습니다.") from error
    if rename(-100, os.fsencode(first), -100, os.fsencode(second), 2):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), second)


def load_receipt(root):
    path = root / RECEIPT
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"설치 기록의 파일 유형이 다릅니다: {path}")
    if not path.exists():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(record, dict) or record.get("version") != VERSION
            or not isinstance(record.get("units"), dict)
            or not all(valid_fingerprint(value) for value in record["units"].values())):
        raise ValueError("설치 기록을 읽을 수 없습니다.")
    return record


def unit_state(path, expected):
    """None when an installed unit matches its receipt, else "missing" or "modified"."""
    if not os.path.lexists(path):
        return "missing"
    try:
        return None if fingerprint(path) == expected else "modified"
    except ValueError:  # A symlink or special file now occupies the unit.
        return "modified"


def inspect(root, action):
    """Plan a change: {"action", "record", "units" to move, "missing", "kept"} or None.

    System Settings deletes packages with its own Uninstall buttons and the Colors
    page saves edits in place. Neither may lock the remaining units forever."""
    record = load_receipt(root)
    paths = recorded_units(record["units"]) if record else UNITS
    for rel in paths:
        check_parents(root, rel)
    if record:
        states = {rel: unit_state(root / rel, record["units"][str(rel)]) for rel in paths}
        missing = [rel for rel in paths if states[rel] == "missing"]
        kept = [rel for rel in paths if states[rel] == "modified"]
        if action == "install":
            same = paths == UNITS and all(fingerprint(DATA / rel) == record["units"][str(rel)] for rel in paths)
            if not same:
                raise ValueError("설치 원본이 지난 설치와 다릅니다. 설치된 버전을 먼저 제거하세요.")
            if kept:
                raise ValueError("설치 이후 변경된 항목을 보존합니다: " + ", ".join(str(root / rel) for rel in kept)
                                 + "\n변경한 항목을 남기고 나머지를 제거하려면 remove --apply를 실행하세요.")
            if not missing:
                return None
            # Restore only what the user deleted; the receipt already describes it.
            return {"action": "repair", "record": record, "units": missing, "missing": [], "kept": []}
        return {"action": "remove", "record": record, "missing": missing, "kept": kept,
                "units": [rel for rel in paths if states[rel] is None]}
    if action == "remove":
        return None
    for rel in UNITS:
        if os.path.lexists(root / rel):
            raise ValueError(f"같은 이름의 기존 항목이 있습니다: {root / rel}")
    return {"action": "install", "record": {"version": VERSION, "units": {str(p): fingerprint(DATA / p) for p in UNITS}},
            "units": list(UNITS), "missing": [], "kept": []}


def identity(path):
    stat = path.lstat()
    return [stat.st_dev, stat.st_ino]


def slot(stage, index, rel):
    return stage / f"{index:02d}-{rel.name}"


def check_item(path, item, strict=True):
    if not same_identity(identity(path), item["identity"], strict) or fingerprint(path) != item["contents"]:
        raise ValueError(f"작업 도중 항목이 변경되었습니다: {path}")


def transaction_paths(action, units):
    # A repair restores deleted units under the unchanged receipt.
    return list(units) + ([] if action == "repair" else [Path(RECEIPT)])


def prepare(root, action, record, work, units):
    receipt = Path(RECEIPT)
    paths = transaction_paths(action, units)
    contents = dict(record["units"])
    if action == "install":
        raw = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    else:
        raw = (root / receipt).read_bytes()
        if json.loads(raw) != record:
            raise ValueError("작업 도중 설치 기록이 변경되었습니다.")
    contents[RECEIPT] = hashlib.sha256(raw).hexdigest()

    items = {}
    for i, rel in enumerate(paths):
        src = root / rel
        if action != "remove":
            src = slot(work, i, rel)
            if rel == receipt:
                write_synced(src, raw)
            elif (DATA / rel).is_dir():
                shutil.copytree(DATA / rel, src, symlinks=True)
            else:
                shutil.copy2(DATA / rel, src, follow_symlinks=False)
        item = {"identity": identity(src), "contents": contents[str(rel)]}
        check_item(src, item)
        items[str(rel)] = item
    journal = {"format": "marshmallow-transaction-1", "root": identity(root), "stage": identity(work),
               "action": action, "items": items}
    boot = boot_id()
    if boot:
        journal["boot"] = boot
    write_synced(work / JOURNAL, json.dumps(journal).encode("utf-8"))
    return journal


def read_journal(root, stage, name):
    marker = stage / name
    if stage.is_symlink() or not stage.is_dir() or marker.is_symlink() or not marker.is_file():
        raise ValueError(f"복구 기록을 확인할 수 없습니다: {stage}")
    try:
        journal = json.loads(marker.read_bytes())
    except ValueError:
        raise ValueError(f"작업 기록이 비어 있거나 손상됐습니다. 전원이 갑자기 꺼졌을 수 있습니다: {marker}\n"
                         "어느 단계에서 멈췄는지 알 수 없어 파일을 옮기지 않았습니다. 같은 폴더의 "
                         "번호가 붙은 항목이 설치 원본 또는 이전 설치본입니다. 내용을 확인해 보관한 뒤 "
                         "이 폴더를 다른 곳으로 옮기고 다시 실행하세요.") from None
    strict = isinstance(journal, dict) and same_boot(journal)
    if (not isinstance(journal, dict) or journal.get("format") != "marshmallow-transaction-1"
            or not valid_identity(journal.get("root")) or not valid_identity(journal.get("stage"))
            or not same_identity(identity(root), journal["root"], strict)
            or not same_identity(identity(stage), journal["stage"], strict)
            or journal.get("action") not in ("install", "remove", "repair")
            or not isinstance(journal.get("boot", ""), str)
            or not isinstance(journal.get("items"), dict)
            or (RECEIPT in journal["items"]) == (journal["action"] == "repair")):
        raise ValueError(f"이 위치의 작업 기록을 확인할 수 없습니다: {stage}")
    paths = transaction_paths(journal["action"], journal_units(set(journal["items"]) - {RECEIPT}))
    for item in journal["items"].values():
        if (not isinstance(item, dict) or set(item) != {"identity", "contents"}
                or not valid_identity(item["identity"]) or not valid_fingerprint(item["contents"])):
            raise ValueError(f"잘못된 복구 기록입니다: {stage}")
    journal["strict"] = strict
    return journal, paths


def check_stage_entries(stage, slots, marker=JOURNAL):
    if set(stage.iterdir()) - {stage / marker, *slots}:
        raise ValueError(f"복구 폴더에 별도 파일이 있습니다: {stage}")


def remaining_files(path, expected):
    # Cleanup may already have removed a subset of a committed directory.
    if isinstance(expected, dict) and not path.is_symlink() and path.is_dir():
        for child in path.iterdir():
            if child.name not in expected:
                raise ValueError(f"보존할 별도 파일이 있습니다: {child}")
            yield from remaining_files(child, expected[child.name])
    elif fingerprint(path) != expected:
        raise ValueError(f"작업 후 변경된 파일이 있습니다: {path}")
    yield path, identity(path)


def cleanup_finished(work):
    journal, paths = read_journal(work.parent, work, FINISHED)
    slots = [slot(work, i, rel) for i, rel in enumerate(paths)]
    check_stage_entries(work, slots, FINISHED)
    entries = []
    for rel, saved in zip(paths, slots):
        if os.path.lexists(saved):
            item = journal["items"][str(rel)]
            if not same_identity(identity(saved), item["identity"], journal["strict"]):
                raise ValueError(f"보존할 별도 항목이 있습니다: {saved}")
            entries.extend(remaining_files(saved, item["contents"]))
    for path, original in entries:
        if identity(path) != original:
            raise ValueError(f"작업 도중 항목이 변경되었습니다: {path}")
        if path.is_dir():
            path.rmdir()
        else:
            path.unlink()
    (work / FINISHED).unlink()
    work.rmdir()


def retire(stage):
    # Mark completion atomically; keep the journal until the payload is gone.
    # Every move must be on disk before the marker says the work is done.
    flush_to_disk()
    move_new(stage / JOURNAL, stage / FINISHED)
    sync_directory(stage)
    finish_retirement(stage)


def finish_retirement(stage):
    scratch = stage.with_name(WORK_PREFIX + stage.name[len(STAGE_PREFIX):])
    move_new(stage, scratch)
    cleanup_finished(scratch)


def rollback(root, stage):
    if os.path.lexists(stage / FINISHED):
        read_journal(root, stage, FINISHED)
        finish_retirement(stage)
        return
    journal, paths = read_journal(root, stage, JOURNAL)
    slots = [slot(stage, i, rel) for i, rel in enumerate(paths)]
    check_stage_entries(stage, slots)
    moves = []
    for rel, saved in zip(paths, slots):
        installed = root / rel
        item = journal["items"][str(rel)]
        check_parents(root, rel)
        if os.path.lexists(saved):
            check_item(saved, item, journal["strict"])
            if journal["action"] == "remove":
                if os.path.lexists(installed):
                    raise ValueError(f"복구 경로에 다른 항목이 있습니다: {installed}")
                moves.append((saved, installed, item))
        elif journal["action"] != "remove":
            check_item(installed, item, journal["strict"])
            moves.append((installed, saved, item))
        elif not os.path.lexists(installed):
            raise ValueError(f"복구에 필요한 항목이 없습니다: {installed}")
    for src, dst, item in reversed(moves):
        move_new(src, dst)
        try:
            check_item(dst, item, journal["strict"])
        except (OSError, ValueError):
            move_new(dst, src)
            raise
    retire(stage)


def change(root, action, record, units):
    work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=root))
    stage = root / (STAGE_PREFIX + work.name[len(WORK_PREFIX):])
    try:
        journal = prepare(root, action, record, work, units)
        flush_to_disk()
        move_new(work, stage)
        sync_directory(root)
    except BaseException:
        shutil.rmtree(work)
        raise

    created = []
    paths = transaction_paths(action, units)
    try:
        for i, rel in enumerate(paths):
            check_parents(root, rel)
            src, dst = slot(stage, i, rel), root / rel
            if action != "remove":
                for parent in reversed(rel.parents):
                    path = root / parent
                    if not path.exists():
                        path.mkdir()
                        created.append((path, identity(path)))
            else:
                src, dst = dst, src
            move_new(src, dst)
            try:
                check_item(dst, journal["items"][str(rel)])
            except (ValueError, OSError):
                if action == "remove":
                    # Return the user's changed item to its original location.
                    move_new(dst, src)
                raise
        saved = [slot(stage, i, rel) for i, rel in enumerate(paths)] if action == "remove" else []
        check_stage_entries(stage, saved)
        for path, rel in zip(saved, paths):
            check_item(path, journal["items"][str(rel)])
    except BaseException:
        try:
            rollback(root, stage)
            for path, original in reversed(created):
                try:
                    if identity(path) == original:
                        path.rmdir()
                except OSError:
                    pass  # Shared XDG directories can now contain someone else's files.
        except (OSError, ValueError):
            print(f"복구용 임시 파일을 보존했습니다: {stage}", file=sys.stderr)
        raise
    retire(stage)


def pending_cleanup(root, stage):
    """Validate a leftover stage without moving anything. True when only cleanup remains."""
    finished = os.path.lexists(stage / FINISHED)
    read_journal(root, stage, FINISHED if finished else JOURNAL)
    return finished


def unpublished_work(work):
    """A work folder without FINISHED was never moved to its stage name: it holds copies only."""
    if (not re.fullmatch(re.escape(WORK_PREFIX) + r"[a-z0-9_]{8}", work.name) or work.is_symlink()
            or not work.is_dir()):
        return False
    info = work.lstat()
    if info.st_uid != os.getuid() or info.st_mode & 0o7777 != 0o700:
        return False
    return all(entry.name == JOURNAL or re.fullmatch(r"\d{2}-.+", entry.name) for entry in work.iterdir())


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "remove", "recover"),
                        help="recover는 중단된 작업만 되돌리고 새 설치·제거를 시작하지 않음")
    parser.add_argument("--apply", action="store_true", help="표시한 변경을 실제로 수행")
    parser.add_argument("--data-home", type=Path,
                        default=xdg_home("XDG_DATA_HOME", ".local/share"))
    args = parser.parse_args()
    if not args.data_home.is_absolute():
        parser.error("--data-home에는 절대 경로가 필요합니다.")
    root = args.data_home.resolve()
    print("저장 위치:", root)
    if args.apply and args.action == "install":
        root.mkdir(parents=True, exist_ok=True)
    fd = None
    recovered = False
    try:
        if root.exists():
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(fd, fcntl.LOCK_EX if args.apply else fcntl.LOCK_SH)
            if args.apply:
                for work in sorted(root.glob(WORK_PREFIX + "*")):
                    if not work.is_symlink() and (work / FINISHED).is_file():
                        try:
                            cleanup_finished(work)
                        except (OSError, ValueError) as err:
                            print(f"보존한 작업 폴더: {work} ({err})", file=sys.stderr)
                    elif not os.path.lexists(work / FINISHED) and unpublished_work(work):
                        # Killed while copying, before the journal was published.
                        shutil.rmtree(work)
            pending = sorted(root.glob(STAGE_PREFIX + "*"))
            if len(pending) > 1:
                raise ValueError(f"여러 복구 폴더를 확인하세요: {pending}")
            if pending:
                try:
                    if args.apply:
                        rollback(root, pending[0])
                    else:
                        # Reading the journal moves nothing, and tells a run that can be
                        # rolled back from one whose record needs the user's attention.
                        cleanup = pending_cleanup(root, pending[0])
                except (OSError, ValueError) as err:
                    raise ValueError(f"{err} 복구 자료 위치: {pending[0]}") from err
                if args.apply:
                    recovered = True
                elif args.action != "recover":
                    raise ValueError("중단된 작업이 있습니다. recover --apply로 복구만 하거나 "
                                     f"--apply로 복구 후 계속하세요: {pending[0]}")
                else:
                    print("복구 기록", pending[0])
                    print("완료된 작업의 임시 파일을 정리합니다." if cleanup
                          else "중단된 작업 이전의 설치 상태로 되돌립니다.")
                    print("새 설치·제거를 시작하지 않습니다.")
                    print("미리보기입니다. 복구만 적용하려면 recover --apply를 실행하세요.")
                    return
        if args.action == "recover":
            print("중단 작업의 복구를 완료했습니다." if recovered else "복구할 중단 작업이 없습니다.")
            return
        plan = inspect(root, args.action)
        if plan is None:
            print("이미 설치되어 있습니다." if args.action == "install" else "이 버전의 설치 기록이 없습니다.")
            return
        for rel in plan["missing"]:
            print("이미 없음", rel)
        for rel in plan["kept"]:
            print("보존", rel, "(설치 이후 변경됨. 제거하지 않고 사용자 파일로 남깁니다.)")
        verb = {"install": "추가", "repair": "다시 설치", "remove": "제거"}[plan["action"]]
        for rel in plan["units"]:
            print(verb, rel)
        if args.apply:
            change(root, plan["action"], plan["record"], plan["units"])
            print("완료했습니다.")
        else:
            print("미리보기입니다. 변경하려면 --apply를 추가하세요.")
    finally:
        if fd is not None:
            os.close(fd)


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError) as err:
        sys.exit(f"중단했습니다. {err}")
