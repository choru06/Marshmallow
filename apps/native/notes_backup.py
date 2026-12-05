"""Explicit, bounded JSON backup and non-destructive restore of saved notes."""
import json
import os
from pathlib import Path
import stat
import tempfile

from .notes_store import MAX_NOTES, MAX_REVISION, NotesError

MAX_BACKUP_BYTES = 32 * 1024 * 1024
FIELDS = ("id", "title", "body", "revision", "updated", "trashed", "pinned")
HEADER = b'{"format":"marshmallow-notes","version":1,"notes":['


def _validate(store, row):
    if type(row) is not dict or set(row) != set(FIELDS):
        raise NotesError("invalid-backup")
    store._id(row["id"])
    store._content(row["title"], row["body"])
    for key, low, high in (("revision", 1, MAX_REVISION), ("updated", 0, 2**63-1),
                           ("trashed", 0, 1), ("pinned", 0, 1)):
        if type(row[key]) is not int or not low <= row[key] <= high:
            raise NotesError("invalid-backup")


def export_notes(store, path):
    """Publish a complete private file, never replace an existing destination."""
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".mallow-notes-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as target:
            size = 0

            def write(chunk):
                nonlocal size
                size += len(chunk)
                if size > MAX_BACKUP_BYTES:
                    raise NotesError("backup-limit")
                target.write(chunk)

            write(HEADER)
            count = 0
            # One SELECT gives a consistent snapshot, including the trash.
            for row in store.db.execute("SELECT id,title,body,revision,updated,trashed,pinned FROM notes ORDER BY id LIMIT ?",
                                        (MAX_NOTES + 1,)):
                if count >= MAX_NOTES:
                    raise NotesError("limit")
                note = dict(row)
                _validate(store, note)
                if count:
                    write(b",")
                write(json.dumps(note, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                count += 1
            write(b"]}\n")
            target.flush()
            os.fsync(target.fileno())
        # Same-directory hard link is atomic and fails if the name exists.
        os.link(temporary, path)
        return count
    finally:
        os.unlink(temporary)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise NotesError("invalid-backup")
        result[key] = value
    return result


def _read(store, path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise NotesError("invalid-backup")
        if info.st_size > MAX_BACKUP_BYTES:
            raise NotesError("backup-limit")
        raw = source.read(MAX_BACKUP_BYTES + 1)
    if len(raw) > MAX_BACKUP_BYTES:
        raise NotesError("backup-limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError) as exc:
        raise NotesError("invalid-backup") from exc
    if (type(data) is not dict or set(data) != {"format", "version", "notes"}
            or data["format"] != "marshmallow-notes" or type(data["version"]) is not int
            or data["version"] != 1 or type(data["notes"]) is not list):
        raise NotesError("invalid-backup")
    if len(data["notes"]) > MAX_NOTES:
        raise NotesError("limit")
    seen = set()
    for row in data["notes"]:
        _validate(store, row)
        if row["id"] in seen:
            raise NotesError("invalid-backup")
        seen.add(row["id"])
    return data["notes"]


def import_notes(store, path):
    """Insert absent IDs only; reject the entire import if any write fails."""
    rows = _read(store, path)
    db = store.db
    db.execute("BEGIN IMMEDIATE")
    try:
        existing = {row[0] for row in db.execute("SELECT id FROM notes LIMIT ?", (MAX_NOTES + 1,))}
        missing = [row for row in rows if row["id"] not in existing]
        if len(existing) + len(missing) > MAX_NOTES:
            raise NotesError("limit")
        db.executemany("INSERT INTO notes (id,title,body,revision,updated,trashed,pinned) VALUES (?,?,?,?,?,?,?)",
                       [tuple(row[key] for key in FIELDS) for row in missing])
        db.execute("COMMIT")
        return {"added": len(missing), "skipped": len(rows) - len(missing)}
    except BaseException:
        db.execute("ROLLBACK")
        raise
