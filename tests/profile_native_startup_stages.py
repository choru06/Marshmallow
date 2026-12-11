#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Diagnostic pre-root phase timings with paired uninstrumented controls.

This is not a speedup benchmark: Python profiling perturbs the instrumented
run. Use benchmark_native_startup.py for uninstrumented A/B readiness evidence.
"""
import argparse
import json
from pathlib import Path
import sys
import time

MARKER = 'MM-NATIVE-STAGES '
POINTS = {
    ('benchmark_native_startup', 'child'): 'child_start',
    ('apps.native.__main__', 'main'): 'native_main',
    ('benchmark_native_startup', 'child.<locals>.Observer.on_root'): 'root_hook',
}
SPANS = {
    ('apps.native.host', 'make_host'): 'make_host',
    ('apps.native.host', 'AppHost.__init__'): 'app_host_init',
    ('apps.native.host', 'CalculatorHost.__init__'): 'calculator_host_init',
    ('apps.native.files_host', 'FilesHost.__init__'): 'files_host_init',
    ('apps.native.host', 'AppHost.follow_shell'): 'follow_shell',
    ('apps.native.host', 'create_engine'): 'create_engine',
    ('apps.native.shared_js', 'module_source'): 'shared_module_source',
    ('apps.native.host', 'AppHost._snapshot'): 'theme_snapshot',
    ('apps.native.host', 'AppHost._apply_palette'): 'apply_palette',
    ('apps.native.host', 'AppHost._apply_material_policy'): 'material_policy',
}
OUTER = ('make_host', 'follow_shell', 'create_engine')
NESTED = tuple(name for name in SPANS.values() if name not in OUTER)


class StageCollector:
    def __init__(self, clock=time.monotonic_ns):
        self.clock = clock
        self.points = {}
        self.spans = {}
        self.pending = {}
        self.error = None

    def event(self, frame, event, _arg):
        # Do not count events outside these exact shipped functions, retain
        # frames, arguments, settings, source lines or any user content.
        if event not in ('call', 'return'):
            return
        key = (frame.f_globals.get('__name__'), frame.f_code.co_qualname)
        point = POINTS.get(key)
        if point and event == 'call':
            if point in self.points:
                self.error = 'duplicate stage point: ' + point
            self.points[point] = self.clock()
            if point == 'root_hook':
                # Stop before the existing observer, real input and render.
                sys.setprofile(None)
            return
        span = SPANS.get(key)
        if span is None:
            return
        token = id(frame)
        if event == 'call':
            if token in self.pending:
                self.error = 'duplicate stage span: ' + span
            self.pending[token] = (span, self.clock())
        else:
            previous = self.pending.pop(token, None)
            if previous is None or previous[0] != span:
                self.error = 'unmatched stage span: ' + span
                return
            self.spans.setdefault(span, []).append([previous[1], self.clock()])

    def report(self):
        if self.error or self.pending or set(self.points) != set(POINTS.values()):
            raise ValueError(self.error or 'incomplete stage trace')
        return {'points': self.points, 'spans': self.spans}


def stage_metrics(trace, launch_ns, root_ns):
    """Validate a complete nonoverlapping outer partition and nested spans."""
    points, spans = trace['points'], trace['spans']
    if set(points) != set(POINTS.values()) or set(spans) - set(SPANS.values()):
        raise ValueError('unknown or missing stage names')
    for name in OUTER:
        if len(spans.get(name, ())) != 1:
            raise ValueError('missing or repeated outer stage: ' + name)
    child, main, root = (points[name] for name in ('child_start', 'native_main', 'root_hook'))
    host_begin, host_end = spans['make_host'][0]
    follow_begin, follow_end = spans['follow_shell'][0]
    engine_begin, engine_end = spans['create_engine'][0]
    boundaries = [launch_ns, child, main, host_begin, host_end, follow_begin,
                  follow_end, engine_begin, engine_end, root, root_ns]
    if any(type(n) is not int or n <= 0 for n in boundaries) or boundaries != sorted(boundaries):
        raise ValueError('out-of-order outer stage timestamps')
    labels = ('launch_to_child', 'child_setup_imports', 'native_setup', 'host_factory',
              'after_host', 'follow_shell', 'before_engine', 'engine_factory',
              'engine_return_to_root_hook', 'root_hook_to_observed_root')
    outer = {key: (end - begin) / 1e6 for key, begin, end in zip(labels, boundaries, boundaries[1:])}
    nested = {}
    for name in NESTED:
        total = 0
        intervals = spans.get(name, ())
        previous_end = host_begin
        for begin, end in intervals:
            if (type(begin) is not int or type(end) is not int or begin < previous_end
                    or end < begin or not any(a <= begin <= end <= b for a, b in
                                              ((host_begin, host_end), (follow_begin, follow_end)))):
                raise ValueError('invalid nested stage: ' + name)
            total += end - begin
            previous_end = end
        nested[name] = {'count': len(intervals), 'ms': total / 1e6}
    return {'outer_ms': outer, 'nested_inclusive': nested}


def child(app, profiled):
    import benchmark_native_startup as harness
    if not profiled:
        return harness.child(app)
    collector = StageCollector()
    sys.setprofile(collector.event)
    try:
        code = harness.child(app)
    finally:
        sys.setprofile(None)
    if code:
        return code
    print(MARKER + json.dumps(collector.report()), flush=True)
    return 0


def launch(root, app, env, profiled):
    import benchmark_native_startup as harness
    from apps.native.diagnostic import run_command
    argv = [sys.executable, '-E', '-s', '-B', str(Path(__file__).resolve()), '--child', app]
    if profiled:
        argv.append('--profiled')
    start = time.monotonic_ns()
    result = run_command(argv, cwd=root, env=env, timeout=30)
    lines = result['output'].splitlines()
    ready = [line[len(harness.MARKER):] for line in lines if line.startswith(harness.MARKER)]
    traces = [line[len(MARKER):] for line in lines if line.startswith(MARKER)]
    if result['status'] != 'ok' or len(ready) != 1 or len(traces) != int(profiled):
        raise ValueError(f'{app}: {result["status"]}: {result["output"][-2000:]}')
    record = harness.validate_sample(json.loads(ready[0]), start)
    if record['app'] != app:
        raise ValueError('unexpected app')
    if profiled:
        trace = json.loads(traces[0])
        record['stages'] = stage_metrics(trace, start, record['timestamps_ns']['root'])
        record['raw_stages'] = trace
    return record


def main(argv=None):
    import benchmark_native_startup as harness
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--child', choices=harness.APPS, help=argparse.SUPPRESS)
    parser.add_argument('--profiled', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--app', choices=harness.APPS, default='calculator')
    parser.add_argument('--profile-mode', choices=('fresh', 'primed'), default='fresh')
    parser.add_argument('--runs', type=int, default=20)
    args = parser.parse_args(argv)
    if args.child:
        return child(args.child, args.profiled)
    if args.profiled or not 2 <= args.runs <= 100:
        parser.error('runs must be in 2..100')
    root = harness.ROOT
    report = {'complete': False, 'scope': 'diagnostic, profiled pre-root intervals; no OS cache drop',
              'app': args.app, 'profile_mode': args.profile_mode, 'revision': harness.revision(root),
              'samples': {'control': [], 'profiled': []}, 'primes': []}
    try:
        for i in range(args.runs):
            for key in (('control', 'profiled') if i % 2 == 0 else ('profiled', 'control')):
                with harness.profile_environment(args.app) as env:
                    if args.profile_mode == 'primed':
                        report['primes'].append(harness.launch(root, args.app, env))
                    report['samples'][key].append(launch(root, args.app, env, key == 'profiled'))
        control, profiled = (report['samples'][key] for key in ('control', 'profiled'))
        if len({row['qt'] for row in control + profiled + report['primes']}) != 1:
            raise ValueError('mixed Qt runtime')
        if harness.revision(root) != report['revision']:
            raise ValueError('checkout changed')
        report['readiness'] = {key: harness.summarize(rows) for key, rows in report['samples'].items()}
        report['outer_ms'] = {name: harness.percentiles([row['stages']['outer_ms'][name] for row in profiled])
                              for name in profiled[0]['stages']['outer_ms']}
        report['nested_inclusive_ms'] = {name: harness.percentiles([
            row['stages']['nested_inclusive'][name]['ms'] for row in profiled]) for name in NESTED}
        report['complete'] = True
    except (OSError, ValueError, RuntimeError) as error:
        report['error'] = str(error)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    return 0 if report['complete'] else 1


if __name__ == '__main__':
    sys.exit(main())
