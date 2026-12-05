"""Notes application host: deliberately no calculator or AI intent methods."""
import sqlite3
from PySide6.QtCore import Property, QUrl, Signal, Slot
from pathlib import Path
from .host import AppHost
from .notes_store import NotesStore, NotesError, data_path
from .notes_backup import export_notes, import_notes
from .notes_documents import export_document, import_document


MESSAGES = {
    "stale-revision": "다른 창에서 메모가 바뀌었습니다. 현재 초안을 복사해 보관하거나 다시 불러오세요.",
    "not-found": "메모를 찾을 수 없습니다.",
    "invalid-content": "제목이나 본문의 길이와 내용을 확인하세요.",
    "limit": "메모 보관 한도에 도달했습니다.",
    "unsafe-storage": "메모 저장소의 파일 종류 또는 권한이 안전하지 않습니다.",
    "invalid-backup": "지원하지 않거나 손상된 백업 파일입니다. 기존 메모는 변경하지 않았습니다.",
    "backup-limit": "백업 파일은 32MiB까지 지원합니다.",
    "invalid-backup-path": "로컬 파일을 선택하세요.",
    "invalid-document": "UTF-8 텍스트 또는 Markdown 파일을 선택하세요.",
    "document-format": "TXT, MD, MARKDOWN 확장자만 지원합니다.",
    "document-limit": "문서 본문은 65,536자까지 지원합니다.",
    "unsupported-schema": "지원하지 않는 메모 저장소입니다. 원본은 변경하지 않습니다.",
}


class NotesHost(AppHost):
    notesChanged = Signal()

    def __init__(self, *args, notes_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        self._status = ""
        try:
            self._store = NotesStore(notes_path if notes_path is not None else data_path())
        except (NotesError, OSError, sqlite3.Error) as exc:
            self._status = self._message(exc)

    @staticmethod
    def _message(exc):
        if isinstance(exc, FileExistsError):
            return "같은 이름의 파일이 있습니다. 새 이름을 선택하세요."
        return MESSAGES.get(getattr(exc, "code", ""), "메모 저장소에 접근하지 못했습니다. 기존 내용은 보존됩니다.")

    @Property(bool, constant=True)
    def notesAvailable(self):
        return self._store is not None

    @Property(str, notify=notesChanged)
    def notesStatus(self):
        return self._status

    def _call(self, method, *args):
        if self._store is None:
            return {"ok": False, "error": self._status}
        try:
            value = method(*args)
        except (NotesError, OSError, sqlite3.Error, OverflowError, UnicodeError) as exc:
            self._status = self._message(exc)
            self.notesChanged.emit()
            return {"ok": False, "error": self._status}
        self._status = ""
        self.notesChanged.emit()
        return {"ok": True, "value": value}

    @Slot(str, bool, result="QVariantMap")
    def listNotes(self, query, trashed):
        return self._call(self._store.list if self._store else None, query, trashed)

    @Slot(str, bool, str, result="QVariantMap")
    def listNotesSorted(self, query, trashed, sort):
        return self._call(self._store.list if self._store else None, query, trashed, sort)

    @Slot(str, result="QVariantMap")
    def readNote(self, note_id):
        return self._call(self._store.get if self._store else None, note_id)

    # QVariant allows validation in Python rather than silent Qt int coercion
    # for the revision, and keeps 64-bit SQLite revisions representable.
    @Slot(str, "QVariant", str, str, result="QVariantMap")
    def saveNote(self, note_id, revision, title, body):
        if type(revision) is float and revision.is_integer() and 0 <= revision <= 2**53-1:
            revision = int(revision)
        return self._call(self._store.save if self._store else None, note_id, revision, title, body)

    @Slot(str, "QVariant", bool, result="QVariantMap")
    def trashNote(self, note_id, revision, trashed):
        if type(revision) is float and revision.is_integer() and 0 <= revision <= 2**53-1:
            revision = int(revision)
        return self._call(self._store.set_trashed if self._store else None, note_id, revision, trashed)

    @Slot(str, "QVariant", bool, result="QVariantMap")
    def pinNote(self, note_id, revision, pinned):
        if type(revision) is float and revision.is_integer() and 0 <= revision <= 2**53-1:
            revision = int(revision)
        return self._call(self._store.set_pinned if self._store else None, note_id, revision, pinned)

    def _local_file(self, operation, url, *args):
        if self._store is None:
            return {"ok": False, "error": self._status}
        path = url.toLocalFile() if url.isLocalFile() and url.host() in ("", "localhost") else ""
        if not path or "\0" in path or not Path(path).is_absolute():
            self._status = MESSAGES["invalid-backup-path"]
            self.notesChanged.emit()
            return {"ok": False, "error": self._status}
        return self._call(operation, self._store, path, *args)

    @Slot(QUrl, result="QVariantMap")
    def exportNotes(self, url):
        return self._local_file(export_notes, url)

    @Slot(QUrl, result="QVariantMap")
    def importNotes(self, url):
        return self._local_file(import_notes, url)

    @Slot(QUrl, str, "QVariant", result="QVariantMap")
    def exportNoteDocument(self, url, note_id, revision):
        if type(revision) is float and revision.is_integer() and 0 <= revision <= 2**53-1:
            revision = int(revision)
        return self._local_file(export_document, url, note_id, revision)

    @Slot(QUrl, result="QVariantMap")
    def importNoteDocument(self, url):
        return self._local_file(import_document, url)

    def close_store(self):
        if self._store is not None:
            self._store.close()
            self._store = None
