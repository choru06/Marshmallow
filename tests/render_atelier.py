#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Paired offscreen evidence from the actual ThemeStudio, not a Wayland session."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QObject, QMetaObject, QPointF, QUrl, Qt, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest
from sugar_evidence import EvidenceWarnings, render_scene

SCENE = '''
import QtQuick
import "__SHELL_URI__" as Shell

Rectangle {
    id: root
    width: 940
    height: 1200
    property bool night: false
    property bool candidate: false
    property bool contrast: false
    property int phase: 0
    property int glossProbe: 45
    readonly property string liveMaterial: config.editingOptions.material
    readonly property string dockMaterial: config.editingOptions.surfaceMaterials.dock
    readonly property int editingGloss: config.editingOptions.glossStrength
    readonly property int savedGloss: config.glossStrength
    readonly property int savedTexture: config.textureStrength
    readonly property int savedOpacity: config.opacityPercent
    readonly property bool hasSubscopes: studio["recipeSubscopeOptions"] !== undefined
    readonly property bool saving: config.optionsSaving
    readonly property int composedGloss: studio["detailOptions"] !== undefined
        ? studio["detailOptions"].glossStrength : editingGloss
    readonly property bool hasSignature: studio.galleryCategories.some(category => category.id === "signature")
    readonly property string activeRecipe: config.activeThemeRecipe
    readonly property int decorationStrength: config.decorationStrength
    readonly property int effectCount: config.effectLayers.length
    color: config.paper

    Shell.Config {
        id: config
        Component.onCompleted: {
            settingsWritable = true;
            applyOptions(normalized({appearanceMode: root.night ? "dark" : "light",
                highContrast: root.contrast, reduceTransparency: root.contrast,
                animationsEnabled: false, reducedMotion: true, material: "porcelain",
                colorMode: "custom", customAccent: "#426B80", customTint: "#D7D4EA",
                surfaceMaterials: {panel:"inherit", dock:"paper", widget:"knit", control:"honey"},
                glossStrength: 45}));
        }
    }
    Shell.FocusScrollView {
        id: viewport
        objectName: "atelierEvidenceViewport"
        anchors.fill: parent
        anchors.margins: 16
        Shell.ThemeStudio {
            id: studio
            theme: config
            width: viewport.availableWidth
            blurAvailable: false
        }
    }
    onPhaseChanged: {
        if (phase === 7) {
            studio.mode = "recipes";
            studio.recipeScope = "all";
            studio.recipeFilter = hasSignature ? "signature" : "cozy";
            studio["readabilityOpen"] = false;
            if (viewport.contentItem && viewport.contentItem.contentY !== undefined)
                viewport.contentItem.contentY = 0;
        } else if (phase === 8) {
            studio["pickRecipe"](hasSignature ? "vanilla-souffle" : "cloud-marshmallow", "all", "global");
        } else if (phase === 9) {
            studio["beginRecipeDraft"]();
            studio["editRole"]("panel","glass");
            studio["editRole"]("dock","translucent");
            studio["editOption"]("opacityPercent",82);
            studio["readabilityOpen"] = true;
            if (viewport.contentItem && viewport.contentItem.contentY !== undefined)
                viewport.contentItem.contentY = 250;
        } else if (phase === 1) {
            studio["recipeScope"] = "material";
            studio["recipeMaterialTarget"] = "dock";
            studio["beginRecipeDraft"]();
            studio["pickRecipe"]("grape-jelly", "material", "dock");
        } else if (phase === 2) {
            studio.mode = "mix";
            studio["editOption"]("glossStrength", 65);
        } else if (phase === 3) {
            studio["applyRecipeDraft"]();
        } else if (phase === 4) {
            studio["readabilityOpen"] = true;
        } else if (phase === 5) {
            studio.mode = "recipes";
            studio["recipeMaterialTarget"] = "global";
            studio["recipeScope"] = hasSubscopes ? "gloss" : "material";
            studio["beginRecipeDraft"]();
            if (hasSubscopes) studio["pickRecipe"]("custard-pudding", "gloss", "global");
            else studio["editOption"]("glossStrength", 64);
            if (viewport.contentItem && viewport.contentItem.contentY !== undefined)
                viewport.contentItem.contentY = 0;
        } else if (phase === 6) {
            studio["applyRecipeDraft"]();
        }
    }
    onGlossProbeChanged: config.setOption("glossStrength", glossProbe)
}
'''


def capture(view, path):
    image = view.grabWindow()
    if image.isNull() or not image.save(str(path)):
        raise RuntimeError(f"Could not render {path}")


def reveal_recipe(root, recipe_id):
    """Verify the actual recipe target is inside the clipped scroll viewport."""
    viewport = root.findChild(QQuickItem, "atelierEvidenceViewport")
    card = root.findChild(QQuickItem, "themeRecipe_" + recipe_id)
    if viewport is None or card is None or not card.isVisible():
        raise RuntimeError(f"Missing visible gallery target: {recipe_id}")

    def bounds():
        p = card.mapToItem(viewport, QPointF(0, 0))
        return [p.x(), p.y(), card.width(), card.height()]

    def fits(box):
        x, y, w, h = box
        return (w >= 48 and h >= 48 and x >= -1 and y >= -1
                and x + w <= viewport.width() + 1 and y + h <= viewport.height() + 1)

    box = bounds()
    if not fits(box):
        card.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        # Exercise the real keyboard-focus reveal behavior, not a guessed offset.
        for _ in range(20):
            QTest.qWait(50)
            box = bounds()
            if fits(box):
                break
    if not fits(box):
        raise RuntimeError(f"Gallery target clipped: {recipe_id}, {box}")
    return {"card": recipe_id, "bounds": box,
            "viewport": [viewport.width(), viewport.height()]}


def distribution(values):
    ordered = sorted(values)
    return {"samples": len(ordered),
            **{f"p{p}_ms": round(ordered[math.ceil(len(ordered)*p/100)-1], 3)
               for p in (50, 95, 99)}}


def visual_child(root, name):
    """Repeater delegates are visual children, not necessarily QObject children."""
    pending = [root]
    while pending:
        item = pending.pop()
        if item.objectName() == name:
            return item
        pending.extend(item.childItems())
    return None


def reveal_and_capture(view, item, path):
    """Reveal the specimen itself, not a clipped offscreen portion of the studio."""
    root = view.rootObject()
    viewport = visual_child(root, "atelierEvidenceViewport")
    if viewport is None:
        raise RuntimeError("Atelier viewport missing")
    scroll = viewport.property("contentItem")
    content = scroll.property("contentItem")
    y = item.mapToItem(content, QPointF(0, 0)).y()
    origin = scroll.property("originY")
    maximum = max(origin, origin + scroll.property("contentHeight") - scroll.height())
    scroll.setProperty("contentY", max(origin, min(maximum, y - 18)))
    QTest.qWait(120)
    top = item.mapToScene(QPointF(0, 0)).y()
    bottom = item.mapToScene(QPointF(0, item.height())).y()
    if not item.isVisible() or item.width() <= 0 or top < -1 or bottom > view.height() + 1:
        raise RuntimeError(f"Specimen not entirely visible in capture: {top}, {bottom}, {view.height()}")
    capture(view, path)


def settings_store(root):
    store = root.findChild(QObject, "settingsStore")
    if store is None:
        raise RuntimeError("Settings fixture not found")
    return store


def finish_save(root):
    if root.property("saving") and not QMetaObject.invokeMethod(settings_store(root), "finishSave"):
        raise RuntimeError("Settings fixture did not acknowledge save")


def timing(view, app):
    """Common gloss edit on both revisions; capture cost is not GPU frame time."""
    root = view.rootObject()
    dispatch = []
    rendered = []
    for index in range(25):
        value = 65 if index % 2 == 0 else 45
        start = time.perf_counter_ns()
        root.setProperty("glossProbe", value)
        if root.property("editingGloss") != value:
            raise RuntimeError("Gloss edit was not applied to the live preview")
        end = time.perf_counter_ns()
        finish_save(root)
        app.processEvents()
        image = view.grabWindow()
        if image.isNull():
            raise RuntimeError("Timing render failed")
        if index >= 5:
            dispatch.append((end - start) / 1e6)
            rendered.append((time.perf_counter_ns() - start) / 1e6)
    return {"edit_and_readback": distribution(dispatch),
            "edit_save_process_grab": distribution(rendered),
            "limitations": "Software offscreen fixture; includes Qt event processing and image readback, not physical GPU or input-to-photon."}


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
    for name, width, height, night, contrast in (
            ("light-wide", 940, 1400, False, False),
            ("dark-narrow", 390, 1100, True, False),
            ("dark-contrast", 940, 1400, True, True)):
        dest = output / name
        dest.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mm-atelier-") as folder:
            work = Path(folder)
            source = work / "Atelier.qml"
            source.write_text(render_scene(SCENE, repo / "companion-shell"), encoding="utf-8")
            view = QQuickView()
            warnings = EvidenceWarnings()
            view.engine().warnings.connect(warnings.collect)
            view.engine().addImportPath(str(prepare_imports(work / "imports")))
            view.setInitialProperties({"width": width, "height": height, "night": night,
                                       "contrast": contrast, "candidate": args.candidate})
            view.setResizeMode(QQuickView.SizeRootObjectToView)
            view.setSource(QUrl.fromLocalFile(str(source)))
            if view.status() != QQuickView.Status.Ready:
                raise RuntimeError("\n".join(error.toString() for error in view.errors()))
            view.resize(width, height)
            view.show()
            QTest.qWait(500)
            root = view.rootObject()
            capture(view, dest / "before.png")
            report = timing(view, app)
            # Reset the common measurement to the original gloss before the
            # visual comparison. The two branches now start from the same seed.
            root.setProperty("glossProbe", 45)
            finish_save(root)
            QTest.qWait(200)
            store = settings_store(root)
            initial_writes = store.property("writeCount")
            root.setProperty("phase", 1)
            QTest.qWait(250)
            if store.property("writeCount") != initial_writes:
                raise RuntimeError("Recipe staging must not write on either revision")
            capture(view, dest / "scope.png")
            root.setProperty("phase", 2)
            QTest.qWait(200)
            before_apply = store.property("writeCount") - initial_writes
            expected_writes = 0
            if before_apply != expected_writes:
                raise RuntimeError(f"Unexpected pre-apply writes: {before_apply} != {expected_writes}")
            if (root.property("savedGloss") != 45 or
                    root.property("composedGloss") != 65):
                raise RuntimeError("Manual edit must remain staged, not persisted")
            finish_save(root)
            QTest.qWait(250)
            capture(view, dest / "manual.png")
            root.setProperty("phase", 3)
            finish_save(root)
            QTest.qWait(250)
            expected = ("porcelain", "jelly", 65)
            actual = (root.property("liveMaterial"), root.property("dockMaterial"), root.property("savedGloss"))
            if actual != expected:
                raise RuntimeError(f"Unexpected composition: {actual} != {expected}")
            total_writes = store.property("writeCount") - initial_writes
            if total_writes != expected_writes + 1:
                raise RuntimeError(f"Unexpected total writes: {total_writes}")
            capture(view, dest / "after.png")
            root.setProperty("phase", 4)
            QTest.qWait(250)
            capture(view, dest / "readability.png")
            if store.property("writeCount") - initial_writes != total_writes:
                raise RuntimeError("Readability report must not persist settings")
            # Same optical result on both revisions: baseline uses manual
            # editing, candidate borrows only the recipe gloss. No other axis
            # or role may change, and the staged edit must not write.
            preserved = (root.property("liveMaterial"), root.property("dockMaterial"),
                         root.property("savedTexture"), root.property("savedOpacity"))
            root.setProperty("phase", 5)
            QTest.qWait(250)
            if root.property("composedGloss") != 64 or root.property("savedGloss") != 65:
                raise RuntimeError("Gloss-only ingredient did not stage")
            if store.property("writeCount") - initial_writes != total_writes:
                raise RuntimeError("Gloss-only stage unexpectedly persisted")
            capture(view, dest / "gloss-ingredient-staged.png")
            root.setProperty("phase", 6)
            finish_save(root)
            QTest.qWait(250)
            if root.property("savedGloss") != 64 or preserved != (
                    root.property("liveMaterial"), root.property("dockMaterial"),
                    root.property("savedTexture"), root.property("savedOpacity")):
                raise RuntimeError("Gloss-only application altered other material axes")
            if store.property("writeCount") - initial_writes != total_writes + 1:
                raise RuntimeError("Gloss-only commit must write exactly once")
            capture(view, dest / "gloss-ingredient-applied.png")
            report.update({"gloss_ingredient": {"subscope_available": root.property("hasSubscopes"),
                           "gloss": root.property("savedGloss"), "preserved": list(preserved), "writes": 1}})
            report.update({"source_commit": commit, "qt": qVersion(), "scenario": name,
                           "dimensions": [width, height], "candidate": args.candidate,
                           "global_material": actual[0], "dock_override": actual[1],
                           "gloss_strength": actual[2], "writes_before_apply": before_apply,
                           "total_writes": total_writes})
            # Compare the same gallery location and material family. The
            # original decorative cloud and the signature variant are distinct
            # recipes; this is a curated visual comparison, not a pixel oracle.
            root.setProperty("phase", 7)
            QTest.qWait(250)
            expected_recipe = "vanilla-souffle" if root.property("hasSignature") else "cloud-marshmallow"
            gallery_bounds = reveal_recipe(root, expected_recipe)
            capture(view, dest / "signature-gallery.png")
            root.setProperty("phase", 8)
            finish_save(root)
            QTest.qWait(250)
            if root.property("activeRecipe") != expected_recipe:
                raise RuntimeError("Expected recipe was not applied")
            if root.property("hasSignature") and (root.property("decorationStrength") != 0 or
                                                  root.property("effectCount") != 0):
                raise RuntimeError("Signature recipe contains an unexpected decorative layer")
            applied_bounds = reveal_recipe(root, expected_recipe)
            capture(view, dest / "signature-applied.png")
            report["signature_comparison"] = {"recipe": expected_recipe,
                "decoration_strength": root.property("decorationStrength"),
                "effect_layers": root.property("effectCount"),
                "gallery_target": gallery_bounds, "applied_target": applied_bounds}
            writes_before_comparison = store.property("writeCount")
            root.setProperty("phase", 9)
            QTest.qWait(250)
            capture(view, dest / "backdrop-before.png")
            audit_loader = root.findChild(QObject, "themeReadabilityLoader")
            audit = audit_loader.property("item")
            available = audit.metaObject().indexOfProperty("specimensOpen") >= 0
            if available:
                audit.setProperty("specimensOpen", True)
                for backdrop in ("black", "white"):
                    audit.setProperty("backdropSample", backdrop)
                    QTest.qWait(250)
                    day = visual_child(audit, "themeCompareSpecimen_light")
                    night_sample = visual_child(audit, "themeCompareSpecimen_dark")
                    if day is None or night_sample is None:
                        raise RuntimeError(f"Day/night specimens missing from visual tree: day={day is not None}, night={night_sample is not None}")
                    if day.property("dark") or not night_sample.property("dark"):
                        raise RuntimeError(f"Day/night specimen mismatch: {day.property('dark')}, {night_sample.property('dark')}")
                    expected_alpha = 1.0 if contrast else 0.82
                    for specimen in (day, night_sample):
                        for name, alpha in (("previewPanel", expected_alpha), ("previewDock", expected_alpha),
                                            ("previewControl", 1.0), ("previewWidget", 1.0)):
                            surface = visual_child(specimen, name)
                            if surface is None or abs(surface.property("color").alphaF() - alpha) > 0.005:
                                raise RuntimeError(f"Backdrop alpha policy mismatch: {name}, expected {alpha}")
                    for family, specimen in (("day", day), ("night", night_sample)):
                        reveal_and_capture(view, specimen, dest / f"backdrop-{backdrop}-{family}.png")
            if store.property("writeCount") != writes_before_comparison:
                raise RuntimeError("Backdrop comparison must not persist settings")
            report["backdrop_comparison"] = {"available": available, "writes": 0}
            (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            warnings.verify(dest, "captured")
            view.close()
            view.deleteLater()
            app.processEvents()
            print(f"{name}: {actual}; {report['edit_and_readback']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
