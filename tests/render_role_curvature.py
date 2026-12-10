#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Actual role surfaces and scaled ThemePreview: paired offscreen shape evidence."""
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
from PySide6.QtCore import QUrl, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from sugar_evidence import EvidenceWarnings, render_scene

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell
Rectangle {
    id: root
    width: 740; height: 450
    color: config.paper
    property bool night: false
    property bool contrast: false
    property bool varied: false
    readonly property bool supported: config["surfaceRadii"] !== undefined
    readonly property real panelRadius: panel.radius
    readonly property real dockRadius: dock.radius
    readonly property real widgetRadius: widget.radius
    readonly property real controlRadius: button.curve
    readonly property real fixedRadius: fixed.curve
    readonly property real buttonWidth: button.width
    readonly property real buttonHeight: button.height
    Shell.Config {
        id: config
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light", highContrast:root.contrast,
            reduceTransparency:root.contrast, animationsEnabled:false, reducedMotion:true,
            surfaceRoundness:24, material:"marshmallow",
            surfaceMaterials:{panel:"porcelain",dock:"jelly",widget:"knit",control:"pearl"}
        }))
    }
    onVariedChanged: {
        if (!supported) return;
        const values = config.currentOptions();
        values.surfaceRadii = varied ? {panel:8,dock:12,widget:40,control:10}
            : {panel:-1,dock:-1,widget:-1,control:-1};
        config.applyOptions(config.normalized(values));
    }
    Shell.ThemePreview {
        theme:config; values:config.editingOptions
        x:24; y:22; width:320; height:172
    }
    Shell.MaterialSurface {
        id: panel; theme:config; surfaceRole:"panel"
        x:370; y:22; width:320; height:172
        color:config.surfaceColor(false,"panel")
        Text { anchors.centerIn:parent; color:config.ink; text:"패널"; font.pixelSize:20 }
    }
    Shell.MaterialSurface {
        id:dock; theme:config; surfaceRole:"dock"
        x:24; y:222; width:320; height:76
        color:config.surfaceColor(false,"dock")
        Text { anchors.centerIn:parent; color:config.ink; text:"독"; font.pixelSize:20 }
    }
    Shell.MaterialSurface {
        id:widget; theme:config; surfaceRole:"widget"
        x:370; y:222; width:320; height:180
        color:config.surfaceColor(false,"widget")
        Text { anchors.centerIn:parent; color:config.ink; text:"위젯"; font.pixelSize:20 }
    }
    Shell.TouchButton {
        id:button; theme:config
        x:24; y:322; width:150; height:60
        text:"기본 버튼"
    }
    Shell.TouchButton {
        id:fixed; theme:config
        x:194; y:322; width:150; height:60
        curve:30; text:"고정 형태"
    }
}
'''


def validate_support(root, candidate):
    supported = bool(root.property("supported"))
    if candidate and not supported:
        raise RuntimeError("Candidate lacks independent role curvature support")
    return supported


def self_test():
    """Missing support may produce baseline evidence, never candidate evidence."""
    import unittest
    from PySide6.QtCore import QObject

    class SupportChecks(unittest.TestCase):
        def runTest(self):
            root = QObject()
            root.setProperty("supported", False)
            self.assertFalse(validate_support(root, False))
            with self.assertRaisesRegex(RuntimeError, "Candidate lacks"):
                validate_support(root, True)
            root.setProperty("supported", True)
            self.assertTrue(validate_support(root, True))

    return 0 if unittest.TextTestRunner(verbosity=2).run(SupportChecks()).wasSuccessful() else 1


def run(app, repo, output, candidate=False):
    from qml_fixtures import prepare_imports
    for name, night, contrast in (("light", False, False), ("dark", True, False),
                                   ("dark-contrast", True, True)):
        dest = output / name
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-role-curvature-") as directory:
            work = Path(directory)
            scene = work / "Roles.qml"
            scene.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(prepare_imports(work / "imports")))
            view.setInitialProperties({"night":night, "contrast":contrast})
            try:
                view.setSource(QUrl.fromLocalFile(str(scene)))
                if view.status() != QQuickView.Status.Ready:
                    raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                view.show()
                QTest.qWait(200)
                root = view.rootObject()
                supported = validate_support(root, candidate)
                keys = ("panelRadius","dockRadius","widgetRadius","controlRadius","fixedRadius")
                def geometry():
                    return [root.property(k) for k in keys]
                def capture(filename):
                    img = view.grabWindow()
                    if img.isNull() or not img.save(str(dest / filename)):
                        raise RuntimeError("Role curvature capture failed")
                    return img
                initial = geometry()
                if initial != [24,24,24,12,30]:
                    raise RuntimeError(f"Unexpected inherited values: {initial}")
                bounds = [root.property("buttonWidth"),root.property("buttonHeight")]
                image = capture("inherited.png")
                start = time.monotonic_ns()
                root.setProperty("varied",True)
                mixed = geometry()
                elapsed = (time.monotonic_ns()-start)/1e6
                expected = [8,12,40,10,30] if supported else initial
                if mixed != expected or bounds != [root.property("buttonWidth"),root.property("buttonHeight")]:
                    raise RuntimeError(f"Role radius or input bounds mismatch: {mixed}")
                QTest.qWait(200)
                changed = capture("mixed.png")
                if supported and image == changed:
                    raise RuntimeError("Independent curvature changed no rendered pixels")
                root.setProperty("varied",False)
                QTest.qWait(200)
                if geometry() != initial or capture("restored.png") != image:
                    raise RuntimeError("Inherited geometry did not restore original pixels")
                report = {"source_commit":subprocess.check_output(
                    ["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip(),
                    "qt":qVersion(),"independent_shape_available":supported,"candidate":candidate,
                    "inherited":initial,"mixed":mixed,"button_bounds":bounds,
                    "edit_and_geometry_readback_ms":elapsed,"restored_pixels_equal":True,
                    "limitations":"Offscreen software fixture; no compositor or GPU latency claim."}
                (dest / "geometry.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                print(f"Role curvature {name}: {report}",flush=True)
            finally:
                try:
                    warnings.verify(dest,"role-curvature")
                finally:
                    view.close()
                    view.deleteLater()
                    app.processEvents()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path)
    parser.add_argument("--output-dir",type=Path)
    parser.add_argument("--candidate",action="store_true")
    parser.add_argument("--self-test",action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.repo is None or args.output_dir is None:
        parser.error("--repo and --output-dir are required unless --self-test is used")
    repo = args.repo.resolve()
    sys.path.insert(0,str(repo / "tests"))
    app = QGuiApplication(sys.argv[:1])
    run(app,repo,args.output_dir.resolve(),candidate=args.candidate)
    return 0


if __name__ == "__main__":
    sys.exit(main())
