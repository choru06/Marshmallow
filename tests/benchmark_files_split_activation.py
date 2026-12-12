#!/usr/bin/env python3
"""Actual split click to data/visible frame, including same-object reopen."""
import json
import math
import os
from pathlib import Path
import sys
import time
from benchmark_native_startup import profile_environment, revision

MARKER = 'MM-FILES-SPLIT '


def child():
    sys.path.insert(0, str(Path.cwd()))
    from PySide6.QtCore import QObject, Signal, Slot, Qt, QPoint, QTimer, qVersion
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest
    from apps.native import host as native_host
    from apps.native.__main__ import main as native_main

    class Observer(QObject):
        frame = Signal(object)

        def __init__(self, engine, host):
            super().__init__()
            self.host, self.window = host, None
            self.stage = 'initial'
            self.stamps = {}
            self.warnings, self.error = [], ''
            self.pane = None
            self.frame.connect(self.on_frame, Qt.ConnectionType.QueuedConnection)
            engine.objectCreated.connect(self.root)
            engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
            QTimer.singleShot(15000, lambda: self.fail('split observation deadline') if self.stage != 'done' else None)

        def fail(self, error):
            self.error = str(error)
            self.stage = 'done'
            QTimer.singleShot(0, lambda: QGuiApplication.instance().exit(2))

        def root(self, obj, _url):
            try:
                if self.window is not None or not isinstance(obj, QQuickWindow):
                    raise ValueError('expected one QQuickWindow')
                self.window = obj
                obj.resize(1060, 760)
                obj.frameSwapped.connect(self.capture, Qt.ConnectionType.DirectConnection)
                for signal in (self.host.busyChanged, self.host.snapshotChanged,
                               self.host.splitChanged, self.host.splitPathChanged):
                    signal.connect(self.observe)
                QTimer.singleShot(0, self.observe)
            except (ValueError, RuntimeError, AttributeError, TypeError) as error:
                self.fail(error)

        def item(self, name):
            pending = [self.window.contentItem()]
            while pending:
                obj = pending.pop()
                if obj.objectName() == name:
                    return obj
                pending.extend(obj.childItems())
            return None

        def click_split(self):
            button = self.item('filesSplit')
            if button is None or not button.isVisible() or not button.isEnabled():
                raise ValueError('split control unavailable')
            point = button.mapToScene(button.boundingRect().center())
            QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(round(point.x()), round(point.y())), 0)

        def observe(self):
            if self.window is None or self.stage == 'done':
                return
            try:
                if self.stage == 'initial':
                    listing = self.item('filesListing')
                    ready = (not self.host.busy and self.host.currentPath == os.environ['HOME']
                             and len(self.host.rows) == 100 and listing is not None
                             and listing.property('count') == 100)
                elif self.stage in ('open', 'reopen'):
                    listing = self.item('filesSplitListing')
                    ready = (not self.host.busy and self.host.splitPath == os.environ['HOME']
                             and len(self.host.splitRows) == 100 and listing is not None
                             and listing.isVisible() and listing.property('count') == 100)
                    if ready:
                        if self.stage == 'open':
                            self.pane = listing
                        elif listing is not self.pane:
                            raise ValueError('split list replaced')
                else:
                    ready = self.pane is not None and not self.pane.isVisible() and not self.host.busy
                key = self.stage + '_ready'
                if ready and key not in self.stamps:
                    self.stamps[key] = time.monotonic_ns()
                    self.window.update()
            except (ValueError, RuntimeError, AttributeError, TypeError) as error:
                self.fail(error)

        @Slot()
        def capture(self):
            self.frame.emit(time.monotonic_ns())

        @Slot(object)
        def on_frame(self, stamp):
            if self.stage == 'done':
                return
            try:
                self.observe()
                if self.stage == 'done':
                    return
                key = self.stage + '_ready'
                if key not in self.stamps or stamp < self.stamps[key]:
                    return
                self.stamps[self.stage + '_frame'] = stamp
                if self.stage == 'reopen':
                    self.stage = 'done'
                    QGuiApplication.instance().quit()
                    return
                self.stage = {'initial':'open','open':'close','close':'reopen'}[self.stage]
                self.stamps[self.stage + '_start'] = time.monotonic_ns()
                self.click_split()
                self.observe()
                QTimer.singleShot(0, self.observe)
            except (ValueError, RuntimeError, AttributeError, TypeError) as error:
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
        result = native_main(['files'])
    finally:
        native_host.create_engine = original
    if result or observer is None or observer.error or observer.warnings or observer.stage != 'done':
        raise ValueError(str((result, observer.error if observer else None, observer.warnings if observer else None)))
    stamps = observer.stamps
    phases = ('initial_ready','initial_frame','open_start','open_ready','open_frame',
              'close_start','close_ready','close_frame','reopen_start','reopen_ready','reopen_frame')
    if set(stamps) != set(phases) or any(stamps[a] > stamps[b] for a,b in zip(phases,phases[1:])):
        raise ValueError('invalid split observation order')
    print(MARKER + json.dumps({'verified':True,'qt':qVersion(),'timestamps_ns':stamps,
        'elapsed_ms':{key:(stamps[key+'_frame']-stamps[key+'_start'])/1e6 for key in ('open','close','reopen')}}),flush=True)


def main():
    if sys.argv[1:] == ['--child']:
        return child()
    if len(sys.argv) != 4 or sys.argv[3] not in ('fresh','primed'):
        raise SystemExit('provide baseline candidate fresh|primed')
    roots = [Path(x).resolve() for x in sys.argv[1:3]]
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from apps.native.diagnostic import run_command
    revs = [revision(root) for root in roots]
    if revs[0] == revs[1]:
        raise ValueError('identical revisions')
    def launch(root, env):
        result = run_command([sys.executable,'-E','-s','-B',str(Path(__file__).resolve()),'--child'],
                             cwd=root,env=env,timeout=30)
        records=[line[len(MARKER):] for line in result['output'].splitlines() if line.startswith(MARKER)]
        if result['status'] != 'ok' or len(records)!=1:
            raise ValueError(str(result))
        row=json.loads(records[0])
        if row.get('verified') is not True:
            raise ValueError('unverified split')
        return row
    raw=[[],[]]
    primes=[[],[]]
    for i in range(100):
        for j in ((0,1) if i%2==0 else (1,0)):
            with profile_environment('files') as env:
                if sys.argv[3]=='primed':
                    primes[j].append(launch(roots[j],env))
                raw[j].append(launch(roots[j],env))
    if [revision(root) for root in roots] != revs or len({row['qt'] for rows in raw+primes for row in rows})!=1:
        raise ValueError('revision or runtime changed')
    def summarize(rows):
        return {phase:{f'p{int(p*100)}':sorted(row['elapsed_ms'][phase] for row in rows)[math.ceil(p*len(rows))-1]
                       for p in (.5,.95,.99)} for phase in ('open','close','reopen')}
    print(json.dumps(dict(complete=True,revisions=revs,profile_mode=sys.argv[3],
                          raw=raw,primes=primes,summary=[summarize(rows) for rows in raw]),allow_nan=False))


if __name__ == '__main__':
    main()
