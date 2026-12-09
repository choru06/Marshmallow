"""Paired file scan classification benchmark; no storage or Qt I/O."""
import argparse
import gc
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import statistics
import time
from apps.native import files, files_preview, files_open, files_compat


def baseline(path, mode):
    preview = files_preview.preview_kind(path) if stat.S_ISREG(mode) else ''
    return preview, files_open.open_candidate(path, mode), files_compat.compat_candidate(path, mode)


def classification():
    for scenario in ('assets', 'mixed'):
        names = ['scene%d'%i + (['.blend','.png','.exr','.fbx','.obj','.glb'][i%6]
                 if scenario=='assets' else ['.txt','.exe','.py','.BLEND','.unknown','','.hidden','.png'][i%8])
                 for i in range(5000)]
        rows = [('/tmp/project/long-folder/'+name,
                 stat.S_IFREG|(0o700 if i%31==0 else 0o600) if i%23 else stat.S_IFDIR|0o700)
                for i,name in enumerate(names)]
        funcs = [baseline, files._scan_hints]
        expected = [funcs[0](*row) for row in rows]
        samples = [[], []]
        for i in range(61):
            for j in (i%2, 1-i%2):
                start = time.perf_counter_ns()
                result = [funcs[j](*row) for row in rows]
                elapsed = (time.perf_counter_ns()-start)/1e6
                if result != expected:
                    raise RuntimeError('changed classification')
                if i:
                    samples[j].append(elapsed)
        print(scenario, [(statistics.median(s), sorted(s)[56]) for s in samples])


def filesystem(baseline_path):
    spec = importlib.util.spec_from_file_location('apps.native.scan_baseline', baseline_path)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    for scenario in ('assets', 'mixed', 'deep', 'unsafe'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            if scenario == 'deep':
                for i in range(9):
                    root = root / ('한글-Project-asset-'*8 + str(i))
                    root.mkdir()
            elif scenario == 'unsafe':
                root = root / 'unsafe\u202e'
                root.mkdir()
            directory = str(root)
            for i in range(5000):
                p = root / ('scene%d'%i + (['.blend','.png','.exr','.fbx','.obj','.glb'][i%6]
                     if scenario=='assets' else ['.txt','.exe','.py','.BLEND','.unknown','','.hidden','.png'][i%8]))
                if i%23==0:
                    p.mkdir()
                elif i%97==0:
                    p.symlink_to('/nonexistent')
                elif i%113==0:
                    os.mkfifo(p)
                else:
                    p.touch()
                    p.chmod(0o700 if i%31==0 else 0o600)
            expected = old.scan_directory(directory)
            if len(expected['rows']) != 5000:
                raise RuntimeError('unexpected row count')
            samples = [[], []]
            modules = [old, files]
            for i in range(104):
                for j in (i%2, 1-i%2):
                    gc.collect()
                    start = time.perf_counter_ns()
                    result = modules[j].scan_directory(directory)
                    elapsed = (time.perf_counter_ns()-start)/1e6
                    if result != expected:
                        raise RuntimeError('changed entire snapshot')
                    del result
                    if i >= 3:
                        samples[j].append(elapsed)
            print(scenario, [(statistics.median(s), sorted(s)[95], sorted(s)[99]) for s in samples])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, help='optional old files.py for real directory scan comparison')
    args = parser.parse_args()
    classification()
    if args.baseline:
        filesystem(args.baseline)


if __name__ == '__main__':
    main()
