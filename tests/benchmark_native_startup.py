#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare native CLI/QML readiness in fresh, isolated offscreen processes."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

APPS = ('calculator', 'gallery', 'notes', 'files', 'processes')
METRICS = ('rootMs', 'readyMs')
FILE_COUNT = 500
PREFIX = 'MM-NATIVE-STARTUP '


def metrics_for(name):
    return METRICS + ('firstRowsMs',) if name == 'processes' else METRICS


def observe_first_rows(report, app_host, elapsed):
    # The same public rows property exists in both revisions. A preview is
    # data availability, not a rendered frame or an authorized action.
    if (report['rootMs'] is not None and report['firstRowsMs'] is None
            and not app_host.failed and app_host.rows):
        report['firstRowsMs'] = elapsed()


def worker(root, name, start):
    # Linux monotonic time is shared across processes. The parent captures
    # start immediately before spawning, including Python initialization.
    if not 0 < start <= time.monotonic_ns():
        raise ValueError('invalid parent start timestamp')
    elapsed = lambda: (time.monotonic_ns() - start) / 1e6
    sys.path.insert(0, str(root))
    from PySide6.QtCore import QTimer, qVersion
    from PySide6.QtGui import QGuiApplication
    from apps.native import host, __main__ as cli

    report = {'app': name, 'qt': qVersion(), 'python': sys.version.split()[0],
              'rootMs': None, 'readyMs': None, 'failures': []}
    if name == 'processes':
        report['firstRowsMs'] = None
    create_engine = host.create_engine
    warnings = []

    def observed_engine(app_name, app_host):
        engine, url = create_engine(app_name, app_host)

        def poll():
            if name == 'files':
                ready = (not app_host.busy and not app_host.error
                         and app_host.currentPath == str(Path.home().resolve())
                         and len(app_host.rows) == FILE_COUNT)
            elif name == 'processes':
                ready = not app_host.busy and not app_host.failed and bool(app_host.rows)
            elif name == 'notes':
                ready = (app_host.notesAvailable and app_host.draftAvailable
                         and not app_host.notesStatus)
            else:
                ready = True
            if ready:
                report['readyMs'] = elapsed()
                if name == 'processes' and report['firstRowsMs'] is None:
                    report['firstRowsMs'] = report['readyMs']
                QGuiApplication.quit()
            else:
                QTimer.singleShot(5, poll)

        def created(obj, _url):
            if obj is not None and report['rootMs'] is None:
                report['rootMs'] = elapsed()
                if name == 'processes':
                    observe_first_rows(report, app_host, elapsed)
                QTimer.singleShot(0, poll)

        def timeout():
            report['failures'].append('readiness timeout')
            QGuiApplication.quit()

        if name == 'processes':
            app_host.snapshotChanged.connect(lambda: observe_first_rows(report, app_host, elapsed))
        engine.objectCreated.connect(created)
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        QTimer.singleShot(20000, timeout)
        return engine, url

    host.create_engine = observed_engine
    try:
        code = cli.main([name])
    finally:
        host.create_engine = create_engine
    if code != 0:
        report['failures'].append('CLI exit ' + str(code))
    report['failures'].extend(warnings)
    print(PREFIX + json.dumps(report, allow_nan=False), flush=True)
    return int(bool(report['failures']) or report['readyMs'] is None)


def isolated_env(directory, name):
    # Never open or write the user's real notes, favorites, or settings.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('QT_', 'QML', 'XDG_', 'MARSHMALLOW_', 'DBUS_'))
           and k not in ('DISPLAY', 'WAYLAND_DISPLAY', 'SESSION_MANAGER')}
    for key, folder in (('HOME', 'home'), ('XDG_CONFIG_HOME', 'config'),
                        ('XDG_DATA_HOME', 'data'), ('XDG_CACHE_HOME', 'cache'),
                        ('XDG_STATE_HOME', 'state'), ('XDG_RUNTIME_DIR', 'runtime')):
        path = directory / folder
        path.mkdir(mode=0o700)
        env[key] = str(path)
    (directory / 'config/marshmallow-touch.json').write_text(json.dumps({
        'schemaVersion': 5, 'appearanceMode': 'light', 'fontChoice': 'rounded',
        'graphicsQuality': 'balanced'}), encoding='utf-8')
    if name == 'files':
        for i in range(FILE_COUNT):
            (directory / 'home' / f'file-{i:04d}.txt').touch()
    env.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
               QML_DISABLE_DISK_CACHE='1')
    return env


def valid_report(report, name):
    def positive(value):
        try:
            return type(value) in (float, int) and math.isfinite(value) and value > 0
        except OverflowError:
            return False
    if (not isinstance(report, dict)
            or set(report) != {'app', 'qt', 'python', 'failures', *metrics_for(name)}
            or report.get('app') != name
            or report.get('failures') != []
            or not all(isinstance(report.get(key), str) and report[key] for key in ('qt', 'python'))
            or not all(positive(report.get(key)) for key in metrics_for(name))
            or report['readyMs'] < report['rootMs']
            or (name == 'processes' and not report['rootMs'] <= report['firstRowsMs'] <= report['readyMs'])):
        raise ValueError('invalid or incomplete native report: ' + name)
    return report


def launch(root, name):
    with tempfile.TemporaryDirectory(prefix='mm-native-bench-') as directory:
        env = isolated_env(Path(directory), name)
        command = [sys.executable, '-I', '-B', str(Path(__file__).resolve()),
                   '--worker', str(root), name]
        command.append(str(time.monotonic_ns()))
        result = subprocess.run(command, cwd=root, env=env, text=True,
                                capture_output=True, timeout=60)
    lines = [line[len(PREFIX):] for line in result.stdout.splitlines() if line.startswith(PREFIX)]
    if result.returncode or len(lines) != 1:
        raise ValueError('native launch failed: ' + name + ': ' + (result.stdout + result.stderr)[-2000:])
    return valid_report(json.loads(lines[0]), name)


def revision(root):
    if not (root / 'apps/native/__main__.py').is_file():
        raise ValueError('missing native app: ' + str(root))
    sha = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    if subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain', '--untracked-files=no'],
                               text=True).strip():
        raise ValueError('tracked checkout changes: ' + str(root))
    return sha


def compare(reports, names, runs):
    metrics, runtimes = {}, set()
    for name in names:
        for side in ('baseline', 'candidate'):
            samples = reports[side][name]
            if len(samples) != runs:
                raise ValueError('missing samples: ' + side + '/' + name)
            for row in samples:
                valid_report(row, name)
                runtimes.add((row['qt'], row['python']))
        for key in metrics_for(name):
            summary = {}
            for side in ('baseline', 'candidate'):
                values = [row[key] for row in reports[side][name]]
                ordered = sorted(values)
                summary[side] = {'samples': values,
                                 'p50': ordered[math.ceil(len(values) * .5) - 1],
                                 'p95': ordered[math.ceil(len(values) * .95) - 1]}
            for percentile in ('p50', 'p95'):
                ratio = summary['baseline'][percentile] / summary['candidate'][percentile]
                if not math.isfinite(ratio) or ratio <= 0:
                    raise ValueError('invalid speedup')
                summary[percentile + 'Speedup'] = ratio
            metrics[name + '.' + key] = summary
    if len(runtimes) != 1:
        raise ValueError('different Python/Qt runtime versions')
    return metrics


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--apps', nargs='+', choices=APPS, default=list(APPS))
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--target-speedup', type=float,
                        help='require speedup at both percentiles of every selected endpoint')
    args = parser.parse_args(argv)
    if not 2 <= args.runs <= 20 or len(set(args.apps)) != len(args.apps):
        parser.error('runs 2–20; apps must be distinct')
    if args.target_speedup is not None and (not math.isfinite(args.target_speedup) or args.target_speedup < 1):
        parser.error('target speedup must be finite and at least 1')
    roots = {key: getattr(args, key).resolve() for key in ('baseline', 'candidate')}
    reports = {key: {name: [] for name in args.apps} for key in roots}
    result = {'complete': False, 'runs': args.runs, 'reports': reports,
              'profile': 'offscreen-software-fresh-profile-v2', 'fileCount': FILE_COUNT}
    try:
        result['revisions'] = {key: revision(root) for key, root in roots.items()}
        if len(set(result['revisions'].values())) != 2:
            raise ValueError('select different revisions')
        for i in range(args.runs):
            order = ('baseline', 'candidate') if i % 2 == 0 else ('candidate', 'baseline')
            for name in args.apps:
                for key in order:
                    print(f'{i + 1}/{args.runs}: {name} {key}', file=sys.stderr, flush=True)
                    reports[key][name].append(launch(roots[key], name))
        if any(revision(root) != result['revisions'][key] for key, root in roots.items()):
            raise ValueError('checkout changed during measurement')
        result['metrics'] = compare(reports, args.apps, args.runs)
        if args.target_speedup is not None:
            failed = [dict(metric=key, percentile=p, speedup=value[p + 'Speedup'])
                      for key, value in result['metrics'].items() for p in ('p50', 'p95')
                      if value[p + 'Speedup'] < args.target_speedup]
            result['goal'] = {'targetSpeedup': args.target_speedup, 'met': not failed, 'failed': failed}
        result['complete'] = True
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        result['error'] = str(exc)
    print('MM-NATIVE-COMPARISON ' + json.dumps(result, allow_nan=False))
    if not result['complete']:
        return 1
    return 2 if args.target_speedup is not None and not result['goal']['met'] else 0


if __name__ == '__main__':
    if len(sys.argv) == 5 and sys.argv[1] == '--worker' and sys.argv[3] in APPS:
        sys.exit(worker(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])))
    sys.exit(main())
