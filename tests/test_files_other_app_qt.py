#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the installed Files chooser through Qt and a real Rust helper."""
import base64
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DAEMON = os.environ.get("MARSHMALLOW_DAEMON")
WAYLAND = os.environ.get("MM_TEST_OPEN_WITH_COMPOSITOR")
A, B = "org.example.First.desktop", "org.example.Other.desktop"
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")

# Stage in a separate interpreter so importing the installer does not cache
# checkout-side apps.native modules in the process which exercises Files.
STAGE = """
from pathlib import Path
import sys
from unittest.mock import patch
import touch_session as session
root, daemon = map(Path, sys.argv[1:])
layout = session.Layout(root / "data", root / "config", standalone=True)
with patch.object(session, "standalone_daemon", return_value=daemon):
    payload = session.sources(layout, set())["bundle"]
layout.bundle.parent.mkdir(parents=True)
session.copy_payload(payload, layout.bundle)
print(layout.bundle)
"""

# Record only fixed fixture outcomes. Never log the received arguments.
RECORDER = """#!/usr/bin/python3 -B
from pathlib import Path
import sys
root = Path(__file__).parent
expected = str(root / "documents/한 장.gif")
with (root / "received").open("a") as log:
    print("chosen" if sys.argv[1:] == ["other", expected] else "wrong", file=log)
"""


@unittest.skipUnless(DAEMON or WAYLAND, "set MARSHMALLOW_DAEMON to the built standalone binary")
class InstalledOpenWithTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQuickControls2 import QQuickStyle

        daemon = Path(DAEMON or "").resolve()
        if not daemon.is_file() or not os.access(daemon, os.X_OK):
            raise AssertionError("missing standalone daemon")
        temp = tempfile.TemporaryDirectory(prefix="mallow-installed-")
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        if not WAYLAND:
            isolated = patch.dict(os.environ, {
                "HOME": str(root), "XDG_RUNTIME_DIR": str(root), "XDG_CACHE_HOME": str(root / "cache"),
                "XDG_CONFIG_HOME": str(root / "config"), "DBUS_SESSION_BUS_ADDRESS": "disabled:",
            })
            isolated.start()
            cls.addClassCleanup(isolated.stop)
        staged = subprocess.run([sys.executable, "-B", "-c", STAGE, root, daemon],
                                cwd=ROOT, capture_output=True, text=True, timeout=60)
        if staged.returncode:
            raise AssertionError("standalone bundle staging failed")
        cls.bundle = Path(staged.stdout.strip())
        sys.path.insert(0, str(cls.bundle))
        cls.addClassCleanup(sys.path.remove, str(cls.bundle))
        from apps.native import host
        if host.ROOT != cls.bundle:
            raise AssertionError("not running the installed host")
        cls.runtime = host
        if not QGuiApplication.instance():
            QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QObject, Qt
        from PySide6.QtQuick import QQuickWindow
        temp = tempfile.TemporaryDirectory(prefix="mallow-choice-")
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        data, config, runtime = home / "data", home / "config", home / "run"
        apps, docs = data / "applications", home / "documents"
        for directory in (apps, data / "mime", config, runtime, docs):
            directory.mkdir(mode=0o700, parents=True)
        profile = patch.dict(os.environ, {
            "HOME": str(home), "XDG_DATA_HOME": str(data), "XDG_CONFIG_HOME": str(config),
            "XDG_DATA_DIRS": str(home / "share"), "XDG_CONFIG_DIRS": str(home / "etc"),
            "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"] if WAYLAND else str(runtime),
            "XDG_CACHE_HOME": str(home / "cache"),
            "XDG_CURRENT_DESKTOP": "Marshmallow", "GIO_USE_VFS": "local",
            "DBUS_SESSION_BUS_ADDRESS": "disabled:",
        })
        profile.start()
        self.addCleanup(profile.stop)
        # Discover the staged daemon without a caller-supplied path.
        os.environ.pop("MARSHMALLOW_DAEMON", None)
        self.source = docs / "한 장.gif"
        self.source.write_bytes(GIF)
        (docs / "두 장.gif").write_bytes(GIF)
        self.received = home / "received"
        recorder = home / "record"
        recorder.write_text(RECORDER)
        recorder.chmod(0o700)
        for app_id, arg in ((A, "first"), (B, "other")):
            (apps / app_id).write_text(
                "[Desktop Entry]\nType=Application\nName=같은 이름\n"
                f"Exec={recorder} {arg} %f\nMimeType=image/gif;\n")
        self.chosen = apps / B
        (data / "mime/globs2").write_text("50:image/gif:*.gif\n")
        (apps / "mimeinfo.cache").write_text(f"[MIME Cache]\nimage/gif={A};{B};\n")
        self.prefs = config / "mimeapps.list"
        self.prefs.write_text(f"[Default Applications]\nimage/gif={A};\n")
        self.initial = self.prefs.read_bytes()
        self.host = self.runtime.make_host("files", files_home=docs, reduced_motion=True,
                                           appearance_settings={"textScale": 1.3})
        self.defaults = []
        self.host._open_url = lambda url: self.defaults.append(url.toLocalFile()) or True
        engine, url = self.runtime.create_engine("files", self.host)
        self.addCleanup(self.runtime.dispose_native_host, self.host, engine)
        self.warnings = []
        engine.warnings.connect(lambda errors: self.warnings.append(len(errors)))
        engine.load(url)
        self.assertTrue(engine.rootObjects(), "installed Files could not load")
        self.window = engine.rootObjects()[0]
        self.addCleanup(self.window.close)
        self.window.resize(840, 760)
        self.assertIsInstance(self.window, QQuickWindow)
        if WAYLAND:
            self.assertEqual(self.app.platformName(), "wayland")
            self.assertTrue(QTest.qWaitForWindowExposed(self.window, 5000),
                            "installed Files was not exposed on the private output")
        else:
            self.window.requestActivate()
        self.qt, self.test = Qt, QTest
        self.dialog = self.window.findChild(QObject, "filesOpenWithDialog")
        self.assertIsNotNone(self.dialog)
        self.properties_dialog = self.window.findChild(QObject, "filesPropertiesDialog")
        self.assertIsNotNone(self.properties_dialog)
        self.wait(lambda: not self.host.busy and len(self.host.rows) == 2, frame=True)
        self.listing = self.item("filesListing")
        self.index = self.host.visibleRowIndex(str(self.source))
        self.assertIn(self.index, (0, 1))
        self.click("fileEntry" + str(self.index))
        self.wait(lambda: self.window.property("selectedPath") == str(self.source), frame=True)

    def status(self):
        # Fixed fixture facts only: no paths, application arguments or error strings.
        info = self.host.openWithInfo
        state = info.get("state", "idle")
        return (f"{self.window.width()}x{self.window.height()} compact={self.window.property('compactHeader')} "
                f"selected={self.window.property('selectedPath') == str(self.source)} "
                f"canOpen={self.window.property('canOpen')} busy={self.host.busy} "
                f"chooser={state} dialog={self.dialog.property('visible')} "
                f"properties={self.properties_dialog.property('visible')}")

    def wait(self, condition, *, frame=False):
        deadline = time.monotonic() + 5

        def until(predicate, phase):
            while not predicate():
                if time.monotonic() >= deadline:
                    self.fail(f"Files {phase} timed out: {self.status()}")
                self.test.qWait(10)

        until(condition, "transition")
        if frame:
            # The host can expose the selection before Qt lays out the footer.
            # Observe a new frame after the condition, within the same deadline.
            from PySide6.QtTest import QSignalSpy
            frames = QSignalSpy(self.window.frameSwapped)
            self.window.update()
            until(frames.count, "layout frame")
            self.assertTrue(condition(), "state changed during layout: " + self.status())
        else:
            self.test.qWait(30)

    def item(self, name):
        pending = [self.window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name and item.isVisible():
                return item
            pending.extend(item.childItems())
        self.fail(f"missing visible control: {name}: {self.status()}")

    def click(self, name):
        from PySide6.QtTest import QSignalSpy

        item = self.item(name)
        # A leaf can still share the previous Properties position while its
        # enclosing layouts are pending. Polish the whole path before mapping.
        ancestor = item
        while ancestor:
            ancestor.ensurePolished()
            ancestor = ancestor.parentItem()
        rect = item.mapRectToScene(item.boundingRect())
        point = item.mapToScene(item.boundingRect().center()).toPoint()
        target = f"{name} rect={rect.getRect()} center={point.toTuple()} {self.status()}"
        self.assertTrue(item.isVisible() and item.isEnabled() and item.contains(item.mapFromScene(point)), target)
        visible = self.window.contentItem().boundingRect()
        parent = item.parentItem()
        while parent:
            if parent.clip():
                visible = visible.intersected(parent.mapRectToScene(parent.clipRect()))
            parent = parent.parentItem()
        self.assertTrue(visible.contains(point), f"center outside clip={visible.getRect()}: {target}")
        if name in ("filesOpenWith", "filesOpen"):
            self.assertTrue(visible.contains(rect), f"footer clipped={visible.getRect()}: {target}")

        # A center inside the window need not reach this button. Send exactly
        # one mouse click; distinguish a stolen press from a rejected request.
        signals = [QSignalSpy(s) for s in (item.pressed, item.released, item.clicked, item.canceled)]
        self.test.mouseClick(self.window, self.qt.LeftButton, self.qt.NoModifier, point)
        self.assertEqual([s.count() for s in signals], [1, 1, 1, 0],
                         f"pressed/released/clicked/canceled: {target}; after: {self.status()}")

    def choose(self, shortcut=False):
        if shortcut:
            self.test.keyClick(self.window, self.qt.Key_O, self.qt.ControlModifier | self.qt.AltModifier)
        else:
            starts = []

            def record_start():
                info = self.host.openWithInfo
                if info.get("state") == "loading":
                    starts.append(info.get("path") == str(self.source))

            self.host.openWithChanged.connect(record_start)
            try:
                self.click("filesOpenWith")
            finally:
                self.host.openWithChanged.disconnect(record_start)
            self.assertEqual(starts, [True], "expected one chooser request for selection: " + self.status())
        self.wait(lambda: self.host.openWithInfo.get("state") in ("ready", "error"), frame=True)
        self.assertEqual(self.host.openWithInfo["state"], "ready")
        self.assertTrue(self.dialog.property("visible"))
        self.assertFalse(self.item("confirmButton").isEnabled())
        apps = self.host.openWithInfo["apps"]
        self.assertCountEqual([app["id"] for app in apps], [A, B])
        self.assertEqual(apps[0]["name"], apps[1]["name"])
        index = next(i for i, app in enumerate(apps) if app["id"] == B)
        self.assertEqual(self.item("filesOpenWithId" + str(index)).property("text"), B)
        self.assertEqual(self.item("filesOpenWithFile").property("text"), self.source.name)
        self.click("filesOpenWithApp" + str(index))
        self.assertEqual(self.dialog.property("selectedId"), B)
        self.wait(lambda: self.dialog.property("selectedId") == B and self.item("confirmButton").isEnabled(),
                  frame=True)
        self.assertFalse(self.received.exists())

    def assert_idle(self, *, delivered=False):
        self.wait(lambda: not self.host.busy and not self.host.openWithPending)
        # The helper can exit before the recorder starts; allow late duplicates.
        if delivered:
            self.wait(lambda: self.received.exists() and self.received.stat().st_size)
        self.test.qWait(250)
        self.assertTrue(self.prefs.read_bytes() == self.initial)
        self.assertFalse(self.defaults)
        self.assertFalse(self.warnings, "Files emitted a QML warning")
        if delivered:
            self.assertTrue(self.received.read_text() == "chosen\n", "wrong or repeated dispatch")
        else:
            self.assertFalse(self.received.exists())

    def test_same_name_app_receives_only_the_one_file_from_installed_qml(self):
        self.choose()
        self.click("confirmButton")
        self.assertFalse(self.host.confirmOpenWith(str(self.source), B))
        self.assert_idle(delivered=True)
        self.assertIn("전달", self.host.openMessage)
        self.wait(lambda: not self.dialog.property("visible"), frame=True)
        self.click("filesOpen")
        self.wait(lambda: not self.host.busy)
        self.assertTrue(self.defaults == [str(self.source)])

    def test_compact_footer_chooses_the_same_file_on_first_click(self):
        self.window.resize(320, 480)
        self.wait(lambda: self.window.width() == 320 and self.window.height() == 480
                  and self.window.property("compactHeader"), frame=True)
        self.choose()
        self.click("confirmButton")
        self.assert_idle(delivered=True)

    def test_cancel_and_escape_restore_focus_in_narrow_large_text_layout(self):
        self.window.resize(320, 720)
        self.wait(lambda: self.window.width() == 320 and self.window.height() == 720, frame=True)
        self.choose(shortcut=True)
        for name in ("cancelButton", "confirmButton"):
            control = self.item(name)
            rect = control.mapRectToScene(control.boundingRect())
            self.assertTrue(self.window.contentItem().boundingRect().contains(rect))
            self.assertGreaterEqual(control.height(), self.host.theme["target"])
        self.test.keyClick(self.window, self.qt.Key_Escape)
        self.wait(lambda: self.listing.hasActiveFocus() and not self.host.openWithInfo)
        self.assert_idle()
        self.choose()
        self.click("cancelButton")
        self.wait(lambda: self.listing.hasActiveFocus() and not self.host.openWithInfo)
        self.assert_idle()

    def test_selection_change_invalidates_even_after_selecting_original_again(self):
        self.choose()
        self.listing.setProperty("currentIndex", 1 - self.index)
        self.listing.setProperty("currentIndex", self.index)
        self.wait(lambda: not self.host.openWithInfo and not self.dialog.property("visible"))
        self.assertFalse(self.host.confirmOpenWith(str(self.source), B))
        self.assert_idle()

    def test_filter_change_invalidates_even_when_file_stays_visible(self):
        self.choose()
        self.assertTrue(self.host.filterFiles("장", False))
        self.assertFalse(self.host.confirmOpenWith(str(self.source), B))
        self.assert_idle()

    def test_new_tab_invalidates_same_path(self):
        self.choose()
        self.assertTrue(self.host.newTab())
        self.assertFalse(self.host.confirmOpenWith(str(self.source), B))
        self.assert_idle()

    def test_cancel_during_loading_cannot_restore_choice_or_dispatch(self):
        self.assertTrue(self.host.requestOpenWith(str(self.source)))
        self.assertEqual(self.host.openWithInfo.get("state"), "loading")
        self.host.cancelOpenWith()
        self.assert_idle()
        self.assertFalse(self.host.openWithInfo)
        self.assertFalse(self.host.confirmOpenWith(str(self.source), B))
        self.choose()
        self.click("cancelButton")
        self.assert_idle()

    def test_replaced_document_never_sent(self):
        self.choose()
        temp = self.source.with_suffix(".tmp")
        temp.write_bytes(GIF)
        temp.replace(self.source)
        self.click("confirmButton")
        self.assert_idle()
        self.assertIn("변경", self.host.openMessage)

    def test_removed_app_does_not_fall_back_to_default(self):
        self.choose()
        self.chosen.unlink()
        self.click("confirmButton")
        self.assert_idle()
        self.assertIn("변경", self.host.openMessage)


def run_on_private_output():
    """Keep compositor lifetime outside Qt, and never connect to a user's display."""
    with tempfile.TemporaryDirectory(prefix="mallow-output-") as temp:
        socket = "wayland-files-test"
        profile = dict(os.environ, HOME=temp, XDG_CONFIG_HOME=temp, XDG_RUNTIME_DIR=temp,
                       WAYLAND_DISPLAY=socket, QT_QPA_PLATFORM="wayland",
                       DBUS_SESSION_BUS_ADDRESS="disabled:", XDG_SESSION_TYPE="wayland")
        for key in ("WAYLAND_SOCKET", "DISPLAY"):
            profile.pop(key, None)
        server = subprocess.Popen([WAYLAND, "--backend", "headless", "--no-autostart",
                                   "--socket", socket, "--exit-after", "75"], env=profile,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 5
            while not (Path(temp) / socket).is_socket():
                if server.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError("private Wayland output did not start")
                time.sleep(.02)
            # Invoke unittest directly to avoid starting a second compositor.
            command = [sys.executable, "-B", "-c", "import unittest; unittest.main('test_files_other_app_qt')"]
            return subprocess.run([*command, *sys.argv[1:]], cwd=ROOT / "tests",
                                  env=profile, timeout=65).returncode
        finally:
            server.terminate()
            server.wait(timeout=5)


if __name__ == "__main__":
    os.environ["QT_QUICK_BACKEND"] = "software"
    if WAYLAND:
        raise SystemExit(run_on_private_output())
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    unittest.main()
