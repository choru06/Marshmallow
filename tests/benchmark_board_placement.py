"""Compare exact board placement on the same input with 101 paired samples."""
import importlib.util
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native import board_core as candidate
from apps.native.tests.test_board_placement import row, outcome

spec = importlib.util.spec_from_file_location('apps.native._board_baseline', sys.argv[1])
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
fixtures = {
    'empty': ([],1), 'small': ([row(32,32,240)],1), 'empty-batch': ([],16),
    'grid-48': ([row(32+i%15*264,32+i//15*264,240) for i in range(48)],16),
    'large-36': ([row(32+i%6*650,32+i//6*650,720) for i in range(36)],16),
    'full-36': ([row(i%6*675,i//6*675,720) for i in range(36)],1),
    'offset-48': ([row(100+i%8*485,100+i//8*630,480) for i in range(48)],16),
}
results = []
for name,(rows,n) in fixtures.items():
    expected = outcome(base.insertion_positions,rows,n)
    batch = 64 if name in ('empty','small','empty-batch') else 4
    raw = {'base':[], 'candidate':[]}
    for i in range(-5,101):
        for key in ('base','candidate') if i%2==0 else ('candidate','base'):
            fn = base.insertion_positions if key=='base' else candidate.insertion_positions
            start = time.perf_counter_ns()
            for _ in range(batch):
                result = outcome(fn,rows,n)
            elapsed = (time.perf_counter_ns()-start)/1e6/batch
            assert result == expected
            if i >= 0:
                raw[key].append(elapsed)
    def quant(v):
        return [sorted(v)[math.ceil(q*len(v))-1] for q in (.5,.95,.99)]
    results.append(dict(name=name,rows=len(rows),count=n,batch=batch,result=expected,
                        raw=raw,summary={k:quant(v) for k,v in raw.items()}))
print(json.dumps(dict(samples=101,units='ms per operation',results=results),indent=2))
