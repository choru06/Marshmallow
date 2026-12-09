"""Exchange individual saved notes as UTF-8 text or Markdown, never executable content."""
from pathlib import Path
import string

from .notes_files import publish_new_file, read_regular_file
from .notes_store import MAX_BODY, MAX_TITLE, MAX_REVISION, NotesError

DOCUMENT_SUFFIXES = (".txt", ".md", ".markdown")
MAX_DOCUMENT_BYTES = 4 * MAX_BODY + 3  # UTF-8 plus optional BOM
MARKDOWN_ESCAPE = str.maketrans({ch: "\\" + ch for ch in string.punctuation})


def _document_path(path):
    path = Path(path)
    if path.suffix.lower() not in DOCUMENT_SUFFIXES:
        raise NotesError("document-format")
    return path


def export_document(store, path, note_id, revision):
    """Export the selected revision, refusing a stale view or an existing file."""
    path = _document_path(path)
    # Read-only export does not increment the revision. The final valid
    # revision must remain recoverable even though further edits are refused.
    if type(revision) is not int or not 1 <= revision <= MAX_REVISION:
        raise NotesError("invalid-revision")
    note = store.get(note_id)
    if note["revision"] != revision:
        raise NotesError("stale-revision")
    title, body = note["title"], note["body"]
    store._content(title, body)
    if title and path.suffix.lower() != ".txt":
        title = "# " + title.translate(MARKDOWN_ESCAPE)
    data = (title + "\n\n" if title else "") + body
    with publish_new_file(path, before_publish=store._check_storage) as target:
        target.write(data.encode("utf-8"))
    return True


def import_document(store, path):
    """Import a document as a new note; do not interpret its markup."""
    path = _document_path(path)
    raw = read_regular_file(path, MAX_DOCUMENT_BYTES, "invalid-document", "document-limit")
    try:
        body = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError as exc:
        raise NotesError("invalid-document") from exc
    if len(body) > MAX_BODY:
        raise NotesError("document-limit")
    title = path.stem.replace("\r", " ").replace("\n", " ")[:MAX_TITLE]
    return store.save("", 0, title, body)
