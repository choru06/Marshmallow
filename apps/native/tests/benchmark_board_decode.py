"""A/B real Pillow preview import, raw timings and byte equality checks."""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
from PIL import Image, __version__ as pillow_version
from apps.native import board_core


def load_baseline(path):
    spec = importlib.util.spec_from_file_location('apps.native._board_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checksum(result):
    rows, skipped = result
    digest = hashlib.sha256(str(skipped).encode())
    for name, data in rows:
        digest.update(name.encode('utf-8') + b'\0' + len(data).to_bytes(8, 'big') + data)
    return digest.hexdigest()


def summary(samples):
    ordered = sorted(samples)
    return {f'p{int(q*100)}': ordered[math.ceil(q*len(samples))-1] for q in (.50,.95,.99)}


def fixture(root):
    rng = random.Random(754)
    paths = []
    for i in range(8):
        size = (640+i*8, 480+i*4)
        fmt = ('PNG','JPEG','WEBP')[i%3]
        mode = 'RGB' if fmt == 'JPEG' else 'RGBA'
        image = Image.frombytes(mode, size, rng.randbytes(size[0]*size[1]*len(mode)))
        exif = image.getexif()
        exif[274] = 1 if i%2 == 0 else 6
        path = root / f'fixture-{i}.{fmt.lower()}'
        image.save(path, format=fmt, exif=exif)
        paths.append(path)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--runs', type=int, default=101)
    parser.add_argument('--mode', choices=('warm','cold'), default='warm')
    args = parser.parse_args()
    if args.runs < 100:
        parser.error('at least 100 samples for p99')
    baseline = load_baseline(args.baseline.resolve())
    modules = {'baseline': baseline, 'candidate': board_core}
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        paths = fixture(Path(tmp))
        for label, subset in ([('single', paths[:1]), ('batch', paths)] if args.mode=='warm' else [('fresh-process-batch', paths)]):
            expected = baseline.inspect_batch(subset)
            assert len(expected[0]) == len(subset), 'invalid benchmark fixture'
            assert board_core.inspect_batch(subset) == expected
            digest = checksum(expected)
            raw = {name: [] for name in modules}
            program = ('import sys,hashlib,importlib.util; from pathlib import Path; '
                       'spec=importlib.util.spec_from_file_location("apps.native._board_measured",sys.argv[1]); '
                       'module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module); '
                       'rows,skipped=module.inspect_batch([Path(p) for p in sys.argv[2:]]); '
                       'digest=hashlib.sha256(str(skipped).encode()); '
                       '[(digest.update(name.encode("utf-8")+bytes(1)+len(data).to_bytes(8,"big")+data)) for name,data in rows]; '
                       'print(digest.hexdigest())')
            for index in range(-5,args.runs):
                for name in (('baseline','candidate') if index%2==0 else ('candidate','baseline')):
                    start = time.perf_counter_ns()
                    if args.mode=='cold':
                        result = subprocess.check_output([sys.executable,'-B','-c',program,
                            str(args.baseline.resolve()) if name=='baseline' else board_core.__file__,*map(str,subset)],text=True,timeout=30).strip()
                    else:
                        result = modules[name].inspect_batch(subset)
                    elapsed = (time.perf_counter_ns()-start)/1e6
                    assert result == (digest if args.mode=='cold' else expected)
                    if index >= 0:
                        raw[name].append(elapsed)
            results.append(dict(mode=label, images=len(subset), digest=digest, raw=raw,
                                summary={key:summary(value) for key,value in raw.items()}))
    print(json.dumps(dict(python=sys.version,pillow=pillow_version,runs=args.runs,units='ms',results=results),indent=2))


if __name__ == '__main__':
    main()
