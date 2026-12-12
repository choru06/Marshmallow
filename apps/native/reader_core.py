"""Bounded RSS/Atom parsing and local reading state; no active HTML."""
from contextlib import contextmanager
from itertools import islice
import hashlib
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import urlsplit, urljoin
import xml.etree.ElementTree as ET
from .notes_store import PrivateStorageIdentity, search_key

MAX_FEED = 1024 * 1024
MAX_ITEMS = 200
MAX_FEEDS = 32
MAX_ARTICLES = 500
MAX_MERGE_ROWS = MAX_ARTICLES
MAX_BODY = 8192
# HTMLParser.close() repeatedly rescans incomplete markup during recovery.
MAX_INCOMPLETE_HTML = 2048
# Bound SQLite's row and string materialization, including externally edited
# databases. Allow the complete maximum UTF-8 article, normalized search
# strings (which can expand), and SQLite record/sort-key overhead.
MAX_READER_ROW_BYTES = 128 * 1024
MAX_LIST = 500
PAGE_SIZE = 100
ATOM = '{http://www.w3.org/2005/Atom}'
UNSAFE_URL = re.compile(r'[^!-~]|\\')
ARTICLE_ID = re.compile(r'[0-9a-f]{64}')
SCHEMAS = {
    'feeds': 'CREATE TABLE feeds (id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL)',
    'articles': '''CREATE TABLE articles (id TEXT PRIMARY KEY, feed TEXT NOT NULL, title TEXT NOT NULL,
        link TEXT NOT NULL, body TEXT NOT NULL, published TEXT NOT NULL, seen INTEGER NOT NULL,
        unread INTEGER NOT NULL, starred INTEGER NOT NULL, FOREIGN KEY(feed) REFERENCES feeds(id))''',
}

INDEXES = {
    'articles_feed_seen': 'CREATE INDEX articles_feed_seen ON articles(feed, seen DESC, id)',
    'articles_seen': 'CREATE INDEX articles_seen ON articles(seen DESC, id)',
    'articles_unread_feed': 'CREATE INDEX articles_unread_feed ON articles(feed) WHERE unread=1',
}


def https_url(value):
    if type(value) is not str or not 0 < len(value) <= 2048 or UNSAFE_URL.search(value):
        raise ValueError('invalid-url')
    url = urlsplit(value)
    if (url.scheme != 'https' or not url.hostname or url.username is not None or url.password is not None
            or url.port not in (None, 443) or url.fragment or not re.fullmatch(r'[a-z0-9.-]+', url.hostname)
            or '.' not in url.hostname or url.hostname.endswith('.')):
        raise ValueError('invalid-url')
    return value


class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'iframe', 'object', 'template'):
            self.hidden += 1
        elif not self.hidden and tag in ('p', 'br', 'div', 'li', 'h1', 'h2', 'h3', 'blockquote'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'iframe', 'object', 'template') and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in ('p', 'div', 'li', 'blockquote'):
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value, limit):
    # XML already decoded its text. With no tag opener or entity marker,
    # HTMLParser would only emit this same string as ordinary data.
    if type(value) is not str or '<' in value or '&' in value:
        parser = Plain()
        parser.feed(value)
        # CPython HTMLParser keeps the unconsumed suffix in rawdata. Bound
        # malformed-markup recovery, not the size of a complete article or
        # an ordinary text/entity suffix (which closes in linear time).
        pending = parser.rawdata
        if len(pending) > MAX_INCOMPLETE_HTML and '<' in pending:
            raise ValueError('html-incomplete-limit')
        parser.close()
        value = ''.join(parser.parts)
    return _bounded_plain_text(value, limit)


def _normalized_lines(value):
    lines = value.splitlines()
    if len(lines) == 1:
        return ' '.join(lines[0].split())
    return '\n'.join(' '.join(line.split()) for line in lines if line.strip())


def _bounded_plain_text(value, limit):
    # Normalizing any prefix yields a prefix of the full normalized text:
    # whitespace at its right edge can only contribute a later separator.
    # Try a bounded slice first when the input is much larger than output.
    if limit >= 0:
        prefix_size = max(4096, 2 * limit)
        if len(value) > prefix_size:
            prefix = _normalized_lines(value[:prefix_size])
            if len(prefix) >= limit:
                return prefix[:limit]
            # Preserve late visible text in whitespace-heavy documents.
    return _normalized_lines(value)[:limit]


def content(node, tag):
    child = node.find(tag)
    if child is None:
        return ''
    return ''.join(child.itertext()) if len(child) else child.text or ''


def atom_text(node, tag, limit):
    child = node.find(tag)
    if child is None:
        return ''
    kind = child.get('type', 'text')
    if kind == 'xhtml':
        # Atom XHTML has a real XML subtree, not an escaped HTML string.
        # Walk iteratively to avoid recursion on deeply nested feed markup.
        namespace = '{http://www.w3.org/1999/xhtml}'
        wrapper = child.find(namespace + 'div')
        if wrapper is None:
            return ''
        parser = Plain()
        stack = [(wrapper, False)]
        while stack:
            element, closing = stack.pop()
            if closing:
                parser.handle_endtag(element.tag[len(namespace):])
                parser.handle_data(element.tail or '')
                continue
            if not element.tag.startswith(namespace):
                parser.handle_data(element.tail or '')
                continue
            name = element.tag[len(namespace):]
            if name in ('script', 'style', 'iframe', 'object', 'template'):
                parser.handle_data(element.tail or '')
                continue
            parser.handle_starttag(name, ())
            parser.handle_data(element.text or '')
            stack.append((element, True))
            stack.extend((sub, False) for sub in reversed(element))
        value = ''.join(parser.parts)
    elif kind == 'text':
        # Literal angle brackets in a plain Atom text construct are text.
        value = ''.join(child.itertext())
    else:
        # Keep existing escaped HTML compatibility for other declared types.
        return plain(''.join(child.itertext()), limit)
    return _bounded_plain_text(value, limit)


def _https_reference(base, value):
    if not value or len(value) > 2048:
        return ''
    try:
        return https_url(urljoin(base, value))
    except ValueError:
        return ''


def _atom_base(parent, node):
    value = node.get('{http://www.w3.org/XML/1998/namespace}base', '')
    return _https_reference(parent, value) if value else parent


def parse_feed(raw, url):
    https_url(url)
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_FEED:
        raise ValueError('feed-limit')
    text = raw.decode('utf-8-sig')
    if '\0' in text or re.search(r'<!\s*(?:DOCTYPE|ENTITY)', text, re.I):
        raise ValueError('unsafe-xml')
    root = ET.fromstring(text)
    if root.tag == 'rss':
        node = root.find('channel')
        if node is None:
            raise ValueError('invalid-feed')
        tag = ''
        entries = node.iterfind('item')
    elif root.tag == ATOM + 'feed':
        node, tag = root, ATOM
        entries = node.iterfind(tag + 'entry')
    else:
        raise ValueError('invalid-feed')
    title = (atom_text(node, tag+'title', 256) if tag else plain(content(node, 'title'), 256)) or urlsplit(url).hostname
    feed_base = _atom_base(url, node) if tag else url
    items, used = [], set()
    for entry in islice(entries, MAX_ITEMS):
        name = (atom_text(entry, tag+'title', 256) if tag else plain(content(entry, 'title'), 256)) or '(제목 없음)'
        alternate = next((e for e in entry.iterfind(tag+'link') if e.get('rel', 'alternate') == 'alternate'), None) if tag else None
        href = (alternate.get('href', '') if alternate is not None else '') if tag else content(entry, 'link')
        # Retain the old fallback identity for feeds missing the required ID.
        try:
            legacy_link = https_url(urljoin(url, href)) if href else ''
        except ValueError:
            legacy_link = ''
        link = (_https_reference(_atom_base(_atom_base(feed_base, entry), alternate), href)
                if alternate is not None else legacy_link)
        date = content(entry, tag+'published') or content(entry, tag+'updated') if tag else content(entry, 'pubDate')
        identity = content(entry, tag+'id' if tag else 'guid') or legacy_link or (plain(content(entry, tag+'title'), 256) or '(제목 없음)') + '\n' + date
        key = hashlib.sha256(identity.encode('utf-8')).hexdigest()
        if key in used:
            continue
        used.add(key)
        if tag:
            body = atom_text(entry, tag+'content', MAX_BODY) or atom_text(entry, tag+'summary', MAX_BODY)
        else:
            body = plain(content(entry, '{http://purl.org/rss/1.0/modules/content/}encoded') or content(entry, 'description'), MAX_BODY)
        items.append(dict(key=key, title=name, link=link, body=body, published=plain(date, 128)))
    return title, items, next(entries, None) is not None


def data_path():
    configured = os.environ.get('XDG_DATA_HOME', '')
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'reader' / 'feeds.sqlite3'


def matches_terms(title, body, query):
    title_key = search_key(title)
    body_key = None
    for term in query.split():
        if term in title_key:
            continue
        if body is None:
            return False
        if body_key is None:
            body_key = search_key(body)
        if term not in body_key:
            return False
    return True


class ReaderStore:
    def __init__(self, path):
        self._storage = PrivateStorageIdentity(path)
        self.db = sqlite3.connect(self._storage.path, timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.create_function('search_key', 1, search_key, deterministic=True)
        self.db.create_function('matches_terms', 3, matches_terms, deterministic=True)
        try:
            self._storage.check()
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_READER_ROW_BYTES)
            self.db.execute('PRAGMA trusted_schema=OFF')
            self.db.execute('PRAGMA foreign_keys=ON')
            self._initialize()
        except BaseException:
            self.db.close()
            raise

    def _schema_state(self):
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        objects = self.db.execute(
            "SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 6").fetchall()
        return version, objects

    @staticmethod
    def _matches(objects, indexes):
        expected = {name: ('table', sql) for name, sql in SCHEMAS.items()}
        if indexes:
            expected.update({name: ('index', sql) for name, sql in INDEXES.items()})
        return (len(objects) == len(expected) and all(
            row['name'] in expected and row['type'] == expected[row['name']][0]
            and ' '.join((row['sql'] or '').split()) == ' '.join(expected[row['name']][1].split())
            for row in objects))

    def _initialize(self):
        # Verify a current database without reserving the writer. Release the
        # read snapshot before creating/migrating, then recheck under the lock.
        with self.transaction(write=False):
            version, objects = self._schema_state()
            if version == 2:
                if not self._matches(objects, True):
                    raise ValueError('unsupported-schema')
                return
            if not ((version == 0 and not objects) or (version == 1 and self._matches(objects, False))):
                raise ValueError('unsupported-schema')
        with self.transaction():
            version, objects = self._schema_state()
            if version == 2 and self._matches(objects, True):
                return
            if version == 0 and not objects:
                for schema in SCHEMAS.values():
                    self.db.execute(schema)
            elif version != 1 or not self._matches(objects, False):
                raise ValueError('unsupported-schema')
            for schema in INDEXES.values():
                self.db.execute(schema)
            self.db.execute('PRAGMA user_version=2')

    @contextmanager
    def transaction(self, *, write=True):
        self._storage.check()
        self.db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield
            self._storage.check()
            self.db.execute('COMMIT')
            self._storage.check()
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def close(self):
        self.db.close()

    def _read_rows(self, sql, args=()):
        # Materialize under the observed storage identity; this also works
        # inside the existing OPML import write transaction.
        self._storage.check()
        rows = self.db.execute(sql, args).fetchall()
        self._storage.check()
        return rows

    def feeds(self):
        return [dict(row) for row in self._read_rows('SELECT id,url,title FROM feeds ORDER BY title,id LIMIT ?', (MAX_FEEDS,))]

    def merge(self, url, title, items, *, existing=False):
        https_url(url)
        feed = hashlib.sha256(url.encode()).hexdigest()
        with self.transaction():
            found = self.db.execute('SELECT id FROM feeds WHERE id=?', (feed,)).fetchone()
            if not found:
                if existing:
                    raise ValueError('feed-removed')
                if self.db.execute('SELECT count(*) FROM feeds').fetchone()[0] >= MAX_FEEDS:
                    raise ValueError('feed-limit')
                self.db.execute('INSERT INTO feeds VALUES (?,?,?)', (feed,url,title))
            else:
                self.db.execute('UPDATE feeds SET title=? WHERE id=? AND title IS NOT ?', (title,feed,title))
            # Reserve a non-overlapping arrival range under the writer lock.
            # Wall time remains a compatible seed, never an ordering authority.
            items = tuple(islice(items, MAX_MERGE_ROWS + 1))
            if len(items) > MAX_MERGE_ROWS:
                raise ValueError('article-limit')
            latest = self.db.execute('SELECT max(seen) FROM articles').fetchone()[0]
            seen = time.time_ns() if latest is None else max(time.time_ns(), latest + len(items))
            if items and seen > 2**63 - 1:
                raise ValueError('article-order-limit')
            def article_values():
                for i, row in enumerate(items):
                    aid = hashlib.sha256((feed+row['key']).encode()).hexdigest()
                    yield (aid,feed,row['title'],row['link'],row['body'],row['published'],seen-i,1,0)
            # Preserve input order and existing reading state. Refreshing a
            # feed with identical contents need not update the stored row.
            self.db.executemany('''INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,link=excluded.link,body=excluded.body,published=excluded.published
                WHERE articles.title IS NOT excluded.title OR articles.link IS NOT excluded.link
                    OR articles.body IS NOT excluded.body OR articles.published IS NOT excluded.published''',
                article_values())
            excess = self.db.execute('SELECT count(*) FROM articles WHERE feed=?', (feed,)).fetchone()[0]-MAX_ARTICLES
            if excess > 0:
                self.db.execute('DELETE FROM articles WHERE id IN (SELECT id FROM articles WHERE feed=? AND starred=0 ORDER BY seen,id LIMIT ?)', (feed,excess))
        return feed

    @staticmethod
    def _article_filter(feed, mode, query, body_search, oldest):
        if (type(feed) is not str or mode not in ('all','unread','starred')
                or type(query) is not str or len(query)>120
                or type(body_search) is not bool or type(oldest) is not bool):
            raise ValueError('invalid-filter')
        where, args = ['1'], []
        if feed:
            where.append('feed=?'); args.append(feed)
        if mode != 'all':
            where.append('unread=1' if mode == 'unread' else 'starred=1')
        terms = search_key(query).split()
        if len(terms) > 1:
            # Normalize each field at most once per row, keeping the original
            # per-term title-or-body semantics. Single-term searches retain
            # SQLite's cheap instr path and lazy body evaluation.
            where.append('matches_terms(title,body,?)' if body_search else 'matches_terms(title,NULL,?)')
            args.append(' '.join(terms))
        else:
            for term in terms:
                where.append('(instr(search_key(title),?)>0 OR instr(search_key(body),?)>0)' if body_search else 'instr(search_key(title),?)>0')
                args.extend([term, term] if body_search else [term])
        return ' AND '.join(where), args, 'ASC' if oldest else 'DESC'

    def articles(self, feed='', mode='all', query='', body_search=False, oldest=False):
        where, args, order = self._article_filter(feed, mode, query, body_search, oldest)
        sql = ('SELECT id,feed,title,published,unread,starred FROM articles WHERE ' + where
               + ' ORDER BY seen ' + order + ',id LIMIT ?')
        return [dict(row) for row in self._read_rows(sql, (*args, MAX_LIST))]

    def article_page(self, feed='', mode='all', query='', body_search=False, oldest=False, offset=0):
        capacity = MAX_FEEDS * MAX_ARTICLES
        if type(offset) is not int or not 0 <= offset <= capacity or offset % PAGE_SIZE:
            raise ValueError('invalid-page')
        where, args, order = self._article_filter(feed, mode, query, body_search, oldest)
        # Body matching can normalize thousands of long articles. Count and
        # page from a single bounded materialization of keys, not two scans.
        # Unfiltered/title-only paths retain their existing index-driven plan.
        if body_search and query.strip():
            sql = (f'WITH matched AS MATERIALIZED (SELECT rowid AS rid,id,seen FROM articles WHERE {where} LIMIT ?), '
                   'tally AS (SELECT count(*) AS total FROM matched), '
                   f'page AS (SELECT rid,id,seen FROM matched ORDER BY seen {order},id LIMIT ? OFFSET '
                   '(SELECT min(?,max(0,(total-1)/?*?)) FROM tally)) '
                   'SELECT tally.total,a.id,a.feed,a.title,a.published,a.unread,a.starred '
                   'FROM tally LEFT JOIN page ON 1 LEFT JOIN articles a ON a.rowid=page.rid '
                   f'ORDER BY page.seen {order},page.id')
            records = self._read_rows(sql, (*args, capacity + 1, PAGE_SIZE, offset,
                                             PAGE_SIZE, PAGE_SIZE))
            total = records[0]['total']
            if total > capacity:
                raise ValueError('article-limit')
            offset = min(offset, max(0, (total - 1) // PAGE_SIZE * PAGE_SIZE))
            rows = [{k: record[k] for k in record.keys() if k != 'total'}
                    for record in records] if total else []
            return dict(rows=rows, total=total, offset=offset, pageSize=PAGE_SIZE)
        # Count and page must describe the same SQLite read snapshot, even
        # when another window refreshes or changes the reading state.
        with self.transaction(write=False):
            total = self.db.execute('SELECT count(*) FROM articles WHERE ' + where, args).fetchone()[0]
            if total > capacity:
                raise ValueError('article-limit')
            # The same read snapshot cannot contain a page when its count is zero.
            # Still exit through transaction() so storage checks and COMMIT run.
            if total == 0:
                return dict(rows=[], total=0, offset=0, pageSize=PAGE_SIZE)
            offset = min(offset, max(0, (total - 1) // PAGE_SIZE * PAGE_SIZE))
            sql = ('SELECT id,feed,title,published,unread,starred FROM articles WHERE ' + where
                   + ' ORDER BY seen ' + order + ',id LIMIT ? OFFSET ?')
            rows = [dict(row) for row in self.db.execute(sql, (*args, PAGE_SIZE, offset))]
        return dict(rows=rows, total=total, offset=offset, pageSize=PAGE_SIZE)

    def unread_counts(self):
        return {row['feed']: row['count'] for row in self._read_rows(
            'SELECT feed,count(*) AS count FROM articles WHERE unread=1 GROUP BY feed')}

    def feed_snapshot(self):
        """Feed metadata and unread badges from the same SQLite observation."""
        return [dict(row) for row in self._read_rows(
            'SELECT f.id,f.title,(SELECT count(*) FROM articles '
            'WHERE feed=f.id AND unread=1) AS unread FROM feeds AS f '
            'ORDER BY f.title,f.id LIMIT ?', (MAX_FEEDS,))]

    def matching_unread_ids(self, feed='', mode='all', query='', body_search=False, oldest=False):
        where, args, order = self._article_filter(feed, mode, query, body_search, oldest)
        sql = (f'SELECT id FROM articles WHERE {where} AND unread=1 '
               f'ORDER BY seen {order},id LIMIT ?')
        ids = [row['id'] for row in self._read_rows(sql, (*args, MAX_LIST + 1))]
        return ids[:MAX_LIST], len(ids) > MAX_LIST

    def mark_read_batch(self, ids):
        if not isinstance(ids, (list, tuple)) or not 0 < len(ids) <= MAX_LIST:
            raise ValueError('invalid-batch')
        if any(type(aid) is not str or not ARTICLE_ID.fullmatch(aid) for aid in ids):
            raise ValueError('invalid-batch')
        # All targets are validated before starting the write transaction.
        # The bounded IN list uses placeholders, not caller-supplied SQL.
        targets = tuple(dict.fromkeys(ids))
        with self.transaction():
            if len(targets) == 1:
                return self.db.execute('UPDATE articles SET unread=0 WHERE id=? AND unread=1', targets).rowcount
            # MAX_LIST=500 is below SQLite's default variable limit (999 even
            # on older SQLite). Honor a lower per-connection limit if exposed.
            limit = min(MAX_LIST, self.db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)) if hasattr(self.db, 'getlimit') else MAX_LIST
            if limit < 1:
                raise sqlite3.OperationalError('SQLite variable limit')
            changed = 0
            for start in range(0, len(targets), limit):
                batch = targets[start:start + limit]
                placeholders = ','.join('?' for _ in batch)
                changed += self.db.execute('UPDATE articles SET unread=0 WHERE unread=1 AND id IN (' + placeholders + ')', batch).rowcount
        return changed

    def detail(self, aid):
        rows = self._read_rows('SELECT * FROM articles WHERE id=?', (aid,))
        return dict(rows[0]) if rows else {}

    def flag(self, aid, field, value):
        if field not in ('unread','starred') or type(value) is not bool:
            raise ValueError('invalid-flag')
        with self.transaction():
            if self.db.execute('UPDATE articles SET '+field+'=? WHERE id=?', (int(value),aid)).rowcount != 1:
                raise ValueError('missing-article')

    def remove(self, feed):
        with self.transaction():
            self.db.execute('DELETE FROM articles WHERE feed=?', (feed,))
            if self.db.execute('DELETE FROM feeds WHERE id=?', (feed,)).rowcount != 1:
                raise ValueError('missing-feed')
