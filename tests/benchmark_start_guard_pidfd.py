"""Compare real child exit event waits with inherited blocked SIGCHLD."""
import argparse
import importlib.util
import json
import selectors
import signal
import sys
import time
from pathlib import Path
from unittest.mock import patch


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    args = parser.parse_args()
    modules = [load(args.baseline, 'baseline'), load(args.candidate, 'candidate')]
    samples = [[], []]
    for i in range(3):
        for j in (i % 2, 1 - i % 2):
            module = modules[j]
            base = selectors.DefaultSelector
            counts = []
            class Observe(base):
                def select(self, timeout=None):
                    ready = super().select(timeout)
                    counts.append((timeout, len(ready)))
                    return ready
            mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})
            start = time.perf_counter()
            try:
                with patch.object(module.selectors, 'DefaultSelector', Observe):
                    result = module._child([sys.executable, '-c', 'import time; time.sleep(1.1)'])
                    if result != (0, False):
                        raise RuntimeError('child outcome changed')
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
            samples[j].append({'waits': len(counts), 'empty_wakes': sum(n == 0 for _, n in counts),
                               'elapsed_ms': (time.perf_counter()-start)*1000})
    print(json.dumps(dict(zip(('baseline', 'candidate'), samples)), indent=2))


if __name__ == '__main__':
    main()
