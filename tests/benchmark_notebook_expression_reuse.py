"""Compare notebook evaluation after real edits, preserving complete results."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native import calculation_notebook as current


def load(path):
    spec = importlib.util.spec_from_file_location('apps.native._notebook_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(case):
    suffix = [f'v{i}=({i}+7/3)*5+(17/6-2)%+11/13+7/9+5/11' for i in range(1,128)]
    if case == 'dependent':
        suffix = [f'v{i}=$ans+{i}/3' for i in range(1,128)]
    if case == 'mixed':
        suffix[::4] = [f'v{i}=$a+{i}/3' for i in range(1,128,4)]
    before = '\n'.join(['a=2',*suffix])
    after = before.replace('a=2','a=4',1)
    if case == 'tail':
        after = before.rsplit('\n',1)[0]+'\n2+3'
    if case == 'cold':
        before = None
    return before, after


def quantiles(raw):
    ordered = sorted(raw)
    return {f'p{int(q*100)}': ordered[math.ceil(q*len(raw))-1] for q in (.5,.95,.99)}


def run(old,case):
    before,after = fixture(case)
    expected = old.evaluate_notebook(after)
    raw = {'baseline':[], 'candidate':[]}
    calls = {}
    for name,module in [('baseline',old),('candidate',current)]:
        evaluator = module.NotebookEvaluator()
        if before is not None:
            evaluator.evaluate(before)
        with patch.object(module,'calculate',wraps=module.calculate) as calculate:
            assert evaluator.evaluate(after)==expected
            calls[name]=calculate.call_count
    for i in range(-5,101):
        for key in ('baseline','candidate') if i%2==0 else ('candidate','baseline'):
            evaluator = (old if key=='baseline' else current).NotebookEvaluator()
            if before is not None:
                evaluator.evaluate(before)
            start=time.perf_counter_ns()
            value=evaluator.evaluate(after)
            elapsed=(time.perf_counter_ns()-start)/1e6
            assert value==expected
            if i>=0:
                raw[key].append(elapsed)
    return dict(case=case, calls=calls, raw=raw, summary={k:quantiles(v) for k,v in raw.items()})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline',type=Path)
    parser.add_argument('--case',choices=['independent','mixed','dependent','tail','cold'])
    args=parser.parse_args()
    old=load(args.baseline.resolve())
    cases=[args.case] if args.case else ['independent','mixed','dependent','tail','cold']
    print(json.dumps(dict(python=sys.version,units='ms',samples=101,warmups=5,
                          results=[run(old,case) for case in cases]),indent=2))
