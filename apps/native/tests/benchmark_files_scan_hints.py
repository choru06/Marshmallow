"""Paired file scan classification benchmark; no storage or Qt I/O."""
import stat
import statistics
import time
from apps.native import files, files_preview, files_open, files_compat


def baseline(path, mode):
    preview = files_preview.preview_kind(path) if stat.S_ISREG(mode) else ''
    return preview, files_open.open_candidate(path, mode), files_compat.compat_candidate(path, mode)


def main():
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


if __name__ == '__main__':
    main()
