"""Real WAV/APIC import A/B. One fresh artwork cache per batch, OS warm."""
import argparse
import importlib.util
from io import BytesIO
import json
import math
from pathlib import Path
import random
import sys
import tempfile
import time
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native import music_core as current
from apps.native.tests.test_music_batch_art import audio


def load(path):
    spec = importlib.util.spec_from_file_location('apps.native._music_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def picture(seed, fmt):
    image = Image.frombytes('RGB', (768, 512), random.Random(seed).randbytes(768 * 512 * 3))
    out = BytesIO()
    image.save(out, fmt)
    return out.getvalue()


def quantiles(raw):
    ordered = sorted(raw)
    return {f'p{int(q*100)}': ordered[math.ceil(q*len(raw))-1] for q in (.5, .95, .99)}


def run(old, case):
    with tempfile.TemporaryDirectory() as tmp:
        count = 1 if case == 'single' else 8
        covers = [picture(i, 'PNG' if i % 2 == 0 else 'JPEG') for i in range(count)]
        indices = [0]*count if case in ('single', 'shared') else list(range(count)) if case == 'distinct' else [i%2 for i in range(count)]
        paths = [audio(Path(tmp)/f'{i}.wav', None if case == 'no-art' else covers[indices[i]]) for i in range(count)]
        expected = old.inspect_batch(paths)
        raw = {'baseline': [], 'candidate': []}
        renders = {}
        for name, module in [('baseline', old), ('candidate', current)]:
            with patch.object(module, 'thumbnail', wraps=module.thumbnail) as render:
                assert module.inspect_batch(paths) == expected
                renders[name] = render.call_count
        for i in range(-5, 101):
            for label in ('baseline','candidate') if i%2 == 0 else ('candidate','baseline'):
                module = old if label == 'baseline' else current
                start = time.perf_counter_ns()
                result = module.inspect_batch(paths)
                elapsed = (time.perf_counter_ns()-start)/1e6
                assert result == expected
                if i >= 0:
                    raw[label].append(elapsed)
        return dict(case=case, tracks=count, renders=renders, raw=raw,
                    summary={k:quantiles(v) for k,v in raw.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--case', choices=['shared','two-albums','distinct','single','no-art'], required=True)
    args = parser.parse_args()
    print(json.dumps(dict(python=sys.version, pillow=Image.__version__, samples=101, warmups=5,
                          units='ms per batch', result=run(load(args.baseline), args.case)), indent=2))
