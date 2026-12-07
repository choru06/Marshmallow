"""Bounded OPML exchange, with no network access or overwrite."""
import hashlib
import os
from pathlib import Path
import re
import stat
import uuid
import xml.etree.ElementTree as ET
from .reader_core import MAX_FEEDS, https_url, plain

MAX_OPML = 256 * 1024
MAX_OUTLINES = 1024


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
        rows.append((url, plain(item.get('title') or item.get('text') or '', 256) or url))
    if not rows:
        raise ValueError('empty-opml')
    return rows


def load_opml(path):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError('invalid-path')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_OPML:
            raise ValueError('opml-limit')
        raw = stream.read(MAX_OPML + 1)
        after = os.fstat(stream.fileno())
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or len(raw) != before.st_size:
            raise ValueError('changed-file')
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
        ET.SubElement(body, 'outline', type='rss', text=row['title'], title=row['title'], xmlUrl=https_url(row['url']))
    data = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    if len(data) > MAX_OPML:
        raise ValueError('opml-limit')
    return data


def save_opml(path, data):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() != '.opml' or len(data) > MAX_OPML:
        raise ValueError('invalid-path')
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    name = '.mallow-opml-' + uuid.uuid4().hex
    created = published = False
    durable = True
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent)
        created = True
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        actual = os.stat(path.parent, follow_symlinks=False)
        pinned = os.fstat(parent)
        if (actual.st_dev, actual.st_ino) != (pinned.st_dev, pinned.st_ino):
            raise ValueError('changed-directory')
        os.link(name, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        published = True
    finally:
        try:
            if created:
                os.unlink(name, dir_fd=parent)
            if published:
                os.fsync(parent)
        except OSError:
            if not published:
                raise
            durable = False
        finally:
            os.close(parent)
    return durable
