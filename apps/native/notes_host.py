"""Notes application host: deliberately no calculator or AI intent methods."""
import sqlite3
from PySide6.QtCore import Property, QUrl, Signal, Slot
from pathlib import Path
from .host import AppHost
from .notes_store import NotesStore, NotesError, data_path
from .notes_backup import export_notes, import_notes
from .notes_documents import export_document, import_document
from .notes_drafts import DraftStore
from .notes_preview import render_preview


MESSAGES = {
    "stale-revision": "다른 창에서 메모가 바뀌었습니다. 현재 초안을 복사해 보관하거나 다시 불러오세요.",
    "not-found": "메모를 찾을 수 없습니다.",
    "invalid-tags": "태그는 쉼표로 구분하여 최대 8개, 각각 24자까지 입력하세요. 필터는 태그 하나만 입력하세요.",
    "preview-limit": "미리보기 한도를 초과했습니다. 본문은 편집 화면에서 유지됩니다.",
    "invalid-content": "제목이나 본문의 길이와 내용을 확인하세요.",
    "limit": "메모 보관 한도에 도달했습니다.",
    "unsafe-storage": "메모 저장소가 바뀌었거나 권한이 안전하지 않습니다. 초안을 따로 보관하고 메모를 다시 여세요.",
    "write-uncertain": "변경은 실행됐지만 현재 저장소의 결과를 확인하지 못했습니다. 초안을 보존하고 메모를 다시 여세요. 자동 재시도하지 마세요.",
    "invalid-backup": "지원하지 않거나 손상된 백업 파일입니다. 기존 메모는 변경하지 않았습니다.",
    "backup-limit": "백업 파일은 32MiB까지 지원합니다.",
    "export-sync-failed": "파일은 생성했지만 저장 완료를 확인하지 못했습니다. 내보낸 파일을 확인하세요.",
    "invalid-backup-path": "로컬 파일을 선택하세요.",
    "import-file-changed": "파일을 읽는 중 내용이 바뀌었습니다. 저장이 끝난 뒤 다시 가져오세요.",
    "invalid-document": "UTF-8 텍스트 또는 Markdown 파일을 선택하세요.",
    "document-format": "TXT, MD, MARKDOWN 확장자만 지원합니다.",
    "document-limit": "문서 본문은 65,536자까지 지원합니다.",
    "unsupported-schema": "지원하지 않는 메모 저장소입니다. 원본은 변경하지 않습니다.",
}


class NotesHost(AppHost):
    notesChanged = Signal()
    draftChanged = Signal()

    def __init__(self, *args, notes_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        self._status = ""
        self._draft = None
        self._draft_status = ""
        try:
            self._store = NotesStore(notes_path if notes_path is not None else data_path())
        except (NotesError, OSError, sqlite3.Error) as exc:
            self._status = self._message(exc)
        if self._store is not None:
            try:
                self._draft = DraftStore(self._store.path.with_name("draft-recovery.sqlite3"))
            except (NotesError, OSError, sqlite3.Error) as exc:
                self._draft_status = (
                    "다른 창에서 복구용 초안을 보관 중입니다. 이 창은 직접 저장하세요."
                    if getattr(exc, "code", "") == "draft-in-use"
                    else "복구용 초안 저장소를 열지 못했습니다. 직접 저장하세요."
                )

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
            message = self._message(exc)
            self._status = message
            self.notesChanged.emit()
            return {"ok": False, "error": message}
        self._status = ""
        self.notesChanged.emit()
        return {"ok": True, "value": value}

    @Slot(str, bool, result="QVariantMap")
    def listNotes(self, query, trashed):
        return self._call(self._store.list if self._store else None, query, trashed)

    @Slot(str, bool, str, result="QVariantMap")
    def listNotesSorted(self, query, trashed, sort):
        return self._call(self._store.list if self._store else None, query, trashed, sort)

    @Slot(str, bool, str, str, result="QVariantMap")
    def listTaggedNotes(self, query, trashed, sort, tag):
        return self._call(self._store.list if self._store else None, query, trashed, sort, tag)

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

    @Slot(str, "QVariant", str, result="QVariantMap")
    def setNoteTags(self, note_id, revision, tags):
        if type(revision) is float and revision.is_integer() and 0 <= revision <= 2**53-1:
            revision = int(revision)
        return self._call(self._store.set_tags if self._store else None, note_id, revision, tags)

    def _local_file(self, operation, url, *args):
        if self._store is None:
            return {"ok": False, "error": self._status}
        path = (url.toLocalFile() if url.isLocalFile() and url.host() in ("", "localhost")
                and not url.hasQuery() and not url.hasFragment() else "")
        if not path or "\0" in path or not Path(path).is_absolute():
            message = MESSAGES["invalid-backup-path"]
            self._status = message
            self.notesChanged.emit()
            return {"ok": False, "error": message}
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

    @Slot(str, result="QVariantMap")
    def previewMarkdown(self, body):
        return self._call(render_preview, body)

    @Property(bool, constant=True)
    def draftAvailable(self):
        return self._draft is not None

    @Property(bool, notify=draftChanged)
    def draftPending(self):
        return self._draft is not None and self._draft.pending

    @Property(str, notify=draftChanged)
    def draftStatus(self):
        return self._draft_status

    def _draft_call(self, method, *args, success=""):
        if self._draft is None:
            return {"ok": False, "error": self._draft_status}
        try:
            value = method(*args)
        except (NotesError, OSError, sqlite3.Error, OverflowError, UnicodeError) as error:
            if getattr(error, "code", None) == "unsafe-storage":
                message = "복구용 저장소가 변경되어 초안 상태를 확인하지 못했습니다. 현재 내용을 직접 저장하고 메모를 다시 여세요."
            else:
                message = "복구용 초안을 갱신하지 못했습니다. 이전 복구본은 유지됩니다. 직접 저장하세요."
            self._draft_status = message
            self.draftChanged.emit()
            return {"ok": False, "error": message}
        self._draft_status = success
        self.draftChanged.emit()
        return {"ok": True, "value": value}

    @Slot(str, str, result="QVariantMap")
    def checkpointDraft(self, title, body):
        return self._draft_call(self._draft.checkpoint if self._draft else None, title, body,
                                success="복구용 초안 보관됨 · 메모는 미저장")

    @Slot(result="QVariantMap")
    def claimDraft(self):
        return self._draft_call(self._draft.claim if self._draft else None,
                                success="복구용 초안 보관됨 · 메모는 미저장")

    @Slot(result="QVariantMap")
    def discardPendingDraft(self):
        return self._draft_call(self._draft.discard_pending if self._draft else None)

    @Slot(result="QVariantMap")
    def clearDraft(self):
        return self._draft_call(self._draft.clear if self._draft else None)

    def close_store(self):
        try:
            if self._store is not None:
                self._store.close()
                self._store = None
        finally:
            if self._draft is not None:
                self._draft.close()
                self._draft = None
