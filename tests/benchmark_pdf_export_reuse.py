"""Real PDFium export A/B; synthetic text and vector pages, no disk sync."""
import argparse
import importlib.util
from io import BytesIO
import json
import math
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native import pdf_core as current
from apps.native.tests.test_pdf_export_reuse import fixture, observation


def load(path):
    name = 'apps.native._pdf_baseline'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def canonical(data):
    # PDFium generates these metadata values, even on identical exports.
    data = re.sub(rb'/CreationDate\(D:[0-9]{14}\)', b'/CreationDate(D:00000000000000)', data)
    return re.sub(rb'/ID\[<[0-9A-F]{32}><[0-9A-F]{32}>\]', b'/ID[<' + b'0'*32 + b'><' + b'0'*32 + b'>]', data)


def export(module, docs, pages):
    out = BytesIO()
    module.export_pdf(docs, pages, out)
    return out.getvalue()


def quant(raw):
    ordered = sorted(raw)
    return [ordered[math.ceil(q*len(raw))-1] for q in (.5,.95,.99)]


def run(old, case):
    n = 100
    docs = tuple(old.Document(str(i), fixture(n,i*100),n) for i in range(4))
    cases = {
        'alternate2': tuple(old.Page(i%2,i//2,i%4) for i in range(80)),
        'grouped': tuple(old.Page(i//40,i%40,i%4) for i in range(80)),
        'roundrobin4': tuple(old.Page(i%4,i//4,i%4) for i in range(80)),
        'single': (old.Page(0,0,1),),
    }
    pages = cases[case]
    docs = docs if case == 'roundrobin4' else docs[:2]
    expected = export(old,docs,pages)
    actual = export(current,docs,pages)
    assert observation(expected) == observation(actual)
    assert canonical(actual) == canonical(expected)
    raw = {'baseline':[], 'candidate':[]}
    for i in range(-5,101):
        for key in ('baseline','candidate') if i%2==0 else ('candidate','baseline'):
            module = old if key=='baseline' else current
            start = time.perf_counter_ns()
            data = export(module,docs,pages)
            elapsed = (time.perf_counter_ns()-start)/1e6
            assert canonical(data) == canonical(expected)
            if i>=0:
                raw[key].append(elapsed)
    return dict(case=case, raw=raw, summary={key:quant(value) for key,value in raw.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline',type=Path)
    parser.add_argument('--case',choices=['alternate2','grouped','roundrobin4','single'],required=True)
    args = parser.parse_args()
    print(json.dumps(dict(python=sys.version,pypdfium2=str(current.pdfium.PYPDFIUM_INFO),
                          samples=101,warmups=5,units='ms',result=run(load(args.baseline),args.case)),indent=2))
