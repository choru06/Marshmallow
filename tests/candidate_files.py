# SPDX-License-Identifier: MIT
"""Installed Files, on the current candidate login. Never start a second session."""
import base64
import os
from pathlib import Path
import subprocess
import sys
import time

DEFAULT = "org.example.MallowCandidateDefault.desktop"
OTHER = "org.example.MallowCandidateOther.desktop"
PREFERENCES = f"# preserve across rollback\n[Default Applications]\nimage/gif={DEFAULT};\n".encode()
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")
# The disposable receiving apps record a result, not the file name or content.
RECORDER = """from pathlib import Path
import sys
home = Path(__file__).parent
chosen = sys.argv[1:] == ["chosen", str(home / "documents/한 장.gif")]
ordinary = sys.argv[1:] == ["default", str(home / "documents/한 장.gif")]
with (home / "candidate-file-events").open("a") as stream:
    print("chosen" if chosen else "default" if ordinary else "wrong", file=stream)
"""
READ_DEFAULT = """from gi.repository import Gio
app = Gio.AppInfo.get_default_for_type("image/gif", False)
raise SystemExit(0 if app and app.get_id() == %r else 1)
""" % DEFAULT


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def checked_command(args, label):
    try:
        result = subprocess.run(args, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise AssertionError(label) from None
    check(result.returncode == 0, label)


def prepare(home: Path, bundle: Path):
    """Seed only the disposable installation. Fail on pre-existing fixture files."""
    apps, config, docs = home / "data/applications", home / "profile/config", home / "documents"
    for path in (apps, config, docs, home / "share"):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    (home / "share/mime").symlink_to("/usr/share/mime", target_is_directory=True)
    recorder = home / "candidate-receiver.py"
    check(not any(c.isspace() for c in str(recorder)), "unexpected fixture directory")
    for path, content in ((docs / "한 장.gif", GIF), (home / "candidate-file-events", b""),
                          (recorder, RECORDER.encode()), (config / "mimeapps.list", PREFERENCES)):
        with path.open("xb") as stream:
            stream.write(content)
    for app_id, mode in ((DEFAULT, "default"), (OTHER, "chosen")):
        with (apps / app_id).open("x", encoding="utf-8") as stream:
            stream.write("[Desktop Entry]\nType=Application\nName=Candidate Viewer\n"
                         f"Exec=/usr/bin/python3 -B {recorder} {mode} %f\nMimeType=image/gif;\n")
    checked_command(["/usr/bin/update-desktop-database", apps], "fixture MIME cache")


def check_default(home):
    check((home / "profile/config/mimeapps.list").read_bytes() == PREFERENCES, "preference changed")
    # New process: do not trust the chooser, cached metadata or dispatch success.
    checked_command(["/usr/bin/python3", "-B", "-c", READ_DEFAULT], "GIO default changed")


def run(home: Path, bundle: Path):
    """Called once per login in a fresh interpreter with the generated environment."""
    check(Path.home() == home and Path(os.environ["XDG_DATA_HOME"]) == home / "data"
          and Path(os.environ["XDG_CONFIG_HOME"]) == home / "profile/config"
          and os.environ["WAYLAND_DISPLAY"] == "wayland-dock", "wrong candidate profile")
    sys.path.insert(0, str(bundle))
    from apps.native import host
    from apps.native.files_open_with import daemon_path
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    check(host.ROOT == bundle and daemon_path() == str(bundle / "companion-shell/bin/marshmallow-daemon"),
          "not using installed Files and daemon")
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication([])
    check(app.platformName() == "wayland", "not a Wayland client")
    check_default(home)
    source = home / "documents/한 장.gif"
    events = home / "candidate-file-events"
    prior = events.read_bytes()
    check(prior in (b"", b"chosen\ndefault\n"), "unexpected previous handoff")
    model = host.make_host("files", files_home=source.parent, reduced_motion=True)
    engine, url = host.create_engine("files", model)
    try:
        engine.load(url)
        check(engine.rootObjects(), "installed Files did not load")
        window = engine.rootObjects()[0]
        window.resize(840, 760)
        check(QTest.qWaitForWindowExposed(window, 5000), "installed Files not exposed")
        exercise(window, model, source, events, prior, Qt, QTest)
        check_default(home)
        window.close()
    finally:
        host.dispose_native_host(model, engine)


def exercise(window, model, source, events, prior, qt, test):
    """Exercise actual QML controls and the unmodified QDesktopServices route."""
    def wait(predicate, label):
        deadline = time.monotonic() + 5
        while not predicate():
            check(time.monotonic() < deadline, label)
            test.qWait(10)
        test.qWait(40)

    def click(name):
        items = [window.contentItem()]
        while items:
            item = items.pop()
            if item.objectName() == name and item.isVisible() and item.isEnabled():
                point = item.mapToScene(item.boundingRect().center()).toPoint()
                check(window.contentItem().boundingRect().contains(point), "Files control clipped")
                test.mouseClick(window, qt.LeftButton, qt.NoModifier, point)
                test.qWait(30)
                return
            items.extend(item.childItems())
        raise AssertionError("missing Files control")

    wait(lambda: not model.busy and model.visibleRowIndex(str(source)) >= 0, "document unavailable")
    click("fileEntry" + str(model.visibleRowIndex(str(source))))
    wait(lambda: window.property("selectedPath") == str(source), "wrong document selected")
    click("filesOpenWith")
    wait(lambda: model.openWithInfo.get("state") == "ready", "chooser not ready")
    entries = model.openWithInfo["apps"]
    ids = [app["id"] for app in entries]
    check(DEFAULT in ids and OTHER in ids, "missing recipients")
    check(entries[ids.index(DEFAULT)]["name"] == entries[ids.index(OTHER)]["name"], "labels differ")
    click("filesOpenWithApp" + str(ids.index(OTHER)))
    check(events.read_bytes() == prior, "premature handoff")
    click("confirmButton")
    chosen = prior + b"chosen\n"
    wait(lambda: not model.busy and not model.openWithPending and events.read_bytes() == chosen,
         "wrong chosen-app receipt")
    check_default(events.parent)
    # No hook, no independent gio open: ordinary Open must come from Files itself.
    click("filesOpen")
    expected = chosen + b"default\n"
    wait(lambda: not model.busy and events.read_bytes() == expected, "wrong default receipt")
    test.qWait(250)
    check(events.read_bytes() == expected and source.read_bytes() == GIF, "handoff or document changed")
