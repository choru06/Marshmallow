"""One private recovery checkpoint, separate from explicitly saved notes."""
import fcntl
import os
from pathlib import Path
import sqlite3
import stat

from .notes_store import (MAX_BODY, MAX_TITLE, NotesError, NotesStore,
                          check_sqlite_sidecars, private_path)

SCHEMA = "CREATE TABLE draft (slot INTEGER PRIMARY KEY CHECK(slot=1), title TEXT NOT NULL, body TEXT NOT NULL)"
# Four UTF-8 bytes per code point, plus SQLite record/header overhead.
MAX_DRAFT_ROW_BYTES = 4 * (MAX_TITLE + MAX_BODY) + 1024


def _private_info(info, directory=False):
    valid_type = stat.S_ISDIR if directory else stat.S_ISREG
    if (not valid_type(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or (not directory and info.st_nlink != 1)):
        raise NotesError("unsafe-storage")
    return info


def _pin_private(path):
    # Verify without opening the contents of an unexpected device or FIFO.
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        _private_info(os.fstat(pinned))
        return pinned
    except BaseException:
        os.close(pinned)
        raise


class DraftStore:
    def __init__(self, path):
        self.path = Path(path)
        self.db = None
        self._lock = self._db_pin = None
        self._invalid = False
        try:
            self.lock_path = private_path(self.path.with_suffix(self.path.suffix + ".lock"))
            self._directory = _private_info(self.path.parent.lstat(), directory=True)
            pinned = _pin_private(self.lock_path)
            try:
                self._lock = os.open(f"/proc/self/fd/{pinned}", os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
                if not os.path.samestat(os.fstat(pinned), os.fstat(self._lock)):
                    raise NotesError("unsafe-storage")
            finally:
                os.close(pinned)
            self._check_storage()
            try:
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise NotesError("draft-in-use") from exc
            self._check_storage()
            # The legacy lock name can be removed or replaced while its
            # original owner still has a live recovery connection. Also lock
            # the actual database inode, independently of SQLite's POSIX locks.
            pinned = _pin_private(private_path(self.path))
            try:
                self._db_pin = os.open(f"/proc/self/fd/{pinned}", os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
                if not os.path.samestat(os.fstat(pinned), os.fstat(self._db_pin)):
                    raise NotesError("unsafe-storage")
            finally:
                os.close(pinned)
            self._check_storage()
            try:
                fcntl.flock(self._db_pin, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise NotesError("draft-in-use") from exc
            self._check_storage()
            self.db = sqlite3.connect(self.path, timeout=0.2, isolation_level=None)
            self._check_storage()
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
            self._check_storage()
            self.pending = self._snapshot is not None
        except BaseException:
            self.close()
            raise

    def _check_storage(self):
        if self._invalid or self._lock is None:
            raise NotesError("unsafe-storage")
        try:
            if not os.path.samestat(self._directory, _private_info(self.path.parent.lstat(), directory=True)):
                raise NotesError("unsafe-storage")
            for path, fd in ((self.lock_path, self._lock), (self.path, self._db_pin)):
                if fd is not None and not os.path.samestat(_private_info(os.fstat(fd)), _private_info(path.lstat())):
                    raise NotesError("unsafe-storage")
            if self._db_pin is not None:
                check_sqlite_sidecars(self.path)
        except (NotesError, OSError) as exc:
            # Never resume using a connection whose observed lock or database
            # was retired, even if the old name is later restored.
            self._invalid = True
            raise NotesError("unsafe-storage") from exc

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
            self._check_storage()
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    @property
    def snapshot(self):
        self._check_storage()
        return None if self._snapshot is None else dict(self._snapshot)

    def checkpoint(self, title, body):
        if self.pending:
            raise NotesError("draft-pending")
        NotesStore._content(title, body)
        value = {"title": title, "body": body}
        self._check_storage()
        if value != self._snapshot:
            # Autocommit makes the entire replacement one SQLite transaction.
            self.db.execute("INSERT INTO draft VALUES (1,?,?) ON CONFLICT(slot) DO UPDATE SET title=excluded.title,body=excluded.body",
                            (title, body))
            self._check_storage()
            self._snapshot = value

    def claim(self):
        if not self.pending:
            raise NotesError("draft-unavailable")
        recovered = self.snapshot
        self.pending = False
        return recovered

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
        self._check_storage()
        if self._snapshot is not None:
            self.db.execute("DELETE FROM draft WHERE slot=1")
            self._check_storage()
            self._snapshot = None

    def close(self):
        try:
            if self.db is not None:
                self.db.close()
                self.db = None
        finally:
            try:
                if self._db_pin is not None:
                    os.close(self._db_pin)
                    self._db_pin = None
            finally:
                if self._lock is not None:
                    os.close(self._lock)
                    self._lock = None
