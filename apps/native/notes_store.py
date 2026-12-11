"""Local notes storage: bounded, transactional, revisioned and no AI access."""
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
import unicodedata
import uuid

MAX_NOTES = 2000
MAX_TITLE = 120
MAX_BODY = 65536
SEARCH_CACHE_BYTES = 16 * 1024 * 1024
SEARCH_BODY_BATCH = 16
NOTE_ID = re.compile(r"[0-9a-f]{32}\Z")
MAX_REVISION = 2**53 - 1
SCHEMA = """CREATE TABLE notes (
                    id TEXT PRIMARY KEY NOT NULL,
                    title TEXT NOT NULL CHECK(length(title)<=120),
                    body TEXT NOT NULL CHECK(length(body)<=65536),
                    revision INTEGER NOT NULL CHECK(revision>=1),
                    updated INTEGER NOT NULL,
                    trashed INTEGER NOT NULL CHECK(trashed IN (0,1))
                )"""


PIN_COLUMN = "pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1))"
SCHEMA_V2 = SCHEMA[:-1] + ", " + PIN_COLUMN + ")"
MAX_TAGS = 8
MAX_TAG_LENGTH = 24
MAX_TAG_TEXT = MAX_TAGS * MAX_TAG_LENGTH + 2 * (MAX_TAGS - 1)
# Four UTF-8 bytes per code point, plus SQLite record/header overhead.
MAX_NOTE_ROW_BYTES = 4 * (MAX_TITLE + MAX_BODY + MAX_TAG_TEXT + 32) + 1024
TAG_COLUMN = "tags TEXT NOT NULL DEFAULT '' CHECK(length(tags)<=206)"
SCHEMA_V3 = SCHEMA_V2[:-1] + ", " + TAG_COLUMN + ")"
SORT_MODES = ("recent", "oldest", "title")


class NotesError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def data_path():
    configured = os.environ.get("XDG_DATA_HOME", "")
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / ".local/share"
    return root / "marshmallow" / "notes" / "notes.sqlite3"


def private_path(path):
    """Reject links and unsafe permissions; not a sandbox against same UID."""
    path = Path(path)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    directory = path.parent.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
            or directory.st_mode & 0o077):
        raise NotesError("unsafe-storage")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 1):
        raise NotesError("unsafe-storage")
    return path


def check_sqlite_sidecars(path):
    """Reject observed unsafe SQLite auxiliary files before SQLite opens them.

    SQLite's busy timeout cannot bound I/O on a FIFO. Journal/WAL/SHM names
    may legitimately appear and disappear as other connections transact;
    do not pin their inodes, delete them, or interfere with hot recovery.
    """
    path = Path(path)
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            info = path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise NotesError("unsafe-storage")


class PrivateStorageIdentity:
    """Reject observed retirement of an open private SQLite path."""

    def __init__(self, path):
        self.path = private_path(path)
        self._directory = self.path.parent.lstat()
        self._file = self.path.lstat()
        self._invalid = False
        self.check()

    def check(self):
        if self._invalid:
            raise ValueError('unsafe-storage')
        try:
            directory = self.path.parent.lstat()
            info = self.path.lstat()
            if (not os.path.samestat(directory, self._directory)
                    or not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
                    or directory.st_mode & 0o077
                    or not os.path.samestat(info, self._file)
                    or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1):
                raise ValueError('unsafe-storage')
            check_sqlite_sidecars(self.path)
        except (OSError, ValueError) as error:
            self._invalid = True
            raise ValueError('unsafe-storage') from error


def search_key(value):
    # Canonically equivalent Korean syllables and accented letters match,
    # without changing the text stored in a note.
    if value.isascii():
        return value.casefold()
    normalized = unicodedata.normalize("NFC", value)
    folded = normalized.casefold()
    # An unchanged casefold result is already NFC; changed text still needs
    # the final normalization (including combining characters and expansions).
    if type(value) is str and folded == normalized:
        return folded
    return unicodedata.normalize("NFC", folded)


def _tag_labels(value):
    if (type(value) is not str or len(value) > 1024
            or any(unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp") for ch in value)):
        raise NotesError("invalid-tags")
    labels = {}
    for part in value.split(","):
        label = unicodedata.normalize("NFC", part.strip())
        if not label:
            continue
        if len(label) > MAX_TAG_LENGTH:
            raise NotesError("invalid-tags")
        labels.setdefault(search_key(label), label)
        if len(labels) > MAX_TAGS:
            raise NotesError("invalid-tags")
    return labels


def normalize_tags(value):
    """Canonical comma-separated labels, preserving the first spelling."""
    return ", ".join(_tag_labels(value).values())


class NotesStore:
    def __init__(self, path):
        self._search_cache = {}
        self._search_cache_bytes = 0
        self._search_cache_version = None
        self._last_search = None
        self.path = private_path(path)
        self._directory_info = self.path.parent.lstat()
        self._file_info = self.path.lstat()
        self._invalid = False
        self._check_storage()
        self.db = sqlite3.connect(self.path, timeout=0.2, isolation_level=None)
        try:
            self._check_storage()
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_NOTE_ROW_BYTES)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA trusted_schema=OFF")
            self._initialize()
            self._check_storage()
        except BaseException:
            self.db.close()
            raise

    def _check_storage(self):
        if self._invalid:
            raise NotesError("unsafe-storage")
        try:
            directory = self.path.parent.lstat()
            info = self.path.lstat()
            if (not os.path.samestat(directory, self._directory_info)
                    or not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
                    or directory.st_mode & 0o077
                    or not os.path.samestat(info, self._file_info)
                    or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1):
                raise NotesError("unsafe-storage")
            check_sqlite_sidecars(self.path)
        except (OSError, NotesError) as exc:
            # An observed retired store is never reactivated by restoring its name.
            self._invalid = True
            self._clear_search_cache()
            raise NotesError("unsafe-storage") from exc

    def _initialize(self):
        # Opening an up-to-date database only needs a consistent read snapshot.
        # Do not contend with a saving window or invalidate its search cache.
        self.db.execute("BEGIN")
        try:
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 3:
                self._verify_current_schema()
            elif version not in (0, 1, 2):
                raise NotesError("unsupported-schema")
            self._check_storage()
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        if version == 3:
            return
        # Never upgrade a held read lock. Another window may migrate between
        # the two transactions, so re-read the version under the writer lock.
        self._check_storage()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                # Never reinterpret an arbitrary existing database as our own.
                if self.db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone():
                    raise NotesError("unsupported-schema")
                self.db.execute(SCHEMA_V3)
            elif version in (1, 2):
                # Verify the complete old schema before touching existing data.
                self._verify_schema(SCHEMA if version == 1 else SCHEMA_V2)
                if version == 1:
                    self.db.execute("ALTER TABLE notes ADD COLUMN " + PIN_COLUMN)
                self.db.execute("ALTER TABLE notes ADD COLUMN " + TAG_COLUMN)
            elif version != 3:
                raise NotesError("unsupported-schema")
            self._verify_current_schema()
            if version != 3:
                self.db.execute("PRAGMA user_version=3")
            self._check_storage()
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _verify_current_schema(self):
        self._verify_schema(SCHEMA_V3)
        self.db.execute("SELECT id,title,body,revision,updated,trashed,pinned,tags FROM notes LIMIT 0")

    def _verify_schema(self, expected):
        # Reject unexpected tables, views, triggers or altered columns.
        objects = self.db.execute(
            "SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 2").fetchall()
        if (len(objects) != 1 or objects[0]["type"] != "table" or objects[0]["name"] != "notes"
                or " ".join((objects[0]["sql"] or "").split()) != " ".join(expected.split())):
            raise NotesError("unsupported-schema")

    def _clear_search_cache(self):
        self._search_cache.clear()
        self._search_cache_bytes = 0
        self._search_cache_version = None
        self._last_search = None

    def _prepare_search_cache(self):
        # Read data_version only after the metadata SELECT has established
        # the read snapshot. WAL writers can commit during this search.
        version = (self.db.execute("PRAGMA data_version").fetchone()[0], self.db.total_changes)
        if version != self._search_cache_version:
            self._clear_search_cache()
            self._search_cache_version = version

    def _body_search_key(self, note, body, cacheable):
        key = (note["id"], note["revision"])
        normalized = search_key(body)
        if cacheable:
            size = (sys.getsizeof(normalized) + sys.getsizeof(key)
                    + sum(sys.getsizeof(part) for part in key) + 128)
            # Keep admitted entries until invalidation to avoid scan thrashing.
            if self._search_cache_bytes + size <= SEARCH_CACHE_BYTES:
                self._search_cache[key] = normalized
                self._search_cache_bytes += size
        return normalized

    def _match_body_batch(self, pending, cacheable):
        if not pending:
            return
        ids = [note["id"] for note, _ in pending]
        placeholders = ",".join("?" for _ in ids)
        bodies = dict(self.db.execute(
            "SELECT id,body FROM notes WHERE id IN (" + placeholders + ")", ids))
        for note, missing in pending:
            body = bodies[note["id"]]
            self._content("", body)
            body_key = self._body_search_key(note, body, cacheable)
            if all(term in body_key for term in missing):
                yield note["id"]

    def close(self):
        self._clear_search_cache()
        self.db.close()

    @staticmethod
    def _id(value):
        if type(value) is not str or not NOTE_ID.fullmatch(value):
            raise NotesError("invalid-id")

    @staticmethod
    def _revision(value):
        if type(value) is not int or not 1 <= value < MAX_REVISION:
            raise NotesError("invalid-revision")

    @staticmethod
    def _content(title, body):
        if (type(title) is not str or type(body) is not str or len(title) > MAX_TITLE
                or len(body) > MAX_BODY or "\0" in title or "\0" in body
                or any(ch in title for ch in "\r\n")):
            raise NotesError("invalid-content")
        # Reject lone surrogate and other encoding errors before SQLite binding.
        try:
            title.encode("utf-8")
            body.encode("utf-8")
        except UnicodeError:
            raise NotesError("invalid-content") from None

    @classmethod
    def _validate_metadata(cls, row, tag_keys):
        # SQLite CHECK constraints and affinity do not exclude every invalid
        # stored value (e.g. embedded NUL, BLOB in a TEXT column, real revision).
        note_id, tags = row["id"], row["tags"]
        if (type(note_id) is not str or not NOTE_ID.fullmatch(note_id)
                or type(tags) is not str or len(tags) > MAX_TAG_TEXT):
            raise NotesError("invalid-content")
        cls._content(row["title"], "")
        for key, low, high in (("revision", 1, MAX_REVISION), ("updated", 0, 2**63 - 1),
                               ("trashed", 0, 1), ("pinned", 0, 1)):
            if type(row[key]) is not int or not low <= row[key] <= high:
                raise NotesError("invalid-content")
        if tags not in tag_keys:
            try:
                labels = _tag_labels(tags)
            except NotesError as exc:
                raise NotesError("invalid-content") from exc
            if ", ".join(labels.values()) != tags:
                raise NotesError("invalid-content")
            tag_keys[tags] = frozenset(labels)

    def list(self, query="", trashed=False, sort="recent", tag=""):
        self._check_storage()
        if (type(query) is not str or len(query) > MAX_TITLE or type(trashed) is not bool
                or type(sort) is not str or sort not in SORT_MODES):
            raise NotesError("invalid-query")
        if type(tag) is not str or "," in tag:
            raise NotesError("invalid-tags")
        tag_key = search_key(normalize_tags(tag))
        # Match every distinct word, in any order, across title and body.
        terms = tuple(dict.fromkeys(search_key(query).split()))
        # Sort only metadata, even for text searches. Read a body only if
        # the tag matches and at least one term is absent from the title.
        # Keep both stages in the same read snapshot, including the last row.
        # Never retain observations from a caller-owned transaction, which
        # may later roll back. Clear private search data when search is cleared.
        cacheable = bool(terms) and not self.db.in_transaction
        if not cacheable:
            self._clear_search_cache()
        self.db.execute("SAVEPOINT notes_list")
        try:
            rows, tag_keys = [], {}
            for row in self.db.execute(
                    "SELECT id,title,revision,updated,trashed,pinned,tags FROM notes "
                    "WHERE trashed=? ORDER BY updated DESC,id LIMIT ?",
                    (int(trashed), MAX_NOTES + 1)):
                if len(rows) >= MAX_NOTES:
                    raise NotesError("limit")
                self._validate_metadata(row, tag_keys)
                rows.append(row)
            if cacheable:
                self._prepare_search_cache()
            # A refined AND query can only match a subset of the previous
            # results if each old normalized term occurs in a new term.
            # Compare normalized terms, not raw input: IME composition and
            # Unicode normalization can change an earlier character.
            candidates = None
            if cacheable and self._last_search is not None:
                old_terms, old_trashed, old_tag, old_ids = self._last_search
                if (old_trashed == trashed and old_tag == tag_key
                        and all(any(old in new for new in terms) for old in old_terms)):
                    candidates = old_ids
            def matches_tag(labels):
                # Reuse canonical keys from validation in this read snapshot.
                return tag_key in tag_keys[labels]

            if not terms:
                # Browsing and tag-only views need neither a match-ID set nor
                # a second metadata pass. Convert each returned row just once.
                found = [dict(note) for note in rows if not tag_key or
                         matches_tag(note["tags"])]
            else:
                pending = []
                matched = set()
                for note in rows:
                    note_id = note["id"]
                    if candidates is not None and note_id not in candidates:
                        continue
                    if tag_key and not matches_tag(note["tags"]):
                        continue
                    title = search_key(note["title"])
                    missing = [term for term in terms if term not in title]
                    if missing:
                        key = (note_id, note["revision"])
                        if cacheable and key in self._search_cache:
                            if all(term in self._search_cache[key] for term in missing):
                                matched.add(note_id)
                        else:
                            pending.append((note, missing))
                            if len(pending) == SEARCH_BODY_BATCH:
                                matched.update(self._match_body_batch(pending, cacheable))
                                pending.clear()
                        continue
                    matched.add(note_id)
                matched.update(self._match_body_batch(pending, cacheable))
                # sqlite3.Row supplies the metadata keys used by search and
                # body batches; only public results require a dictionary.
                found = [dict(note) for note in rows if note["id"] in matched]
        except sqlite3.DataError as exc:
            self._clear_search_cache()
            raise NotesError("invalid-content") from exc
        except BaseException:
            self._clear_search_cache()
            raise
        finally:
            # Read-only savepoint: release on failures without disturbing an
            # outer transaction, if any.
            self.db.execute("RELEASE notes_list")
        if sort == "oldest":
            found.sort(key=lambda note: (note["updated"], note["id"]))
        elif sort == "title":
            def title_order(note):
                title = search_key(note["title"].strip())
                return (not title, title, -note["updated"], note["id"])
            found.sort(key=title_order)
        if not trashed:
            # Stable partition: keep the selected order within each group.
            found.sort(key=lambda note: -note["pinned"])
        if cacheable:
            # Retain at most MAX_NOTES IDs and one query, never additional
            # body text. Publish only after the successful read snapshot.
            self._last_search = (terms, trashed, tag_key,
                                 frozenset(note["id"] for note in found))
        self._check_storage()
        return found

    def get(self, note_id):
        self._check_storage()
        self._id(note_id)
        try:
            row = self.db.execute(
                "SELECT id,title,body,revision,updated,trashed,pinned,tags FROM notes WHERE id=?", (note_id,)).fetchone()
        except sqlite3.DataError as exc:
            raise NotesError("invalid-content") from exc
        if row is None:
            raise NotesError("not-found")
        self._validate_metadata(row, {})
        self._content("", row["body"])
        self._check_storage()
        return dict(row)

    def _commit_write(self):
        self._check_storage()
        self.db.execute("COMMIT")
        try:
            self._check_storage()
        except NotesError as exc:
            # The transaction completed on the old connection, but its
            # selected pathname no longer identifies a trusted store.
            raise NotesError("write-uncertain") from exc

    def save(self, note_id, revision, title, body):
        self._content(title, body)
        if note_id == "":
            if type(revision) is not int or revision != 0:
                raise NotesError("invalid-revision")
            return self._insert(title, body)
        self._id(note_id)
        self._revision(revision)
        self._check_storage()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = self.db.execute(
                "UPDATE notes SET title=?,body=?,revision=revision+1,updated=? WHERE id=? AND revision=? AND trashed=0",
                (title, body, time.time_ns(), note_id, revision))
            if result.rowcount != 1:
                raise NotesError("stale-revision")
            snapshot = self.get(note_id)
            self._commit_write()
            return snapshot
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def _insert(self, title, body):
        self._check_storage()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.db.execute("SELECT count(*) FROM notes").fetchone()[0] >= MAX_NOTES:
                raise NotesError("limit")
            note_id = uuid.uuid4().hex
            self.db.execute(
                "INSERT INTO notes (id,title,body,revision,updated,trashed) VALUES (?,?,?,?,?,0)",
                (note_id, title, body, 1, time.time_ns()))
            snapshot = self.get(note_id)
            self._commit_write()
            return snapshot
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def set_trashed(self, note_id, revision, trashed):
        self._id(note_id)
        self._revision(revision)
        if type(trashed) is not bool:
            raise NotesError("invalid-value")
        self._check_storage()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = self.db.execute(
                "UPDATE notes SET trashed=?,revision=revision+1,updated=? WHERE id=? AND revision=? AND trashed=?",
                (int(trashed), time.time_ns(), note_id, revision, int(not trashed)))
            if result.rowcount != 1:
                raise NotesError("stale-revision")
            snapshot = self.get(note_id)
            self._commit_write()
            return snapshot
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def set_pinned(self, note_id, revision, pinned):
        self._id(note_id)
        self._revision(revision)
        if type(pinned) is not bool:
            raise NotesError("invalid-value")
        self._check_storage()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            # Pinning changes metadata, not the content's last modified time.
            result = self.db.execute(
                "UPDATE notes SET pinned=?,revision=revision+1 WHERE id=? AND revision=? AND trashed=0",
                (int(pinned), note_id, revision))
            if result.rowcount != 1:
                raise NotesError("stale-revision")
            snapshot = self.get(note_id)
            self._commit_write()
            return snapshot
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def set_tags(self, note_id, revision, tags):
        self._id(note_id)
        self._revision(revision)
        tags = normalize_tags(tags)
        self._check_storage()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            snapshot = self.get(note_id)
            if snapshot["revision"] != revision or snapshot["trashed"]:
                raise NotesError("stale-revision")
            # Metadata edits do not change the content's last modified time.
            if snapshot["tags"] != tags:
                self.db.execute("UPDATE notes SET tags=?,revision=revision+1 WHERE id=?", (tags, note_id))
                snapshot = self.get(note_id)
            self._commit_write()
            return snapshot
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
