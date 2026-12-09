"""Bounded OPML exchange, with no network access or overwrite."""
import hashlib
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from .reader_core import MAX_FEEDS, https_url
from .notes_files import publish_new_file, read_regular_file
from .notes_store import NotesError

MAX_OPML = 256 * 1024
MAX_OUTLINES = 1024


def _label(url, *values):
    for value in values:
        if type(value) is not str:
            raise ValueError('invalid-label')
        label = value[:256]
        if label.strip():
            if re.search(r'[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]', label):
                raise ValueError('invalid-label')
            return label
    return url[:256]


def parse_opml(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_OPML:
        raise ValueError('opml-limit')
    text = raw.decode('utf-8-sig')
    if '\0' in text or re.search(r'<!\s*(?:DOCTYPE|ENTITY)', text, re.I):
        raise ValueError('unsafe-xml')
    root = ET.fromstring(text)
    body = root.find('body')
    if root.tag != 'opml' or body is None:
        raise ValueError('invalid-opml')
    rows, seen = [], set()
    for count, item in enumerate(body.iter('outline'), 1):
        if count > MAX_OUTLINES:
            raise ValueError('opml-limit')
        url = item.get('xmlUrl')
        if url is None:
            continue
        https_url(url)
        if url in seen:
            continue
        seen.add(url)
        if len(rows) >= MAX_FEEDS:
            raise ValueError('feed-limit')
        # XML attributes are already decoded literal text, not HTML.
        rows.append((url, _label(url, item.get('title', ''), item.get('text', ''))))
    if not rows:
        raise ValueError('empty-opml')
    return rows


def load_opml(path):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError('invalid-path')
    raw = read_regular_file(path, MAX_OPML, 'opml-limit', 'opml-limit')
    return parse_opml(raw)


def import_subscriptions(store, rows):
    # One transaction: no partial imports, no updates to existing reading state.
    added = 0
    with store.transaction():
        current = {row['url'] for row in store.feeds()}
        for url, title in rows:
            https_url(url)
            if url in current:
                continue
            if len(current) >= MAX_FEEDS:
                raise ValueError('feed-limit')
            store.db.execute('INSERT INTO feeds VALUES (?,?,?)', (hashlib.sha256(url.encode()).hexdigest(), url, title))
            current.add(url)
            added += 1
    return added


def encode_opml(rows):
    root = ET.Element('opml', version='2.0')
    head = ET.SubElement(root, 'head')
    ET.SubElement(head, 'title').text = 'Marshmallow Reader'
    body = ET.SubElement(root, 'body')
    for row in rows:
        url = https_url(row['url'])
        label = _label(url, row['title'])
        ET.SubElement(body, 'outline', type='rss', text=label, title=label, xmlUrl=url)
    data = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    if len(data) > MAX_OPML:
        raise ValueError('opml-limit')
    return data


def save_opml(path, data, *, before_publish=None):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() != '.opml' or len(data) > MAX_OPML:
        raise ValueError('invalid-path')
    try:
        with publish_new_file(path, nofollow_parent=True, prefix='.mallow-opml-',
                              before_publish=before_publish) as stream:
            stream.write(data)
    except NotesError as exc:
        if exc.code == 'export-sync-failed':
            return False
        raise
    return True


def export_subscriptions(store, path):
    rows = store.feeds()
    if not rows:
        raise ValueError('empty-opml')
    return save_opml(path, encode_opml(rows), before_publish=store._storage.check)
