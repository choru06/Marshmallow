#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Record the actual Gallery controls, independently of the timing pass.

Run the SAME script against two checkouts with --repo. No desktop capture,
host settings, synthetic drawing, or visual assertions based on timing.
"""
import argparse
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from time import perf_counter_ns


def summary(values):
    ordered = sorted(values)
    def percentile(p):
        return ordered[max(0, math.ceil(len(ordered) * p) - 1)] if ordered else None
    return {"count": len(ordered), "p50Ms": percentile(.5), "p95Ms": percentile(.95),
            "samplesMs": values}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dark", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Only explicit checkouts, never the user's running desktop.
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QUICK_BACKEND"] = "software"
    sys.path.insert(0, str(repo))
    from PySide6.QtCore import QObject, QPoint, QPointF, Qt, qVersion
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QTest
    from apps.native.host import make_host, create_engine

    QQuickStyle.setStyle("Basic")
    app = QGuiApplication([])
    host = make_host("gallery", dark=args.dark, reduced_motion=False,
                     motion_settings={"motionDessert": "marshmallow", "speed": 1},
                     appearance_settings={"graphicsQuality": "detail", "graphicsOnBattery": False,
                                          "glossStrength": 60, "textureStrength": 45})
    engine, url = create_engine("gallery", host)
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(x.toString() for x in items))
    engine.load(url)
    if not engine.rootObjects():
        raise RuntimeError(warnings)
    window = engine.rootObjects()[0]
    window.resize(560, 760)
    window.show()
    QTest.qWait(300)

    def item(name):
        pending = [window.contentItem()]
        while pending:
            obj = pending.pop()
            if obj.objectName() == name:
                return obj
            pending.extend(obj.childItems())
        raise RuntimeError("missing control: " + name)

    button, switch = item("sampleNormalButton"), item("sampleSwitch")
    field = item("sampleField")
    well = field.property("background")
    press_ms = int(host.theme["pressMs"])
    release_ms = int(host.theme["releaseMs"])
    if not host.theme["motionSpatial"] or not press_ms or not release_ms:
        raise RuntimeError("motion fixture is not active")
    left, modifier = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    away = QPoint(1, 1)

    contacts = {"left": (.15, .5), "centre": (.5, .5), "right": (.85, .5), "bottom": (.5, .85)}

    def point(control, fraction=(.5, .5)):
        p = control.mapToScene(QPointF(control.width() * fraction[0], control.height() * fraction[1]))
        return QPoint(round(p.x()), round(p.y()))

    def press(control, fraction=(.5, .5)):
        at = point(control, fraction)
        QTest.mousePress(window, left, modifier, at)
        if not control.property("pressed"):
            QTest.mouseRelease(window, left, modifier, at)
            raise RuntimeError("input did not reach " + control.objectName())

    def release(control, fraction=(.5, .5)):
        QTest.mouseRelease(window, left, modifier, point(control, fraction))
        if control.property("pressed"):
            raise RuntimeError("input did not release " + control.objectName())

    # Measure real Qt callback cadence and synchronous QTest dispatch/readback
    # without any grabs or PNG encoding. These are NOT display latency or GPU
    # frame times. Empty/partial callback streams remain explicitly incomplete.
    swaps = []
    gaps = []
    dispatch = []
    phase_counts = []
    by_control = {}
    contact_timings = {name: {"dispatch": [], "gaps": [], "counts": []} for name in contacts}

    def swapped():
        swaps.append(perf_counter_ns())

    window.frameSwapped.connect(swapped, Qt.ConnectionType.DirectConnection)
    try:
        for control in (button, switch):
            metrics = by_control[control.objectName()] = {"dispatch": [], "gaps": [], "counts": []}
            for trial in range(12):
                name = list(contacts)[trial % len(contacts)] if control == button else "centre"
                fraction = contacts[name]
                contact_metrics = contact_timings[name] if control == button else None
                QTest.mouseMove(window, point(control, fraction))
                QTest.qWait(press_ms + 50)
                start = len(swaps)
                t = perf_counter_ns()
                press(control, fraction)
                dispatch.append((perf_counter_ns() - t) / 1e6)
                metrics["dispatch"].append(dispatch[-1])
                if contact_metrics is not None:
                    contact_metrics["dispatch"].append(dispatch[-1])
                try:
                    QTest.qWait(press_ms + 35)
                    mid = len(swaps)
                finally:
                    release(control, fraction)
                QTest.qWait(release_ms + 50)
                end = len(swaps)
                for samples in (swaps[start:mid], swaps[mid:end]):
                    phase_counts.append(len(samples))
                    intervals = [(b-a) / 1e6 for a, b in zip(samples, samples[1:])]
                    gaps.extend(intervals)
                    metrics["gaps"].extend(intervals)
                    metrics["counts"].append(len(samples))
                    if contact_metrics is not None:
                        contact_metrics["gaps"].extend(intervals)
                        contact_metrics["counts"].append(len(samples))
                QTest.mouseMove(window, away)
                QTest.qWait(release_ms + 50)
        # Same native field on both versions. Keep input readback separate
        # from image capture and from the existing button/switch metrics.
        field_metrics = {"dispatch": [], "gaps": [], "counts": []}
        by_control[field.objectName()] = field_metrics
        for _ in range(6):
            button.forceActiveFocus()
            QTest.qWait(release_ms + 50)
            first = len(swaps)
            started = perf_counter_ns()
            QTest.mouseClick(window, left, modifier, point(field))
            if not field.property("activeFocus"):
                raise RuntimeError("field did not receive focus")
            field_metrics["dispatch"].append((perf_counter_ns() - started) / 1e6)
            QTest.qWait(press_ms + 50)
            middle = len(swaps)
            button.forceActiveFocus()
            QTest.qWait(release_ms + 50)
            for samples in (swaps[first:middle], swaps[middle:]):
                field_metrics["counts"].append(len(samples))
                field_metrics["gaps"].extend((b-a)/1e6 for a,b in zip(samples,samples[1:]))
    finally:
        window.frameSwapped.disconnect(swapped)

    # Separate evidence pass: encode AFTER capture, and record the true
    # elapsed capture times alongside the nominal 25fps preview.
    frames = output / "frames"
    frames.mkdir(exist_ok=False)
    capture_times = []
    start = perf_counter_ns()

    def grab(path):
        image = window.grabWindow()
        if image.isNull() or not image.save(str(path)):
            raise RuntimeError("Qt could not capture " + str(path))

    def frame():
        capture_times.append((perf_counter_ns()-start)/1e6)
        grab(frames / ("%04d.png" % (len(capture_times)-1)))

    def hold(ms):
        for _ in range(max(1, math.ceil(ms/40))):
            frame()
            QTest.qWait(40)

    QTest.mouseMove(window, away)
    QTest.qWait(release_ms + 100)
    grab(output / "01-rest.png")
    hold(160)
    QTest.mouseMove(window, point(button))
    hold(press_ms + 80)
    grab(output / "02-hover.png")
    press(button)
    try:
        hold(press_ms + 80)
        grab(output / "03-pressed.png")
    finally:
        release(button)
    hold(release_ms + 100)
    QTest.mouseMove(window, away)
    hold(release_ms + 50)
    # Same real contacts on baseline and candidate. A native contact rim is
    # optional on baseline, but if present its readback must match the input.
    contact_readbacks = {}
    native_motion = button.findChild(QObject, "mallowPressMotion")
    # Keep the background wrapper alive across the capture event loops.
    # A temporary PySide wrapper can retire its child wrappers on collection.
    native_face = button.property("background")
    native_side = native_face.findChild(QQuickItem, "mallowSideContactRim")
    for name, fraction in contacts.items():
        QTest.mouseMove(window, point(button, fraction))
        hold(press_ms + 50)
        press(button, fraction)
        try:
            hold(press_ms + 80)
            record = {"requested": fraction, "actual": None, "sideVisible": None}
            if native_motion is not None:
                actual = native_motion.property("contactPosition")
                record["actual"] = [actual.x(), actual.y()]
                if max(abs(actual.x()-fraction[0]), abs(actual.y()-fraction[1])) > .05:
                    raise RuntimeError("Native contact readback does not match " + name)
            if native_side is not None:
                record["sideVisible"] = native_side.isVisible()
                if native_side.isVisible() != (name in ("left", "right")):
                    raise RuntimeError("Native side rim visibility does not match " + name)
            contact_readbacks[name] = record
            grab(output / ("contact-" + name + ".png"))
        finally:
            release(button, fraction)
        hold(release_ms + 80)
        QTest.mouseMove(window, away)
        hold(release_ms + 50)
    QTest.mouseMove(window, point(switch))
    before = switch.property("checked")
    press(switch)
    try:
        hold(press_ms + 80)
        grab(output / "04-switch-pressed.png")
    finally:
        release(switch)
    hold(release_ms + 100)
    if switch.property("checked") == before:
        raise RuntimeError("switch did not toggle")
    grab(output / "05-switch-settled.png")
    QTest.mouseMove(window, away)
    hold(160)
    # An external state update isolates the travel silhouette from the press
    # clock. Capture a real intermediate pose, not a forced animation value.
    switch.setProperty("checked", not switch.property("checked"))
    transit = None
    thumb = item("switchThumb")
    for _ in range(100):
        QTest.qWait(8)
        phase = switch.property("paintedPosition")
        if .20 <= phase <= .80 and transit is None:
            grab(output / "06-switch-travel.png")
            transit = {"phase": phase, "width": thumb.width(), "height": thumb.height()}
        if switch.property("paintedPosition") == switch.property("visualPosition"):
            break
    hold(160)
    grab(output / "07-switch-external-settled.png")
    # Record a second external transition in the video; keep the high-rate
    # intermediate screenshot sampling above separate from PNG encoding.
    switch.setProperty("checked", not switch.property("checked"))
    hold(max(400, release_ms) + 100)
    hold(160)
    button.forceActiveFocus()
    QTest.qWait(release_ms + 80)
    grab(output / "08-well-rest.png")
    QTest.mouseClick(window, left, modifier, point(field))
    if not field.property("activeFocus") or well.property("outlineWidth") != 2:
        raise RuntimeError("semantic focus must be immediate")
    hold(press_ms + 80)
    grab(output / "09-well-focus.png")
    button.forceActiveFocus()
    hold(release_ms + 100)
    grab(output / "10-well-recovered.png")
    video = shutil.which("ffmpeg")
    if video:
        subprocess.run([video, "-loglevel", "error", "-y", "-framerate", "25",
                        "-i", str(frames / "%04d.png"), "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", str(output / "motion.mp4")], check=True)
        shutil.rmtree(frames)
    # Material-only tab evidence, separate from the motion timing and video.
    # Both revisions receive the identical role-only changes. Baseline may
    # lack material properties; record that honestly rather than simulating.
    tab = item("tabDialogs")
    bar = item("galleryTabBar")
    bar.setProperty("currentIndex", 0)
    QTest.mouseMove(window, away)
    QTest.qWait(80)
    face = tab.property("background")
    bounds = (tab.x(), tab.y(), tab.width(), tab.height())
    tab_samples = []
    flavour = host.theme["flavour"]
    for trial in range(15):
        material = "marshmallow" if trial % 2 == 0 else "jelly"
        host._appearance_settings["surfaceMaterials"] = {"widget": "paper", "control": material}
        started = perf_counter_ns()
        if not host.selectTheme(flavour, args.dark, 16, False):
            raise RuntimeError("Could not update tab material")
        if host.theme["controlMaterial"] != material:
            raise RuntimeError("Role update failed")
        rendered_material = face.property("material")
        if rendered_material is not None and rendered_material != material:
            raise RuntimeError("Tab role did not propagate")
        elapsed = (perf_counter_ns() - started) / 1e6
        if trial >= 3:
            tab_samples.append(elapsed)
        QTest.qWait(30)
        if trial in (0, 1):
            grab(output / ("tab-" + material + ".png"))
    if bounds != (tab.x(), tab.y(), tab.width(), tab.height()):
        raise RuntimeError("Material-only update changed the tab input geometry")
    tab_finish = face.property("finishActive")
    tab_material = face.property("material")
    host._appearance_settings.update(highContrast=True, reduceTransparency=True)
    if not host.selectTheme(flavour, args.dark, 16, True):
        raise RuntimeError("Could not apply accessibility fallback")
    QTest.qWait(80)
    if face.property("finishActive") is True:
        raise RuntimeError("High contrast must suppress the tab finish")
    grab(output / "tab-high-contrast.png")
    tab_report = {"material": tab_material, "finishActive": tab_finish,
                  "highContrastFinishActive": face.property("finishActive"),
                  "roleUpdateDispatchAndReadback": summary(tab_samples),
                  "limits": "Theme resolution and synchronous readback only; excludes frame rendering."}
    revision = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                              check=True, text=True, capture_output=True).stdout.strip()
    report = {"revision": revision, "qt": qVersion(), "platform": platform.platform(),
              "backend": "Qt Quick offscreen software", "size": [window.width(), window.height()],
              "dark": args.dark, "pressMs": press_ms, "releaseMs": release_ms,
              "dispatchAndReadback": summary(dispatch),
              "frameSwappedGaps": summary(gaps),
              "phaseCallbackCounts": phase_counts,
              "switchTravelCapture": transit,
              "contactReadbacks": contact_readbacks,
              "tabMaterialEvidence": tab_report,
              "perContact": {name: {"dispatchAndReadback": summary(m["dispatch"]),
                                    "frameSwappedGaps": summary(m["gaps"]),
                                    "phaseCallbackCounts": m["counts"],
                                    "frameCadenceComplete": all(n >= 2 for n in m["counts"])}
                             for name, m in contact_timings.items()},
              "perControl": {name: {"dispatchAndReadback": summary(m["dispatch"]),
                                   "frameSwappedGaps": summary(m["gaps"]),
                                   "phaseCallbackCounts": m["counts"],
                                   "frameCadenceComplete": all(n >= 2 for n in m["counts"])}
                             for name, m in by_control.items()},
              "frameCadenceComplete": all(n >= 2 for n in phase_counts),
              "captureTimesMs": capture_times, "videoNominalFps": 25 if video else None,
              "warnings": warnings,
              "limits": "QTest dispatch/readback and frameSwapped notification cadence only; not real display/input-to-photon latency or GPU render time. Video sampling/PNG overhead excluded from timing pass."}
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    window.close()
    app.processEvents()
    if warnings:
        raise RuntimeError(warnings)


if __name__ == "__main__":
    main()
