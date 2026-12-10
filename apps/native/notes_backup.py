"""Explicit, bounded JSON backup and non-destructive restore of saved notes."""
import json
import re
from .notes_files import publish_new_file, read_regular_file

from .notes_store import MAX_BODY, MAX_NOTES, MAX_REVISION, NotesError, normalize_tags

MAX_BACKUP_BYTES = 32 * 1024 * 1024
FIELDS = ("id", "title", "body", "revision", "updated", "trashed", "pinned", "tags")
HEADER = b'{"format":"marshmallow-notes","version":2,"notes":['


def _validate(store, row):
    if type(row) is not dict or set(row) != set(FIELDS):
        raise NotesError("invalid-backup")
    store._id(row["id"])
    store._content(row["title"], row["body"])
    if normalize_tags(row["tags"]) != row["tags"]:
        raise NotesError("invalid-backup")
    for key, low, high in (("revision", 1, MAX_REVISION), ("updated", 0, 2**63-1),
                           ("trashed", 0, 1), ("pinned", 0, 1)):
        if type(row[key]) is not int or not low <= row[key] <= high:
            raise NotesError("invalid-backup")


def export_notes(store, path):
    """Publish a complete private file, never replace an existing destination."""
    store._check_storage()
    with publish_new_file(path, before_publish=store._check_storage) as target:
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
        for row in store.db.execute("SELECT id,title,body,revision,updated,trashed,pinned,tags FROM notes ORDER BY id LIMIT ?",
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
    return count


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise NotesError("invalid-backup")
        result[key] = value
    return result


def _backup_integer(value):
    # No supported integer exceeds the signed 64-bit range. Reject long
    # tokens before int(), including on Python without a digit limit.
    if len(value) > 19 + value.startswith('-'):
        raise NotesError("invalid-backup")
    return int(value)


def _reject_number(value):
    # Every numeric field in either version is an integer, not a float.
    raise NotesError("invalid-backup")


# Scan only JSON delimiters and string boundaries, without constructing
# the potentially much larger Python object graph.
STRUCTURE = re.compile(r'["{}\[\],:]')


def _check_structure(text):
    # The only supported containers are root object, notes array, note
    # object. A v2 note has at most 30 tokens (including its array comma);
    # the root envelope needs at most 14. Version 1 uses fewer tokens.
    budget = 30 * MAX_NOTES + 14
    stack = []
    commas = 0
    position = 0
    decoder = json.JSONDecoder()
    while match := STRUCTURE.search(text, position):
        token = match.group()
        position = match.end()
        budget -= 1
        if token == ',' and stack == ['{', '[']:
            commas += 1
            if commas >= MAX_NOTES:
                raise NotesError("limit")
        if budget < 0:
            raise NotesError("invalid-backup")
        if token == '"':
            # Decode just this string, not an array or object. Reuse the
            # standard decoder's escape handling and discard the value.
            value, position = decoder.raw_decode(text, match.start())
            if len(value) > MAX_BODY:
                raise NotesError("invalid-backup")
            del value
        elif token in ('{', '['):
            if len(stack) >= 3 or token != ('{', '[', '{')[len(stack)]:
                raise NotesError("invalid-backup")
            stack.append(token)
        elif token in ('}', ']'):
            if not stack or stack.pop() != ('{' if token == '}' else '['):
                raise NotesError("invalid-backup")
    if stack:
        raise NotesError("invalid-backup")


def _read(store, path):
    raw = read_regular_file(path, MAX_BACKUP_BYTES, "invalid-backup", "backup-limit")
    try:
        text = raw.decode("utf-8")
        # Do not retain both the raw file and the full parsed object graph.
        del raw
        _check_structure(text)
        data = json.loads(text, object_pairs_hook=_unique_object,
                          parse_int=_backup_integer, parse_float=_reject_number,
                          parse_constant=_reject_number)
        del text
    except NotesError:
        raise
    except (ValueError, RecursionError) as exc:
        raise NotesError("invalid-backup") from exc
    if (type(data) is not dict or set(data) != {"format", "version", "notes"}
            or data["format"] != "marshmallow-notes" or type(data["version"]) is not int
            or data["version"] not in (1, 2) or type(data["notes"]) is not list):
        raise NotesError("invalid-backup")
    if len(data["notes"]) > MAX_NOTES:
        raise NotesError("limit")
    seen = set()
    for row in data["notes"]:
        if data["version"] == 1:
            if type(row) is not dict or set(row) != set(FIELDS[:-1]):
                raise NotesError("invalid-backup")
            row["tags"] = ""
        _validate(store, row)
        if row["id"] in seen:
            raise NotesError("invalid-backup")
        seen.add(row["id"])
    return data["notes"]


def import_notes(store, path):
    """Insert absent IDs only; reject the entire import if any write fails."""
    store._check_storage()
    rows = _read(store, path)
    store._check_storage()
    db = store.db
    db.execute("BEGIN IMMEDIATE")
    try:
        existing = {row[0] for row in db.execute("SELECT id FROM notes LIMIT ?", (MAX_NOTES + 1,))}
        missing = [row for row in rows if row["id"] not in existing]
        if len(existing) + len(missing) > MAX_NOTES:
            raise NotesError("limit")
        # Compare all canonical fields under the same writer lock without
        # decoding existing bodies in Python. No content is overwritten.
        same_sql = ("SELECT 1 FROM notes WHERE id=? AND "
                    + " AND ".join(field + " IS ?" for field in FIELDS[1:]))
        conflicts = 0
        for row in rows:
            if row["id"] in existing and db.execute(
                    same_sql, tuple(row[key] for key in FIELDS)).fetchone() is None:
                conflicts += 1
        db.executemany("INSERT INTO notes (id,title,body,revision,updated,trashed,pinned,tags) VALUES (?,?,?,?,?,?,?,?)",
                       (tuple(row[key] for key in FIELDS) for row in missing))
        store._check_storage()
        db.execute("COMMIT")
        store._check_storage()
        return {"added": len(missing), "skipped": len(rows) - len(missing),
                "conflicts": conflicts}
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
