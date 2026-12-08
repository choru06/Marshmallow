"""One private recovery checkpoint, separate from explicitly saved notes."""
import fcntl
import os
from pathlib import Path
import sqlite3

from .notes_store import MAX_BODY, MAX_TITLE, NotesError, NotesStore, private_path

SCHEMA = "CREATE TABLE draft (slot INTEGER PRIMARY KEY CHECK(slot=1), title TEXT NOT NULL, body TEXT NOT NULL)"
# Four UTF-8 bytes per code point, plus SQLite record/header overhead.
MAX_DRAFT_ROW_BYTES = 4 * (MAX_TITLE + MAX_BODY) + 1024


class DraftStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock_path = private_path(self.path.with_suffix(self.path.suffix + ".lock"))
        self._lock = os.open(self.lock_path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
        self.db = None
        try:
            try:
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise NotesError("draft-in-use") from exc
            self.db = sqlite3.connect(private_path(self.path), timeout=0.2, isolation_level=None)
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DRAFT_ROW_BYTES)
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
            self._initialize()
            self.db.execute("PRAGMA secure_delete=ON")
            # Check the complete single-slot invariant, not just the expected key.
            # A database created with ignored CHECK constraints can contain other rows.
            try:
                rows = self.db.execute("SELECT slot,title,body FROM draft LIMIT 2").fetchall()
            except sqlite3.DataError as exc:
                raise NotesError("invalid-content") from exc
            if len(rows) > 1 or (rows and rows[0][0] != 1):
                raise NotesError("invalid-content")
            self._snapshot = None if not rows else dict(zip(("title", "body"), rows[0][1:]))
            if self._snapshot is not None:
                NotesStore._content(**self._snapshot)
            self.pending = self._snapshot is not None
        except BaseException:
            self.close()
            raise

    def _initialize(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 2").fetchall()
            if version == 0 and not objects:
                self.db.execute(SCHEMA)
                self.db.execute("PRAGMA user_version=1")
            elif version != 1 or objects != [("table", "draft", SCHEMA)]:
                raise NotesError("unsupported-schema")
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    @property
    def snapshot(self):
        return None if self._snapshot is None else dict(self._snapshot)

    def checkpoint(self, title, body):
        if self.pending:
            raise NotesError("draft-pending")
        NotesStore._content(title, body)
        value = {"title": title, "body": body}
        if value != self._snapshot:
            # Autocommit makes the entire replacement one SQLite transaction.
            self.db.execute("INSERT INTO draft VALUES (1,?,?) ON CONFLICT(slot) DO UPDATE SET title=excluded.title,body=excluded.body",
                            (title, body))
            self._snapshot = value

    def claim(self):
        if not self.pending:
            raise NotesError("draft-unavailable")
        self.pending = False
        return self.snapshot

    def discard_pending(self):
        if not self.pending:
            raise NotesError("draft-unavailable")
        self._clear()
        self.pending = False

    def clear(self):
        if self.pending:
            raise NotesError("draft-pending")
        self._clear()

    def _clear(self):
        if self._snapshot is not None:
            self.db.execute("DELETE FROM draft WHERE slot=1")
            self._snapshot = None

    def close(self):
        try:
            if self.db is not None:
                self.db.close()
                self.db = None
        finally:
            if self._lock is not None:
                os.close(self._lock)
                self._lock = None
