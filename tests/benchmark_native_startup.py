#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Revision-matched offscreen Qt startup, data readiness and real input.

The same harness runs both unmodified application entrypoints. Fresh process
and isolated profile per sample (optionally primed); filesystem caches are NOT dropped. A Qt
frameSwapped signal is not Wayland presentation or physical display latency.
"""
import argparse
from contextlib import contextmanager
import platform
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
APPS = ('calculator', 'files')
MARKER = 'MM-NATIVE-STARTUP '
PHASES = ('root', 'first_frame', 'data_ready', 'ready_frame',
          'input_start', 'input_confirmed', 'input_frame')
FILES_COUNT = 100
SETTINGS_FIXTURES = ('absent', 'custom-theme')
CUSTOM_SHELL_SETTINGS = {
    'schemaVersion': 5, 'flavour': 'Mint', 'appearanceMode': 'dark',
    'surfaceRoundness': 24, 'fontChoice': 'rounded',
    'colorMode': 'custom', 'customAccent': '#A279BF', 'customTint': '#DBB0C0',
    'highContrast': True, 'material': 'glass', 'graphicsQuality': 'balanced',
    'animationsEnabled': True, 'reducedMotion': False,
    'motionOverrides': {'curve': 'timeline', 'timelineCount': 5},
}


def verify_theme_fixture(theme):
    expected = {'flavour': 'Mint', 'dark': True, 'radius': 24,
                'fontChoice': 'rounded', 'highContrast': True,
                'paletteSource': 'shared', 'motionAvailable': True, 'reducedMotion': False}
    if any(theme.get(key) != value for key, value in expected.items()):
        raise ValueError('configured theme did not resolve')
    if (not theme.get('fontFamily') or theme.get('pageMotionSettings', {}).get('reducedMotion') is not False
            or theme.get('pageMotionSettings', {}).get('motionOverrides') != CUSTOM_SHELL_SETTINGS['motionOverrides']):
        raise ValueError('configured font or motion settings missing')


def validate_sample(record, start):
    if type(start) is not int or start <= 0 or type(record) is not dict:
        raise ValueError('invalid sample origin')
    if record.get('app') not in APPS or record.get('mode') != 'offscreen-software':
        raise ValueError('invalid measurement contract')
    if not isinstance(record.get('qt'), str) or not record['qt']:
        raise ValueError('missing Qt runtime')
    stamps = record.get('timestamps_ns')
    if (type(stamps) is not dict or set(stamps) != set(PHASES)
            or any(type(value) is not int or value < start for value in stamps.values())):
        raise ValueError('invalid or missing timestamps')
    root, frame, data, ready, begin, confirmed, painted = (stamps[key] for key in PHASES)
    if not (root <= frame <= ready and root <= data <= ready
            and ready <= begin <= confirmed <= painted):
        raise ValueError('out-of-order startup observations')
    if record.get('verified') is not True:
        raise ValueError('input result not verified')
    fixture = record.get('settings_fixture')
    if fixture not in SETTINGS_FIXTURES or record.get('settings_verified') is not (fixture == 'custom-theme'):
        raise ValueError('invalid settings fixture verification')
    return {**record, 'elapsed_ms': {
        **{key: (stamp - start) / 1e6 for key, stamp in stamps.items()},
        'input_to_confirmation': (confirmed - begin) / 1e6,
        'input_to_frame': (painted - begin) / 1e6,
    }}


def percentiles(samples):
    if not samples or any(type(x) not in (float, int) or not math.isfinite(x) or x < 0 for x in samples):
        raise ValueError('invalid samples')
    values = sorted(samples)
    return {'count': len(values), 'p50': values[math.ceil(len(values)*.5)-1],
            'p95': values[math.ceil(len(values)*.95)-1],
            'p99': values[math.ceil(len(values)*.99)-1] if len(values) >= 100 else None}


def summarize(samples):
    if not samples:
        raise ValueError('missing samples')
    keys = set(samples[0]['elapsed_ms'])
    if any(set(row['elapsed_ms']) != keys for row in samples):
        raise ValueError('inconsistent measurement')
    if len({(row['app'], row['mode'], row['qt'], row['settings_fixture']) for row in samples}) != 1:
        raise ValueError('mixed app or runtime')
    return {key: percentiles([row['elapsed_ms'][key] for row in samples]) for key in sorted(keys)}


def child(app_id):
    # This script is shared between revisions. Resolve imports from the
    # measured checkout, not from the harness checkout.
    sys.path.insert(0, str(Path.cwd()))
    from PySide6.QtCore import QObject, Signal, Slot, Qt, QPoint, QTimer, qVersion
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickWindow, QQuickItem
    from PySide6.QtTest import QTest
    from apps.native import host as native_host
    from apps.native.__main__ import main as native_main

    if os.environ.get('QT_QPA_PLATFORM') != 'offscreen' or os.environ.get('QT_QUICK_BACKEND') != 'software':
        raise ValueError('benchmark requires its isolated software backend')

    fixture = os.environ.get('MM_STARTUP_SETTINGS_FIXTURE', 'absent')
    if fixture not in SETTINGS_FIXTURES:
        raise ValueError('unknown settings fixture')

    class Observer(QObject):
        frame = Signal(object)

        def __init__(self, engine, host):
            super().__init__()
            self.host = host
            self.window = None
            self.field = None
            self.output = None
            self.stamps = {}
            self.error = ''
            self.warnings = []
            self.done = False
            self.settings_verified = False
            self.frame.connect(self.on_frame, Qt.ConnectionType.QueuedConnection)
            engine.objectCreated.connect(self.on_root)
            engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
            QTimer.singleShot(15_000, lambda: self.fail('startup observation deadline') if not self.done else None)

        def fail(self, message):
            if not self.error:
                self.error = str(message)
            self.done = True
            # exit() before the event loop starts has no effect.
            QTimer.singleShot(0, lambda: QGuiApplication.instance().exit(2))

        def on_root(self, obj, _url):
            try:
                if self.window is not None or not isinstance(obj, QQuickWindow):
                    raise ValueError('expected one QQuickWindow')
                self.window = obj
                self.stamps['root'] = time.monotonic_ns()
                if fixture == 'custom-theme':
                    verify_theme_fixture(self.host.theme)
                    self.settings_verified = True
                obj.frameSwapped.connect(self.capture_frame, Qt.ConnectionType.DirectConnection)
                if app_id == 'calculator':
                    self.field = obj.findChild(QQuickItem, 'expression')
                    self.output = obj.findChild(QQuickItem, 'result')
                    self.host.calculatorChanged.connect(self.on_state)
                else:
                    self.field = obj.findChild(QQuickItem, 'filesSearch')
                    self.output = obj.findChild(QQuickItem, 'filesListing')
                    self.host.snapshotChanged.connect(self.on_state)
                    self.host.busyChanged.connect(self.on_state)
                if self.field is None or self.output is None:
                    raise ValueError('required production QML item missing')
                QTimer.singleShot(0, self.on_state)
            except (TypeError, ValueError, RuntimeError, AttributeError) as error:
                self.fail(error)

        @Slot()
        def capture_frame(self):
            # The render thread may emit this signal. Only record time and
            # queue to the GUI owner; never inspect items from this thread.
            self.frame.emit(time.monotonic_ns())

        def ready(self):
            if app_id == 'calculator':
                return self.field.isEnabled() and self.field.isVisible()
            return (not self.host.busy and self.host.currentPath == os.environ['HOME']
                    and self.host.scannedCount == FILES_COUNT and len(self.host.rows) == FILES_COUNT
                    and self.output.property('count') == FILES_COUNT
                    and self.field.isEnabled() and self.field.isVisible())

        def confirmed(self):
            if app_id == 'calculator':
                return (self.host.calculator.get('answer') == '7'
                        and self.output.property('text') == '7')
            rows = self.host.rows
            return (self.host.searchQuery.casefold() == 'z' and len(rows) == 1
                    and Path(rows[0]['path']).name == 'z-target.dat'
                    and self.output.property('count') == 1)

        @Slot()
        def on_state(self):
            if self.done or self.window is None or self.field is None:
                return
            try:
                if 'data_ready' not in self.stamps and self.ready():
                    self.stamps['data_ready'] = time.monotonic_ns()
                    # Request one post-readiness frame so the endpoint is
                    # observable even if a prior frame consumed the damage.
                    self.window.update()
                if ('input_start' in self.stamps and 'input_confirmed' not in self.stamps
                        and self.confirmed()):
                    self.stamps['input_confirmed'] = time.monotonic_ns()
                    self.window.update()
            except (TypeError, ValueError, RuntimeError, AttributeError, KeyError) as error:
                self.fail(error)

        def input(self):
            self.stamps['input_start'] = time.monotonic_ns()
            # Click and type through the real visible Qt Quick field. Do
            # not set text, call host mutation methods or force keyboard focus.
            point = self.field.mapToScene(self.field.boundingRect().center())
            if not (0 <= point.x() < self.window.width() and 0 <= point.y() < self.window.height()):
                raise ValueError('input field outside window')
            QTest.mouseClick(self.window, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, QPoint(round(point.x()), round(point.y())), 0)
            if not self.field.hasActiveFocus():
                raise ValueError('input field did not receive focus')
            key = Qt.Key.Key_7 if app_id == 'calculator' else Qt.Key.Key_Z
            QTest.keyClick(self.window, key, Qt.KeyboardModifier.NoModifier, 0)
            if app_id == 'calculator':
                QTest.keyClick(self.window, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, 0)
            self.on_state()
            QTimer.singleShot(0, self.on_state)

        @Slot(object)
        def on_frame(self, stamp):
            if self.done or self.window is None:
                return
            try:
                self.stamps.setdefault('first_frame', stamp)
                self.on_state()
                if self.done:
                    return
                if ('data_ready' in self.stamps and 'ready_frame' not in self.stamps
                        and stamp >= self.stamps['data_ready']):
                    self.stamps['ready_frame'] = stamp
                    self.input()
                elif ('input_confirmed' in self.stamps and stamp >= self.stamps['input_confirmed']):
                    self.stamps['input_frame'] = stamp
                    self.done = True
                    QGuiApplication.instance().quit()
            except (TypeError, ValueError, RuntimeError, AttributeError, KeyError) as error:
                self.fail(error)

    original = native_host.create_engine
    observer = None

    def instrumented(app_name, host):
        nonlocal observer
        engine, url = original(app_name, host)
        observer = Observer(engine, host)
        return engine, url

    native_host.create_engine = instrumented
    try:
        result = native_main([app_id])
    finally:
        native_host.create_engine = original
    if (result or observer is None or observer.error or observer.warnings
            or set(observer.stamps) != set(PHASES)):
        print('startup observation failed: ' + str({
            'exit': result, 'error': observer.error if observer else 'engine missing',
            'warnings': observer.warnings if observer else [],
            'observed': list(observer.stamps) if observer else []}), file=sys.stderr)
        return 1
    print(MARKER + json.dumps({'app': app_id, 'mode': 'offscreen-software', 'qt': qVersion(),
                              'timestamps_ns': observer.stamps, 'verified': True,
                              'settings_fixture': fixture, 'settings_verified': observer.settings_verified}), flush=True)
    return 0


def revision(root):
    sha = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    if subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain',
                                '--untracked-files=no'], text=True).strip():
        raise ValueError('tracked checkout changed: ' + str(root))
    return sha


@contextmanager
def profile_environment(app, settings_fixture='absent'):
    # Keep each sample private; a primed sample reuses only its own profile.
    sys.path.insert(0, str(ROOT))
    from apps.native.diagnostic import isolated_environment
    if settings_fixture not in SETTINGS_FIXTURES:
        raise ValueError('unknown settings fixture')
    with tempfile.TemporaryDirectory(prefix='mallow-startup-bench-') as tmp:
        env = isolated_environment(tmp)
        env['MM_STARTUP_SETTINGS_FIXTURE'] = settings_fixture
        if settings_fixture == 'custom-theme':
            settings = Path(env['XDG_CONFIG_HOME']) / 'marshmallow-touch.json'
            settings.write_text(json.dumps(CUSTOM_SHELL_SETTINGS, sort_keys=True), encoding='utf-8')
        if app == 'files':
            home = Path(env['HOME'])
            for i in range(FILES_COUNT - 1):
                (home / f'item-{i:03d}.dat').touch()
            (home / 'z-target.dat').touch()
        yield env


def launch(root, app, env=None):
    if env is None:
        with profile_environment(app) as fresh:
            return launch(root, app, fresh)
    # Reuse the bounded process-group cleanup contract.
    from apps.native.diagnostic import run_command
    argv = [sys.executable, '-E', '-s', '-B', str(Path(__file__).resolve()), '--child', app]
    start = time.monotonic_ns()
    result = run_command(argv, cwd=root, env=env, timeout=30)
    reports = [line[len(MARKER):] for line in result['output'].splitlines() if line.startswith(MARKER)]
    if result['status'] != 'ok' or len(reports) != 1:
        raise ValueError(f'{app}: {result["status"]}: {result["output"][-2000:]}')
    record = json.loads(reports[0])
    if record.get('app') != app:
        raise ValueError('unexpected app identity')
    if record.get('settings_fixture') != env.get('MM_STARTUP_SETTINGS_FIXTURE', 'absent'):
        raise ValueError('unexpected settings fixture')
    return validate_sample(record, start)


def sample_launch(root, app, profile_mode, priming_samples, settings_fixture='absent'):
    if profile_mode not in ('fresh', 'primed') or settings_fixture not in SETTINGS_FIXTURES:
        raise ValueError('invalid profile mode or settings fixture')
    if profile_mode == 'fresh' and settings_fixture == 'absent':
        return launch(root, app)
    with profile_environment(app, settings_fixture) as env:
        if profile_mode == 'primed':
            # The prime must pass the same readiness and real-input validation.
            # Keep its evidence, but never mix it with the measured cohort.
            priming_samples.append(launch(root, app, env))
        return launch(root, app, env)


def compare_metrics(baseline, candidate):
    if set(baseline) != set(candidate):
        raise ValueError('inconsistent comparison metrics')
    comparison = {}
    for app, phases in baseline.items():
        if set(phases) != set(candidate[app]):
            raise ValueError('inconsistent comparison phases')
        comparison[app] = {}
        for phase, before in phases.items():
            after = candidate[app][phase]
            if before['count'] != after['count']:
                raise ValueError('inconsistent comparison sample counts')
            comparison[app][phase] = {
                key + '_speedup': before[key] / after[key]
                if before[key] is not None and after[key] is not None and after[key] > 0 else None
                for key in ('p50', 'p95', 'p99')
            }
    return comparison


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--app', choices=(*APPS, 'all'), default='all')
    parser.add_argument('--profile-mode', choices=('fresh', 'primed'), default='fresh',
                        help='fresh profile or fresh process after one verified launch in the same private profile')
    parser.add_argument('--settings-fixture', choices=SETTINGS_FIXTURES, default='absent',
                        help='private synthetic saved settings (custom-theme) or no settings file')
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--child', choices=APPS, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        return child(args.child)
    if args.smoke:
        if args.baseline or args.candidate:
            parser.error('--smoke uses the harness checkout only')
        roots, runs = {'candidate': ROOT}, 1
    else:
        if not args.baseline or not args.candidate or not 2 <= args.runs <= 100:
            parser.error('provide two checkouts and runs in 2..100')
        roots, runs = {'baseline': args.baseline.resolve(), 'candidate': args.candidate.resolve()}, args.runs
    apps = APPS if args.app == 'all' else (args.app,)
    report = {'complete': False, 'scope': 'fresh process, offscreen software Qt, no OS cache drop',
              'profile_mode': args.profile_mode, 'settings_fixture': args.settings_fixture,
              'runs': runs, 'revisions': {},
              'environment': {'python': sys.version, 'machine': platform.machine(),
                              'kernel': platform.release(), 'cpu_count': os.cpu_count()},
              'samples': {key: {app: [] for app in apps} for key in roots},
              'priming_samples': {key: {app: [] for app in apps} for key in roots}}
    try:
        report['revisions'] = {key: revision(root) for key, root in roots.items()}
        if len(set(report['revisions'].values())) != len(roots):
            raise ValueError('choose different revisions')
        for i in range(runs):
            order = list(roots) if i % 2 == 0 else list(reversed(roots))
            for app in apps:
                for key in order:
                    print(f'{app}: {key} {i+1}/{runs}', file=sys.stderr, flush=True)
                    report['samples'][key][app].append(sample_launch(
                        roots[key], app, args.profile_mode, report['priming_samples'][key][app], args.settings_fixture))
        if any(revision(root) != report['revisions'][key] for key, root in roots.items()):
            raise ValueError('checkout changed during measurement')
        for app in apps:
            if len({row['qt'] for key in roots for field in ('samples', 'priming_samples')
                    for row in report[field][key][app]}) != 1:
                raise ValueError('Qt versions differ')
        report['metrics'] = {key: {app: summarize(rows) for app, rows in apps_data.items()}
                             for key, apps_data in report['samples'].items()}
        if len(roots) == 2:
            report['comparison'] = compare_metrics(report['metrics']['baseline'], report['metrics']['candidate'])
        report['complete'] = True
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        report['error'] = str(error)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    return 0 if report['complete'] else 1


if __name__ == '__main__':
    sys.exit(main())
