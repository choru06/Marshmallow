"""Bounded OPML exchange, with no network access or overwrite."""
import errno
import hashlib
import os
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET
from .reader_core import MAX_FEEDS, https_url
from .notes_files import read_regular_file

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
        # XML attributes are already decoded plain text, not HTML.
        # A second HTML parse loses literal tags and double-decodes entities.
        title = item.get('title', '')
        label = title if title.strip() else item.get('text', '')
        rows.append((url, label[:256] if label.strip() else url))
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
        ET.SubElement(body, 'outline', type='rss', text=row['title'], title=row['title'], xmlUrl=https_url(row['url']))
    data = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    if len(data) > MAX_OPML:
        raise ValueError('opml-limit')
    return data


def _check_parent(path, directory):
    if not os.path.samestat(path.parent.lstat(), os.fstat(directory)):
        raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path.parent)


def save_opml(path, data):
    path = Path(path)
    if not path.is_absolute() or path.suffix.lower() != '.opml' or len(data) > MAX_OPML:
        raise ValueError('invalid-path')
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        temporary = '.mallow-opml-' + uuid.uuid4().hex
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        published = False
        try:
            try:
                with os.fdopen(fd, 'wb', closefd=False) as stream:
                    stream.write(data)
                    stream.flush()
                    written = os.fstat(fd)
                    os.fsync(fd)
                _check_parent(path, directory)
                current = os.fstat(fd)
                if (current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (
                    written.st_size, written.st_mtime_ns, written.st_ctime_ns
                ):
                    raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                # Link the verified inode and fail if the destination already exists.
                os.link(f'/proc/self/fd/{fd}', path.name, dst_dir_fd=directory, follow_symlinks=True)
                published = True
            finally:
                os.unlink(temporary, dir_fd=directory)
            linked = os.fstat(fd)
            os.fsync(directory)
            _check_parent(path, directory)
            named = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            return (os.path.samestat(linked, named)
                    and (linked.st_size, linked.st_mtime_ns) == (written.st_size, written.st_mtime_ns)
                    and (linked.st_size, linked.st_mtime_ns, linked.st_ctime_ns)
                    == (named.st_size, named.st_mtime_ns, named.st_ctime_ns))
        except OSError:
            # A publication with unconfirmed durability must keep the published file.
            if published:
                return False
            raise
        finally:
            os.close(fd)
    finally:
        os.close(directory)
