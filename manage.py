#!/usr/bin/env python3
"""Install/remove Marshmallow resources in a user's XDG data directory."""
import argparse
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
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


def check_parents(root, rel):
    for parent in reversed(rel.parents):
        path = root / parent
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f"일반 디렉터리가 아닙니다: {path}")


def fingerprint(path):
    """Include every regular file and directory, including empty additions."""
    if path.is_symlink():
        raise ValueError(f"심볼릭 링크 발견: {path}")
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if path.is_dir():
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
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(-100, os.fsencode(src), -100, os.fsencode(dst), 1):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), dst)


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


def inspect(root, action):
    record = load_receipt(root)
    paths = recorded_units(record["units"]) if record else UNITS
    for rel in paths:
        check_parents(root, rel)
    if record:
        for rel in paths:
            if fingerprint(root / rel) != record["units"][str(rel)]:
                raise ValueError(f"설치 이후 변경된 파일이 있습니다: {root / rel}")
        if action == "install":
            same = paths == UNITS and all(fingerprint(DATA / rel) == record["units"][str(rel)] for rel in paths)
            if not same:
                raise ValueError("설치 원본이 지난 설치와 다릅니다. 설치된 버전을 먼저 제거하세요.")
            return None
        return record
    if action == "remove":
        return None
    for rel in UNITS:
        if os.path.lexists(root / rel):
            raise ValueError(f"같은 이름의 기존 항목이 있습니다: {root / rel}")
    return {"version": VERSION, "units": {str(p): fingerprint(DATA / p) for p in UNITS}}


def identity(path):
    stat = path.lstat()
    return [stat.st_dev, stat.st_ino]


def slot(stage, index, rel):
    return stage / f"{index:02d}-{rel.name}"


def check_item(path, item):
    if identity(path) != item["identity"] or fingerprint(path) != item["contents"]:
        raise ValueError(f"작업 도중 항목이 변경되었습니다: {path}")


def prepare(root, action, record, work):
    receipt = Path(RECEIPT)
    paths = recorded_units(record["units"]) + [receipt]
    contents = dict(record["units"])
    if action == "install":
        raw = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    else:
        raw = (root / receipt).read_bytes()
        if json.loads(raw) != record:
            raise ValueError("제거 도중 설치 기록이 변경되었습니다.")
    contents[RECEIPT] = hashlib.sha256(raw).hexdigest()

    items = {}
    for i, rel in enumerate(paths):
        src = root / rel
        if action == "install":
            src = slot(work, i, rel)
            if rel == receipt:
                src.write_bytes(raw)
            elif (DATA / rel).is_dir():
                shutil.copytree(DATA / rel, src, symlinks=True)
            else:
                shutil.copy2(DATA / rel, src, follow_symlinks=False)
        item = {"identity": identity(src), "contents": contents[str(rel)]}
        check_item(src, item)
        items[str(rel)] = item
    journal = {"format": "marshmallow-transaction-1", "root": identity(root), "stage": identity(work),
               "action": action, "items": items}
    (work / JOURNAL).write_text(json.dumps(journal), encoding="utf-8")
    return journal


def read_journal(root, stage, name):
    marker = stage / name
    if stage.is_symlink() or not stage.is_dir() or marker.is_symlink() or not marker.is_file():
        raise ValueError(f"복구 기록을 확인할 수 없습니다: {stage}")
    journal = json.loads(marker.read_bytes())
    if (not isinstance(journal, dict) or journal.get("format") != "marshmallow-transaction-1"
            or journal.get("root") != identity(root) or journal.get("stage") != identity(stage)
            or journal.get("action") not in ("install", "remove")
            or not isinstance(journal.get("items"), dict) or RECEIPT not in journal["items"]):
        raise ValueError(f"이 위치의 작업 기록을 확인할 수 없습니다: {stage}")
    paths = recorded_units(set(journal["items"]) - {RECEIPT}) + [Path(RECEIPT)]
    for item in journal["items"].values():
        if (not isinstance(item, dict) or set(item) != {"identity", "contents"}
                or not valid_identity(item["identity"]) or not valid_fingerprint(item["contents"])):
            raise ValueError(f"잘못된 복구 기록입니다: {stage}")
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
            if identity(saved) != item["identity"]:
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
    move_new(stage / JOURNAL, stage / FINISHED)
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
            check_item(saved, item)
            if journal["action"] == "remove":
                if os.path.lexists(installed):
                    raise ValueError(f"복구 경로에 다른 항목이 있습니다: {installed}")
                moves.append((saved, installed, item))
        elif journal["action"] == "install":
            check_item(installed, item)
            moves.append((installed, saved, item))
        elif not os.path.lexists(installed):
            raise ValueError(f"복구에 필요한 항목이 없습니다: {installed}")
    for src, dst, item in reversed(moves):
        move_new(src, dst)
        try:
            check_item(dst, item)
        except (OSError, ValueError):
            move_new(dst, src)
            raise
    retire(stage)


def change(root, action, record):
    work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=root))
    stage = root / (STAGE_PREFIX + work.name[len(WORK_PREFIX):])
    try:
        journal = prepare(root, action, record, work)
        move_new(work, stage)
    except BaseException:
        shutil.rmtree(work)
        raise

    created = []
    paths = recorded_units(record["units"]) + [Path(RECEIPT)]
    try:
        for i, rel in enumerate(paths):
            check_parents(root, rel)
            src, dst = slot(stage, i, rel), root / rel
            if action == "install":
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


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "remove"))
    parser.add_argument("--apply", action="store_true", help="표시한 변경을 실제로 수행")
    parser.add_argument("--data-home", type=Path,
                        default=Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share"))
    args = parser.parse_args()
    if not args.data_home.is_absolute():
        parser.error("--data-home에는 절대 경로가 필요합니다.")
    root = args.data_home.resolve()
    print("저장 위치:", root)
    if args.apply and args.action == "install":
        root.mkdir(parents=True, exist_ok=True)
    fd = None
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
            pending = sorted(root.glob(STAGE_PREFIX + "*"))
            if len(pending) > 1:
                raise ValueError(f"여러 복구 폴더를 확인하세요: {pending}")
            if pending:
                if not args.apply:
                    raise ValueError(f"중단된 작업이 있습니다. --apply로 복구 후 계속하세요: {pending[0]}")
                try:
                    rollback(root, pending[0])
                except (OSError, ValueError) as err:
                    raise ValueError(f"{err} 복구 자료 위치: {pending[0]}") from err
        record = inspect(root, args.action)
        if record is None:
            print("이미 설치되어 있습니다." if args.action == "install" else "이 버전의 설치 기록이 없습니다.")
            return
        for rel in recorded_units(record["units"]):
            print(("추가" if args.action == "install" else "제거"), rel)
        if args.apply:
            change(root, args.action, record)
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
