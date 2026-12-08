"""Read-only Markdown preview with a resource-free HTML boundary."""
from functools import lru_cache, partial
from html import escape
from html.parser import HTMLParser
import re

from .notes_store import MAX_BODY, NotesError

# Qt owns Markdown parsing. Only these structural elements and literal style
# values may cross into the QML rich text renderer. No URLs or arbitrary CSS.
TAGS = frozenset("p div span h1 h2 h3 h4 h5 h6 ul ol li blockquote pre code b strong i em u s strike del table thead tbody tr th td br hr".split())
VOID = frozenset(("br", "hr"))
OPEN_TAGS = {tag: f"<{tag}>" for tag in TAGS}
CLOSE_TAGS = {tag: f"</{tag}>" for tag in TAGS - VOID}
TASK_MARKERS = {"checked": "☑ ", "unchecked": "☐ "}
SKIP = frozenset("script style iframe object svg math template audio video".split())
MAX_HTML = 512 * 1024
# Qt's Markdown reader slows quadratically with the number of list items, and
# it runs on the GUI thread: 2,000 bullet lines parse in well under a second,
# 16,000 take several seconds. Longer notes stay readable in the editor.
MAX_PREVIEW_LINES = 2000


def _safe_style(style, fixed_font):
    result = []
    for declaration in style.split(";"):
        key, _, value = declaration.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "font-weight" and value in ("bold", "600", "700", "800", "900"):
            value = "bold"
        elif key == "font-style" and value == "italic":
            pass
        elif key == "font-size" and value in ("large", "x-large", "xx-large", "medium", "small"):
            pass
        elif key == "text-decoration" and value in ("underline", "line-through", "line-through underline", "underline line-through"):
            pass
        elif key == "white-space" and value in ("pre", "pre-wrap"):
            pass
        elif key == "font-family" and value.strip("\"'") in ("monospace", fixed_font) and value:
            value = "monospace"
        elif key in ("margin-left", "margin-top", "margin-bottom") and re.fullmatch(r"[0-9]{1,2}px", value):
            if int(value[:-2]) > (72 if key == "margin-left" else 24):
                continue
        elif key == "-qt-block-indent" and value in ("0", "1", "2", "3", "4", "5", "6"):
            pass
        else:
            continue
        result.append(f"{key}:{value}")
    return ";".join(result)


class _PreviewHTML(HTMLParser):
    def __init__(self, fixed_font):
        super().__init__(convert_charrefs=True)
        # Qt repeats inline styles across paragraphs and spans. Cache only
        # within this render; the font policy and private input never cross
        # preview boundaries. Bound distinct entries even for unusual HTML.
        self._style = lru_cache(maxsize=128)(partial(_safe_style, fixed_font=fixed_font))
        self.in_body = False
        self.skip = []
        self.parts = []
        self._output_length = 0

    def _emit(self, fragment):
        # Escaping, normalizing tags and inserting literal markers can expand
        # the sanitized output. Bound it before retaining each fragment;
        # never pass a silently truncated HTML document to the renderer.
        length = self._output_length + len(fragment)
        if length > MAX_HTML:
            raise NotesError("preview-limit")
        self.parts.append(fragment)
        self._output_length = length

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
        elif not self.in_body:
            return
        elif tag in SKIP:
            self.skip.append(tag)
        elif self.skip:
            return
        elif tag == "img":
            alt = dict(attrs).get("alt") if attrs else None
            self._emit(escape(f"[이미지: {alt}]", quote=False) if alt else "[이미지]")
        elif tag in OPEN_TAGS:
            if not attrs:
                self._emit(OPEN_TAGS[tag])
                return
            # Keep last-attribute-wins behavior for malformed duplicates.
            attributes = dict(attrs)
            raw_style = attributes.get("style")
            style = self._style(raw_style) if raw_style else ""
            self._emit(f'<{tag} style="{style}">' if style else OPEN_TAGS[tag])
            # Qt serializes task-list markers as li class=checked/unchecked.
            # Emit only a literal marker, never pass the class or CSS through.
            if tag == "li":
                marker = TASK_MARKERS.get(attributes.get("class"))
                if marker:
                    self._emit(marker)

    def handle_endtag(self, tag):
        if tag == "body":
            self.in_body = False
        elif not self.in_body:
            return
        elif self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
        elif tag in CLOSE_TAGS:
            self._emit(CLOSE_TAGS[tag])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.in_body and not self.skip:
            self._emit(escape(data, quote=False))


def safe_preview_html(source, fixed_font="monospace"):
    if len(source) > MAX_HTML:
        raise NotesError("preview-limit")
    parser = _PreviewHTML(fixed_font)
    parser.feed(source)
    parser.close()
    return "".join(parser.parts)


def render_preview(body):
    """Parse with Qt's native Markdown reader, without laying out resources."""
    if type(body) is not str or len(body) > MAX_BODY:
        raise NotesError("preview-limit")
    # Match document import: CRLF and lone CR are Markdown line endings too.
    # Normalize only the preview, not the stored note or its size limit.
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    if body.count("\n") >= MAX_PREVIEW_LINES:
        raise NotesError("preview-limit")
    # Import lazily so the HTML boundary can be tested without Qt.
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QFontDatabase, QTextDocument

    class OfflineDocument(QTextDocument):
        def loadResource(self, resource_type, url):
            return QByteArray()

    document = OfflineDocument()
    document.setLayoutEnabled(False)
    features = QTextDocument.MarkdownFeature
    document.setMarkdown(body, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
    fixed_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    return safe_preview_html(document.toHtml(), fixed_font)
