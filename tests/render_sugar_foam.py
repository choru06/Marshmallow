#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired foam evidence using production TouchButton and the existing capture/timing helpers."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from render_sugar_skin import (
    QGuiApplication, QQuickView, QTest, QUrl, timing_pass, visual_pass,
)

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 720
    height: 360
    property bool night: false
    property string response: "classic"
    readonly property bool buttonDown: button.down
    property int clicks: 0
    readonly property bool configured: fixtureTheme.pressResponse === response
        && button.background.animatePress && button.background.theme === fixtureTheme
    color: fixtureTheme.paper
    Shell.Config {
        id: fixtureTheme
        Component.onCompleted: applyOptions(normalized({
            appearanceMode: root.night ? "dark" : "light",
            material: "milk", animationsEnabled: true, reducedMotion: false,
            pressResponse: root.response, motionStrength: 1, motionDistance: 12,
            graphicsQuality: "balanced", glossStrength: 60, textureStrength: 45
        }))
    }
    Text {
        x: 36; y: 30
        text: "SUGAR FOAM / " + root.response.toUpperCase()
        color: fixtureTheme.berry; font.pixelSize: 16
    }
    Text {
        x: 36; y: 62
        text: "공기층의 복원"
        color: fixtureTheme.ink; font.pixelSize: 28
        font.family: fixtureTheme.fontFamily
    }
    Shell.TouchButton {
        id: button
        x: 200; y: 135; width: 320; height: 96
        theme: fixtureTheme
        text: "마시멜로"
        hoverEnabled: true
        onClicked: root.clicks++
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 276
        text: "좌측 · 중앙 · 우측 · 하단"
        color: fixtureTheme.secondary; font.pixelSize: 16
        font.family: fixtureTheme.fontFamily
    }
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo, output = args.repo.resolve(), args.output_dir.resolve()
    sys.path.insert(0, str(repo / "tests"))
    from qml_fixtures import prepare_imports

    app = QGuiApplication(sys.argv[:1])
    for appearance in ("light", "dark"):
        for response in ("classic", "squish"):
            dest = output / appearance / response
            dest.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="mm-sugar-foam-") as directory:
                work = Path(directory)
                imports = prepare_imports(work / "imports")
                source = work / "FoamStudy.qml"
                source.write_text(SCENE.replace("__SHELL_URI__", (repo / "companion-shell").as_uri()), encoding="utf-8")
                view = QQuickView()
                warnings = []
                view.engine().warnings.connect(lambda items: warnings.extend(x.toString() for x in items))
                view.engine().addImportPath(str(imports))
                view.setInitialProperties({"night": appearance == "dark", "response": response})
                view.setSource(QUrl.fromLocalFile(str(source)))
                try:
                    if view.status() != QQuickView.Status.Ready:
                        raise RuntimeError("\n".join(e.toString() for e in view.errors()))
                    view.show()
                    QTest.qWait(700)
                    if not view.rootObject().property("configured") or warnings:
                        raise RuntimeError(f"Invalid foam fixture: {warnings}")
                    report = timing_pass(view)
                    report.update(appearance=appearance, press_response=response,
                                  source_commit=subprocess.check_output(
                                      ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip())
                    (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                    visual_pass(view, dest, work)
                    if warnings:
                        raise RuntimeError(f"QML warnings during evidence: {warnings}")
                finally:
                    (dest / "qml-warnings.json").write_text(json.dumps(warnings, indent=2) + "\n", encoding="utf-8")
                    view.close()
                    view.deleteLater()
                    app.processEvents()

    # Compare the production marshmallow material on both source revisions.
    from render_sugar_pore import render_study
    render_study(app, repo, output / "pore")


if __name__ == "__main__":
    main()
