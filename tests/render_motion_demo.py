#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Record the real Motion Studio preview with isolated settings (PySide6 + Pillow).

This is an optional visual review tool, not a performance benchmark. It uses
the same QML and motion resolver as the shell, with test services/settings.
"""
from pathlib import Path
import argparse
import io
import json
import os
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="art/Motion-Recipes.gif")
    args = parser.parse_args()
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QUICK_BACKEND"] = "software"
    from PIL import Image
    from PySide6.QtCore import Q_ARG, QBuffer, QIODevice, QMetaObject, QTimer, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickView

    repo = Path(__file__).resolve().parents[1]
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    pairs = [["apple", "pudding"], ["material", "jelly"], ["oneui", "mochi"], ["fluent", "sorbet"]]
    variants = [[base, dessert, mode] for base, dessert in pairs for mode in ["sheet", "press"]]
    qml = '''import QtQuick
import "%s" as Shell
Rectangle {
    width: 800; height: 640; color: settings.paper
    Shell.Config { id: settings }
    Shell.MotionSettings { id: studio; anchors.fill: parent; anchors.margins: 24; theme: settings }
    function find(item, name) {
        if (item.objectName === name) return item;
        for (const child of item.children) { const result = find(child, name); if (result) return result; }
        return null;
    }
    function prepare(value) {
        const data = JSON.parse(value);
        settings.applyStyle(data[0]);
        settings.applyDessert(data[1]);
        find(studio, "motionPreview").mode = data[2];
        if (!studio.wideLayout) studio.showPreview();
    }
    function play() { find(studio, "motionPreview").replay(); }
}
''' % (repo / "companion-shell").as_uri()
    app = QGuiApplication([])
    view = QQuickView()
    view.engine().addImportPath(str(repo / "tests/qml/stubs"))
    frames = []
    state = {"variant": 0, "frame": 0}
    frame_interval = 40
    frames_per_variant = 32
    timer = QTimer()
    timer.setInterval(frame_interval)

    def prepare():
        QMetaObject.invokeMethod(view.rootObject(), "prepare", Q_ARG("QVariant", json.dumps(variants[state["variant"]])))
        QTimer.singleShot(120, play)

    def play():
        QMetaObject.invokeMethod(view.rootObject(), "play")
        state["frame"] = 0
        timer.start()

    def capture():
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        view.grabWindow().save(buffer, "PNG")
        frames.append(Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGB"))
        state["frame"] += 1
        if state["frame"] < frames_per_variant:
            return
        timer.stop()
        state["variant"] += 1
        if state["variant"] < len(variants):
            prepare()
        else:
            app.quit()

    timer.timeout.connect(capture)
    with tempfile.TemporaryDirectory(prefix="marshmallow-motion-render-") as folder:
        source = Path(folder) / "motion.qml"
        source.write_text(qml, encoding="utf-8")
        view.setSource(QUrl.fromLocalFile(str(source)))
        if view.status() == QQuickView.Status.Error:
            raise RuntimeError("Motion Studio could not be loaded")
        view.show()
        QTimer.singleShot(400, prepare)
        app.exec()

    if len(frames) != len(variants) * frames_per_variant:
        raise RuntimeError("Incomplete motion recording")
    palette = frames[0].quantize(colors=160)
    indexed = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
    indexed[0].save(output, save_all=True, append_images=indexed[1:], duration=frame_interval,
                    loop=0, optimize=True, disposal=1)
    print(f"{output}: {len(frames)} source frames, {output.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
