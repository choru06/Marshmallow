"""One private recovery checkpoint, separate from explicitly saved notes."""
import fcntl
import os
from pathlib import Path
import sqlite3

from .notes_store import NotesError, NotesStore, private_path

SCHEMA = "CREATE TABLE draft (slot INTEGER PRIMARY KEY CHECK(slot=1), title TEXT NOT NULL, body TEXT NOT NULL)"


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
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA synchronous=FULL")
            self._initialize()
            self.db.execute("PRAGMA secure_delete=ON")
            row = self.db.execute("SELECT title,body FROM draft WHERE slot=1").fetchone()
            self._snapshot = None if row is None else dict(zip(("title", "body"), row))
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
            objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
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
