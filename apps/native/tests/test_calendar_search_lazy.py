"""Calendar search equivalence, bounded snapshot and lazy detail normalization."""
import random
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import calendar_core as core


def row(i, title, details, day='2026-12-09'):
    return (f'{i:032x}', 1, day, title, i % 2, '', '', details, day, 'none', '')


def reference(store, query):
    terms = unicodedata.normalize('NFC', query).casefold().split()
    if not terms:
        return []
    rows = [dict(r) for r in store.db.execute(
        'SELECT * FROM events ORDER BY day,start,title,id LIMIT ?', (core.MAX_EVENTS + 1,))]
    if len(rows) > core.MAX_EVENTS:
        raise ValueError('event-limit')
    result = []
    for r in rows:
        haystack = unicodedata.normalize('NFC', r['title'] + ' ' + r['details'] + ' ' + r['day']).casefold()
        if all(t in haystack for t in terms):
            r['allDay'] = bool(r['allDay'])
            result.append(r)
    return result


class CalendarSearchLazyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = core.CalendarStore(Path(tmp.name) / 'private/calendar.sqlite')
        self.addCleanup(self.store.close)

    def put(self, rows):
        self.store.db.executemany('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)

    def test_title_match_does_not_normalize_details(self):
        self.put([row(0, '프로젝트 alpha', '숨겨진 long content ' * 100)])
        calls = []
        original = unicodedata.normalize
        def normalize(form, value):
            calls.append(value)
            return original(form, value)
        with patch.object(unicodedata, 'normalize', side_effect=normalize):
            self.assertEqual(len(self.store.search('alpha')), 1)
        self.assertTrue(all('숨겨진' not in s for s in calls), calls)

    def test_unicode_reference_and_order(self):
        rng = random.Random(7)
        pieces = ['A','ß','한','한','e\u0301','É','α','Σ','ς','\u0301','\u0344','\u200d',' ','\t','😀','İ','i\u0307','12','-']
        self.put([row(i, ''.join(rng.choices(pieces,k=15)), ''.join(rng.choices(pieces,k=80)),
                      f'2026-12-{i%28+1:02}') for i in range(500)])
        for q in pieces + [a + ' ' + b for a in pieces for b in pieces]:
            self.assertEqual(self.store.search(q), reference(self.store,q), repr(q))

    def test_limit_applies_even_to_nonmatches(self):
        self.put([row(i,'title','body') for i in range(core.MAX_EVENTS + 1)])
        with self.assertRaisesRegex(ValueError,'event-limit'):
            self.store.search('notfound')

    def test_invalid_queries(self):
        for q in [None,123,'a\n','a\r','a\0','x'*121,'\ud800']:
            with self.assertRaises((ValueError,UnicodeError)):
                self.store.search(q)


if __name__ == '__main__':
    unittest.main()
