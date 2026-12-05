#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render the baked shader pack on Qt Quick's OpenGL RHI via Xvfb/Mesa.

This is a real shader/pixel smoke test, not a physical GPU performance test.
Run after sh companion-shell/shaders/bake.sh, under xvfb-run on CI.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
import faulthandler

os.environ["QT_QPA_PLATFORM"] = "xcb"
os.environ["QSG_RHI_BACKEND"] = "opengl"
# Basic loop avoids a Python/Qt render-thread GIL cycle during grabWindow().
os.environ["QSG_RENDER_LOOP"] = "basic"
os.environ["QT_SCALE_FACTOR"] = "1"
os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
os.environ.pop("QT_QUICK_BACKEND", None)

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView, QSGRendererInterface
from PySide6.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]
SHADERS = ROOT / "companion-shell/shaders"
QML = r'''
import QtQuick
Rectangle {
    id: root
    width: 256; height: 128; color: "white"
    property int mode: 0
    property real intensity: 1
    property real dx: 24
    property real dy: 0
    property real bend: 18
    ShaderEffect {
        anchors.fill: parent
        visible: root.mode === 1
        property vector2d resolution: Qt.vector2d(width,height)
        property real displacement: 42
        property real strength: root.intensity
        property color ink: "#d00000"
        fragmentShader: Qt.resolvedUrl("liquid.frag.qsb")
    }
    ShaderEffect {
        anchors.fill: parent
        visible: root.mode === 2
        property vector2d resolution: Qt.vector2d(width,height)
        property vector2d cardSize: Qt.vector2d(80,48)
        property real corner: 12
        property real displacement: 0
        property vector2d trailVector: Qt.vector2d(root.dx,root.dy)
        property real strength: root.intensity
        property color ink: "#d00000"
        fragmentShader: Qt.resolvedUrl("motion-blur.frag.qsb")
    }
    ShaderEffect {
        visible: root.mode === 4
        x: 48; y: 24; width: 160; height: 80
        property vector2d resolution: Qt.vector2d(width,height)
        property real corner: 20
        property real strength: root.intensity
        property color highlight: "#ffffff"
        property color accent: "#1238cc"
        fragmentShader: Qt.resolvedUrl("surface-glass.frag.qsb")
    }
    Item {
        id: glassPattern
        anchors.fill: parent
        visible: root.mode === 3
        Repeater {
            model: 16
            Rectangle {
                required property int index
                x: index*16; width: 16; height: 128
                color: index%2 ? "#1248dc" : "#dc4812"
            }
        }
    }
    ShaderEffectSource {
        id: texture
        sourceItem: glassPattern
        textureSize: Qt.size(256,128)
        live: true
        hideSource: false
        visible: false
    }
    ShaderEffect {
        visible: root.mode === 3
        x: 78; y: 24; width: 100; height: 80
        property var backdrop: texture
        property vector2d sourceSize: Qt.vector2d(256,128)
        property vector2d lensSize: Qt.vector2d(width,height)
        property vector4d lensRect: Qt.vector4d(x,y,width,height)
        property real corner: 20
        property real distortion: root.bend
        property real strength: 1
        property color tint: "#ffffff"
        fragmentShader: Qt.resolvedUrl("glass.frag.qsb")
    }
}
'''


class ShaderPackTests(unittest.TestCase):
    def test_source_and_binary_digests_gate_optional_pack(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory)
            shutil.copy2(ROOT / "companion-shell/start.sh", copy)
            shutil.copytree(SHADERS, copy / "shaders")
            def status():
                output = subprocess.check_output(["sh", str(copy / "start.sh"), "--shader-status"], text=True)
                return dict(line.split(": ") for line in output.splitlines())
            self.assertEqual(status(), {"liquid": "ready", "motion-blur": "ready", "glass": "ready", "surface-glass": "ready"})
            target = copy / "shaders/glass.frag"
            target.write_bytes(target.read_bytes() + b"\n// changed source\n")
            self.assertEqual(status()["glass"], "unavailable")
            binary = copy / "shaders/motion-blur.frag.qsb"
            binary.write_bytes(binary.read_bytes() + b"changed")
            self.assertEqual(status()["motion-blur"], "unavailable")
            (copy / "shaders/liquid.frag.qsb.stamp").unlink()
            self.assertEqual(status()["liquid"], "unavailable")


class ShaderPixelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print("shader harness: QApplication", flush=True)
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        # Do not install a Python Qt message callback: Mesa/Qt can log from a
        # render thread while the GUI thread is blocked in a native grab.
        # The workflow checks the process's native diagnostic output instead.
        cls.folder = tempfile.TemporaryDirectory(prefix="mm-shader-pixels-")
        path = Path(cls.folder.name)
        for name in ("liquid", "motion-blur", "glass", "surface-glass"):
            shutil.copy2(SHADERS / (name + ".frag.qsb"), path)
        source = path / "Harness.qml"
        source.write_text(QML, encoding="utf-8")
        cls.view = QQuickView()
        print("shader harness: load QML", flush=True)
        cls.view.setSource(QUrl.fromLocalFile(str(source)))
        if cls.view.status() == QQuickView.Status.Error:
            raise AssertionError("\n".join(str(e) for e in cls.view.errors()))
        print("shader harness: expose window", flush=True)
        cls.view.show()
        QTest.qWait(200)
        cls.root = cls.view.rootObject()
        if cls.view.rendererInterface().graphicsApi() != QSGRendererInterface.GraphicsApi.OpenGL:
            raise AssertionError("Expected OpenGL RHI, not Qt Quick software rendering")

    @classmethod
    def tearDownClass(cls):
        cls.view.close()
        cls.view.deleteLater()
        cls.app.processEvents()
        cls.folder.cleanup()


    def frame(self, mode, **props):
        for key, value in props.items():
            self.assertTrue(self.root.setProperty(key, value))
        self.root.setProperty("mode", mode)
        self.view.update()
        QTest.qWait(100)
        print("shader harness: grab mode", mode, props, flush=True)
        image = self.view.grabWindow()
        self.assertFalse(image.isNull())
        self.assertEqual((image.width(), image.height()), (256, 128))
        return image

    @staticmethod
    def red_mask(image, x, y):
        return 255 - image.pixelColor(x, y).green()

    def test_metaball_paints_only_when_enabled(self):
        zero = self.frame(1, intensity=0.0)
        full = self.frame(1, intensity=1.0)
        self.assertLess(self.red_mask(zero, 128, 64), 3)
        self.assertGreater(self.red_mask(full, 128, 64), 18)
        self.assertLess(self.red_mask(full, 5, 5), 3)

    def test_directional_trail_responds_to_both_axes_and_zero_speed(self):
        left = self.frame(2, intensity=1.0, dx=24.0, dy=0.0)
        right = self.frame(2, dx=-24.0, dy=0.0)
        up = self.frame(2, dx=0.0, dy=24.0)
        stop = self.frame(2, dx=0.0, dy=0.0)
        self.assertGreater(self.red_mask(left, 76, 64), 8)
        self.assertLess(self.red_mask(left, 180, 64), 3)
        self.assertGreater(self.red_mask(right, 180, 64), 8)
        self.assertLess(self.red_mask(right, 76, 64), 3)
        self.assertGreater(self.red_mask(up, 128, 28), 8)
        self.assertLess(self.red_mask(up, 128, 100), 3)
        self.assertLess(self.red_mask(stop, 128, 64), 3)

    def test_surface_glass_keeps_center_and_rounded_exterior_quiet(self):
        zero = self.frame(4, intensity=0.0)
        full = self.frame(4, intensity=1.0)
        self.assertEqual(full.pixelColor(48,24), zero.pixelColor(48,24))
        self.assertEqual(full.pixelColor(10,10), zero.pixelColor(10,10))
        center = full.pixelColor(128,64)
        self.assertGreaterEqual(center.red(), 253)
        self.assertGreaterEqual(center.green(), 253)
        # Tint on the bottom/right rim; reflection is subtle on white.
        self.assertLess(full.pixelColor(128,102).red(), 250)
        self.assertEqual(zero.pixelColor(128,102).red(), 255)

    def test_native_material_uses_baked_edge_shader_and_local_blur(self):
        source = Path(self.folder.name) / "NativeMaterial.qml"
        source.write_text("""import QtQuick
import Marshmallow.Kit 1.0
Rectangle {
    width: 256; height: 128; color: "white"
    property var sampleTheme: ({window:"#E2E8FF",card:"#EDF0FF",tint:"#C2C8FF",berry:"#51428B",
        accent:"#51428B",ink:"#222222",muted:"#333333",radius:16,materialEffectsAllowed:true,
        gpuMaterialAllowed:true,effectiveGraphicsQuality:"detail",glossStrength:80,
        textureStrength:40,decorationStrength:0,effectStrength:0,effectLayers:[],decoration:"none"})
    Rectangle {
        id: localBackground
        anchors.fill: parent
        readonly property bool mallowBackdrop: true
        gradient: Gradient {
            GradientStop { position: 0; color: "#D0DDFF" }
            GradientStop { position: 1; color: "#EBC4D8" }
        }
    }
    MallowMaterialSurface {
        objectName: "nativeGlass"
        x:48; y:24; width:160; height:80
        theme: parent.sampleTheme; material:"glass"; color:"#EDF0FF"
        effectOpacity:0.3; allowLocalBlur:true; backdrop:localBackground
    }
}""", encoding="utf-8")
        from PySide6.QtCore import QObject
        view = QQuickView()
        try:
            view.engine().addImportPath(str(ROOT / "apps/native/qml"))
            view.setSource(QUrl.fromLocalFile(str(source)))
            self.assertNotEqual(view.status(), QQuickView.Status.Error,
                                "\\n".join(str(e) for e in view.errors()))
            view.show()
            QTest.qWait(250)
            surface = view.rootObject().findChild(QObject, "nativeGlass")
            self.assertIsNotNone(surface)
            self.assertTrue(surface.property("gpuActive"))
            self.assertTrue(surface.property("localBlurActive"))
            painted = view.grabWindow()
            self.assertFalse(painted.isNull())
            surface.setProperty("allowLocalBlur", False)
            QTest.qWait(100)
            no_blur = view.grabWindow()
            self.assertNotEqual(painted.pixelColor(128, 64), no_blur.pixelColor(128, 64),
                                "local blur must contribute real pixels")
            surface.setProperty("preserveContentColor", True)
            QTest.qWait(100)
            plain = view.grabWindow()
            self.assertNotEqual(painted.pixelColor(128, 64), plain.pixelColor(128, 64))
            self.assertFalse(surface.property("gpuActive"))
            self.assertFalse(surface.property("localBlurActive"))
        finally:
            view.close()
            view.deleteLater()
            self.app.processEvents()

    def test_glass_samples_local_texture_and_refracts_it(self):
        flat = self.frame(3, bend=0.0)
        bent = self.frame(3, bend=18.0)
        center = bent.pixelColor(128, 64)
        self.assertGreater(max(center.red(), center.blue()), 100, "texture must not be black")
        self.assertEqual(flat.pixelColor(10, 10), bent.pixelColor(10, 10))
        changed = 0
        for y in range(38, 91, 4):
            for x in range(90, 167, 4):
                a, b = flat.pixelColor(x, y), bent.pixelColor(x, y)
                changed += abs(a.red()-b.red())+abs(a.blue()-b.blue()) > 20
        self.assertGreater(changed, 15, "distortion must change the sampled pattern")


if __name__ == "__main__":
    faulthandler.enable()
    faulthandler.dump_traceback_later(30, repeat=False)
    try:
        unittest.main()
    finally:
        faulthandler.cancel_dump_traceback_later()
