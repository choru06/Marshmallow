"""Compare actual baseline and candidate IoSampler with replayed /proc and scale fixtures.

python apps/native/tests/benchmark_process_io.py /tmp/baseline-process_io.py
"""
import importlib.util
from pathlib import Path
import random
import sys
import tempfile
import time


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HEADER = ('Inter-| Receive | Transmit\n'
          ' face |bytes packets errs drop fifo frame compressed multicast|'
          'bytes packets errs drop fifo colls carrier compressed\n')


def disk(n):
    return ''.join(f' 8 {i} disk{i} 1 0 {123456789012+i} 0 2 0 {876543210987+i} 0 0 0 0\n'
                   for i in range(n))


def net(n):
    return HEADER + ''.join(f' veth{i}: {123456789012+i} 0 0 0 0 0 0 0 {876543210987+i} 0 0 0 0 0 0 0\n'
                            for i in range(n))


def parity(a, b):
    rng = random.Random(303)
    checked = 0
    for name in ('_counter', '_name'):
        def capture(module, value):
            try:
                return 'ok', getattr(module, name)(value)
            except ValueError as error:
                return 'err', str(error)
        values = ['', '0', '0000', '0'*20, '0'*21, str(2**64-1), str(2**64), '١٢', '１２',
                  '²', '\u00a0', '\n', '+1', '-1', 'a'*64, 'a'*65']
        values += [chr(i) for i in range(0x10000)]
        values += [''.join(rng.choices('0123456789abcdefghijklmnopqrstuvwxyz-+!_.@ ١２\n\t\x00',
                                      k=rng.randrange(0,80))) for _ in range(15000)]
        for value in values:
            assert capture(a,value) == capture(b,value), (name, value)
            checked += 1
    for _ in range(10000):
        is_disk = rng.choice((True,False))
        text = (disk if is_disk else net)(rng.randrange(0,12))
        k = rng.randrange(len(text)+1)
        text = (text[:k] + rng.choice(('', '\n', '\u00a0', '\r', '1', '١', '\x00', '-', '0'*21))
                + text[k+rng.randrange(0,4):])
        assert a._parse(text,is_disk) == b._parse(text,is_disk), repr(text)
        checked += 1
    print('parity', checked)


def benchmark(a, b, name, d, n, repeat):
    assert a._parse(d, True) == b._parse(d, True)
    assert a._parse(n, False) == b._parse(n, False)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/'net').mkdir()
        (root/'diskstats').write_text(d)
        (root/'net/dev').write_text(n)
        samplers = [m.IoSampler() for m in (a,b)]
        ticks = [0,0]
        def run(k):
            start = time.perf_counter_ns()
            for _ in range(repeat):
                ticks[k] += 1
                samplers[k](root, lambda: ticks[k])
            return (time.perf_counter_ns()-start)/1e6
        for _ in range(5):
            run(0)
            run(1)
        results = [[],[]]
        for i in range(101):
            for k in ((0,1) if i%2==0 else (1,0)):
                results[k].append(run(k))
        quant = lambda xs: [round(sorted(xs)[i],3) for i in (50,95,99)]
        print(name, 'rows', len(d.splitlines()), len(n.splitlines())-2,
              'batch', repeat, 'old', quant(results[0]), 'new', quant(results[1]))


if __name__ == '__main__':
    a = load(Path(sys.argv[1]))
    b = load(Path(__file__).resolve().parents[1]/'process_io.py')
    parity(a,b)
    benchmark(a,b,'real', Path('/proc/diskstats').read_text(), Path('/proc/net/dev').read_text(),100)
    for size,repeat in ((32,100),(256,20),(1024,5)):
        benchmark(a,b,str(size),disk(size),net(size),repeat)
