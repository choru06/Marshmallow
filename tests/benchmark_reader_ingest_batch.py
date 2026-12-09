"""A/B actual RSS/Atom XML parse and disk-backed SQLite acknowledgements.

python -B tests/benchmark_reader_ingest_batch.py OLD_READER.py [--cold]
"""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native import reader_core as current

URL = 'https://example.test/feed'


def load(path):
    spec = importlib.util.spec_from_file_location('apps.native._reader_benchmark', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(kind, count=200):
    tag = current.ATOM if kind == 'atom-rich' else ''
    root = ET.Element(tag+'feed' if tag else 'rss')
    channel = root if tag else ET.SubElement(root, 'channel')
    ET.SubElement(channel, tag+'title').text = '읽기 피드'
    for i in range(count):
        row = ET.SubElement(channel, tag+'entry' if tag else 'item')
        ET.SubElement(row, tag+'title').text = f'기사 {i}  제목'
        ET.SubElement(row, tag+'id' if tag else 'guid').text = str(i//2 if kind=='rss-duplicate' else i)
        link = ET.SubElement(row, tag+'link')
        address = f'https://example.test/articles/{i}?ref=feed&language=en'
        if tag:
            link.set('href', address)
        else:
            link.text = address
        body = ET.SubElement(row, tag+'content' if tag else 'description')
        if tag:
            body.set('type', 'html')
        body.text = ('<p>한글 &amp; news <b>bold</b></p><script>hide</script>' * 12
                     if tag else '한글 뉴스 Plain text  ' * 50)
        ET.SubElement(row, tag+'published' if tag else 'pubDate').text = '2026-01-01'
    return ET.tostring(root, encoding='utf-8')


def quantiles(samples):
    sorted_samples = sorted(samples)
    return {f'p{int(q*100)}': sorted_samples[math.ceil(q*len(samples))-1] for q in (.50,.95,.99)}


def paired(name, count, fn, expected):
    samples = {'baseline': [], 'candidate': []}
    for i in range(-5, count):
        for key in (('baseline','candidate') if i%2 == 0 else ('candidate','baseline')):
            elapsed, result = fn(key)
            assert result == expected, (name,key)
            if i >= 0:
                samples[key].append(elapsed)
    return dict(mode=name, raw=samples, summary={key:quantiles(value) for key,value in samples.items()})


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def run(old_path, count, cold):
    modules = {'baseline': load(old_path), 'candidate': current}
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for kind in ('rss-plain','atom-rich','rss-duplicate'):
            xml = fixture(kind)
            expected = digest(modules['baseline'].parse_feed(xml, URL))
            path = root / (kind+'.xml')
            path.write_bytes(xml)
            def measure(key):
                start = time.perf_counter_ns()
                if cold:
                    output = subprocess.check_output([sys.executable,'-B',__file__,'--child',
                        str(old_path if key=='baseline' else current.__file__),str(path)],timeout=10).decode().strip()
                    elapsed = (time.perf_counter_ns()-start)/1e6
                else:
                    result = modules[key].parse_feed(xml,URL)
                    elapsed = (time.perf_counter_ns()-start)/1e6
                    output = digest(result)
                return elapsed,output
            results.append(paired(kind+('-fresh-process' if cold else ''),count,measure,expected))
        if not cold:
            stores = {key:module.ReaderStore(root / key / 'reader.db') for key,module in modules.items()}
            try:
                ids = {}
                for key,store in stores.items():
                    # 16,000 articles across 32 feeds, all real SQLite rows.
                    for feed in range(32):
                        store.merge(f'https://example.test/{feed}',str(feed),[
                            dict(key=f'{i:064x}',title=f'Article {i}',link='',body='본문',published='') for i in range(500)])
                    ids[key] = [r[0] for r in store.db.execute('SELECT id FROM articles ORDER BY id')]
                assert ids['baseline']==ids['candidate']
                rng=random.Random(719)
                selected=rng.sample(ids['baseline'],500)
                for size in (1,100,500):
                    targets=selected[:size]
                    def measure(key):
                        store=stores[key]
                        # Reset outside timing, same durable DB transaction for both.
                        store.db.execute('UPDATE articles SET unread=1 WHERE unread=0')
                        start=time.perf_counter_ns()
                        changed=store.mark_read_batch(targets)
                        elapsed=(time.perf_counter_ns()-start)/1e6
                        result=sorted(r[0] for r in store.db.execute('SELECT id FROM articles WHERE unread=0'))
                        return elapsed,(changed,result)
                    results.append(paired('mark-read-'+str(size),count,measure,(size,sorted(targets))))
            finally:
                for store in stores.values(): store.close()
    return results


if __name__ == '__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--child':
        print(digest(load(Path(sys.argv[2])).parse_feed(Path(sys.argv[3]).read_bytes(),URL)))
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument('baseline',type=Path)
        parser.add_argument('--samples',type=int,default=101)
        parser.add_argument('--cold',action='store_true')
        args=parser.parse_args()
        if args.samples<100: parser.error('at least 100 samples for p99')
        print(json.dumps(dict(python=sys.version,sqlite=sqlite3.sqlite_version,units='ms',samples=args.samples,
            cold_process=args.cold,results=run(args.baseline.resolve(),args.samples,args.cold)),indent=2))
