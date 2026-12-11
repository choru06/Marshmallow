#!/usr/bin/env python3
"""Real disk scanner comparison: --baseline old/disk_scan.py --fixture deep_unicode."""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.native import disk_scan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--fixture', choices=('deep_unicode','deep_ascii','shallow'), required=True)
    parser.add_argument('--pin-cpu', action='store_true')
    args = parser.parse_args()
    if args.pin_cpu:
        os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
    spec = importlib.util.spec_from_file_location('baseline_disk_scan', args.baseline)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = root
        if args.fixture != 'shallow':
            part = ('프로젝트_캐릭터_텍스처_렌더링_' if args.fixture=='deep_unicode'
                    else 'project_asset_texture_render_')
            for i in range(16):
                folder /= part+str(i)
        folder.mkdir(parents=True,exist_ok=True)
        for i in range(5000):
            name = f'텍스처_{i:05d}.blend' if i%3==0 else f'render_{i:05d}.png'
            (folder/name).touch()
        os.link(folder/'텍스처_00000.blend',folder/'hardlink.blend')
        (folder/'symlink.png').symlink_to('텍스처_00000.blend')
        os.mkfifo(folder/'fifo')
        fd=os.open(os.fsencode(folder)+b'/invalid-\xff.blend',os.O_WRONLY|os.O_CREAT,0o600)
        os.close(fd)
        (folder/'subdir').mkdir()
        (folder/'subdir'/'child.txt').touch()
        expected=old.scan(root)
        functions={'baseline':old.scan,'candidate':disk_scan.scan}
        raw={key:[] for key in functions}
        for i in range(-3,101):
            for key in (list(functions) if i%2==0 else list(reversed(functions))):
                start=time.perf_counter_ns()
                result=functions[key](root)
                elapsed=(time.perf_counter_ns()-start)/1e6
                assert result==expected
                if i>=0:raw[key].append(elapsed)
        print(json.dumps(dict(fixture=args.fixture,python=sys.version,filesystem_encoding=sys.getfilesystemencoding(),
            affinity=sorted(os.sched_getaffinity(0)),counters=expected['counters'],samples=101,units='ms per scan',
            raw=raw,summary={key:{f'p{int(q*100)}':sorted(values)[math.ceil(q*len(values))-1] for q in (.5,.95,.99)}
                             for key,values in raw.items()}),indent=2))


if __name__=='__main__':
    main()
