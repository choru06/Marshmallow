#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired, role-isolated software render evidence for the shipped material raster."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_SCALE_FACTOR", "1")

from PySide6.QtCore import QUrl, qVersion
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from render_atelier import distribution, finish_save, settings_store
from sugar_evidence import EvidenceWarnings, find_visual_item, render_scene

ROLES = ("panel", "dock", "widget", "control")
CHANNELS = ("glossStrength", "textureStrength")
SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 720
    height: 520
    property bool night: false
    property bool contrast: false
    property int revision: 0
    property string probeRole: "panel"
    property string probeChannel: "glossStrength"
    property int probeValue: -1
    property bool accepted: false
    readonly property bool supported: config["surfaceOptics"] !== undefined
    readonly property bool saving: config.optionsSaving
    readonly property int observed: supported ? config.editingOptions.surfaceOptics[probeRole][probeChannel] : -2
    readonly property int durable: supported ? config.surfaceOptics[probeRole][probeChannel] : -2
    readonly property int globalGloss: config.glossStrength
    readonly property int globalTexture: config.textureStrength
    color: config.paper
    Shell.Config {
        id: config
        Component.onCompleted: {
            settingsWritable = true;
            applyOptions(normalized({appearanceMode: root.night ? "dark" : "light",
                highContrast: root.contrast, reduceTransparency: root.contrast,
                animationsEnabled: false, reducedMotion: true, graphicsQuality:"balanced",
                material:"pudding", decoration:"none", effectLayers:[], glossStrength:65, textureStrength:75,
                colorMode:"custom",customAccent:"#986026",customTint:"#F8D993"}));
        }
    }
    onRevisionChanged: {
        if (!supported) return;
        const next = JSON.parse(JSON.stringify(config.editingOptions.surfaceOptics));
        next[probeRole][probeChannel] = probeValue;
        accepted = config.setOption("surfaceOptics",next);
    }
    Repeater {
        model: ["panel","dock","widget","control"]
        Shell.MaterialSurface {
            id: surface
            required property string modelData
            required property int index
            objectName: "evidenceRole_" + modelData
            x: 24 + (index % 2) * 348
            y: 24 + Math.floor(index / 2) * 248
            width: 324
            height: 224
            theme: config
            surfaceRole: modelData
            radius: 24
            color: config.surfaceColor(false,modelData)
            decorative: false
            readonly property bool rasterReady: !!finishRaster && finishRaster.available
            readonly property real rasterGloss: finishRaster ? finishRaster.gloss : -1
            readonly property real rasterTexture: finishRaster ? finishRaster.texture : -1
            property int paintCount: 0
            Connections {
                target: surface.finishRaster
                ignoreUnknownSignals: true
                function onPaint() { surface.paintCount += 1; }
            }
            Text {
                anchors.centerIn: parent
                text: surface.modelData
                color: config.ink
                font.pixelSize: 18
                font.family: config.fontFamily
            }
        }
    }
}
'''


def regions(image):
    """Byte-exact crops at fixed logical geometry, independent of PNG compression."""
    if image.width() != 720 or image.height() != 520:
        raise RuntimeError(f"Unexpected evidence image size: {image.size()}")
    crops = {}
    for index, role in enumerate(ROLES):
        x, y = 24 + (index % 2) * 348, 24 + (index // 2) * 248
        crop = image.copy(x, y, 324, 224).convertToFormat(QImage.Format.Format_RGBA8888)
        crops[role] = bytes(crop.constBits())
    return crops


def diff_pixels(before, after):
    if len(before) != len(after) or len(before) % 4:
        raise RuntimeError("Incompatible role raster sizes")
    return sum(before[i:i+4] != after[i:i+4] for i in range(0, len(before), 4))


def read_roles(root, contrast):
    result = {}
    for role in ROLES:
        # Repeater delegates belong to the visual tree. Require exactly one
        # matching surface, even when its QObject owner is outside the scene.
        surface = find_visual_item(root, "evidenceRole_" + role)
        ready = surface.property("rasterReady")
        requested = surface.property("finishRequested")
        if contrast:
            if requested:
                raise RuntimeError("High contrast requested optical raster")
        elif not requested or not ready:
            raise RuntimeError("Missing ready optical raster: " + role)
        result[role] = {"requested": bool(requested), "paint_count": surface.property("paintCount"),
                        "gloss": surface.property("rasterGloss") if ready else None,
                        "texture": surface.property("rasterTexture") if ready else None}
    return result


def assert_readback(readings, role, channel, contrast):
    if contrast:
        return
    for name, values in readings.items():
        expected = (0 if name == role and channel == "glossStrength" else .65,
                    0 if name == role and channel == "textureStrength" else .75)
        if (abs(values["gloss"] - expected[0]) > 1e-6 or
                abs(values["texture"] - expected[1]) > 1e-6):
            raise RuntimeError(f"Optical channel mismatch: {name}: {values} vs {expected}")


def grab(view, path=None):
    image = view.grabWindow()
    if image.isNull() or (path is not None and not image.save(str(path))):
        raise RuntimeError("Role optics capture failed")
    return image


def edit(view, app, root, role, channel, value, revision):
    store = settings_store(root)
    writes = store.property("writeCount")
    root.setProperty("probeRole", role)
    root.setProperty("probeChannel", channel)
    root.setProperty("probeValue", value)
    start = time.perf_counter_ns()
    root.setProperty("revision", revision)
    if not root.property("accepted") or root.property("observed") != value:
        raise RuntimeError("Optical channel write was rejected or readback is stale")
    dispatch = (time.perf_counter_ns() - start) / 1e6
    finish_save(root)
    app.processEvents()
    grab(view)
    settle = (time.perf_counter_ns() - start) / 1e6
    if root.property("durable") != value or store.property("writeCount") != writes + 1:
        raise RuntimeError("Optical channel must commit exactly once")
    if (root.property("globalGloss"), root.property("globalTexture")) != (65, 75):
        raise RuntimeError("Role edit changed global optical values")
    # Canvas queues a next-turn paint; the stable image oracle is separate
    # from the timed dispatch/save/grab measurement above.
    QTest.qWait(180)
    return dispatch, settle


def run(view, app, dest, contrast):
    root = view.rootObject()
    baseline = regions(grab(view, dest / "inherited.png"))
    initial = read_roles(root, contrast)
    assert_readback(initial, None, None, contrast)
    samples = []
    dispatch, settled = [], []
    revision = 0
    for role in ROLES:
        for channel in CHANNELS:
            before = read_roles(root, contrast)
            revision += 1
            elapsed, total = edit(view, app, root, role, channel, 0, revision)
            dispatch.append(elapsed)
            settled.append(total)
            after = read_roles(root, contrast)
            assert_readback(after, role, channel, contrast)
            image = grab(view, dest / f"{role}-{channel}-zero.png")
            delta = {name: diff_pixels(baseline[name], crop)
                     for name, crop in regions(image).items()}
            paints = {name: after[name]["paint_count"] - before[name]["paint_count"] for name in ROLES}
            for name in ROLES:
                if name != role or contrast:
                    if delta[name]:
                        raise RuntimeError(f"Unselected or protected surface changed: {name}, {role}, {channel}")
                elif not delta[name]:
                    raise RuntimeError(f"Selected optical channel did not change pixels: {role}, {channel}")
            samples.append({"role": role, "channel": channel, "changed_pixels": delta,
                            "paint_notifications": paints, "readback": after})
            revision += 1
            edit(view, app, root, role, channel, -1, revision)
            restored = regions(grab(view))
            if restored != baseline:
                raise RuntimeError(f"Inheritance reset did not restore exact baseline: {role}, {channel}")
    grab(view, dest / "restored.png")
    return {"role_edits": samples, "writes": revision, "edit_and_readback": distribution(dispatch),
            "edit_save_process_grab": distribution(settled),
            "limitations": "8 samples per scenario; software offscreen readback, not GPU or input-to-photon; paint notification counts are diagnostic."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--candidate", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports
    app = QGuiApplication(sys.argv[:1])
    commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    for name, night, contrast in (("light", False, False), ("dark", True, False),
                                  ("dark-high-contrast", True, True)):
        dest = output / name
        dest.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-role-optics-") as folder:
            work = Path(folder)
            scene = work / "RoleOptics.qml"
            scene.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(prepare_imports(work / "imports")))
            view.setInitialProperties({"night": night, "contrast": contrast})
            view.setResizeMode(QQuickView.SizeRootObjectToView)
            view.setSource(QUrl.fromLocalFile(str(scene)))
            if view.status() != QQuickView.Status.Ready:
                raise RuntimeError("\n".join(error.toString() for error in view.errors()))
            view.resize(720, 520)
            view.show()
            QTest.qWait(500)
            root = view.rootObject()
            if not root.property("supported"):
                if args.candidate:
                    raise RuntimeError("Candidate lacks role optical channel support")
                report = {"supported": False, "reason": "Historical baseline lacks role channels"}
                grab(view, dest / "inherited.png")
            else:
                report = {"supported": True, **run(view, app, dest, contrast)}
            report.update(source_commit=commit, qt=qVersion(), scenario=name, candidate=args.candidate)
            (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            warnings.verify(dest, "role-optics")
            view.close()
            view.deleteLater()
            app.processEvents()
            print(f"{name}: role-optics evidence, supported={report['supported']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
