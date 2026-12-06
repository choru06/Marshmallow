#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run ScreenShell's actual dispatch and completion code against shared state.

The fixture structurally extracts the production action functions, BridgeProcess
block, device-state connection, page subscription and destruction handler. It
loads unchanged DeviceState.qml, BridgeProcess.qml and ActionQueue.js. Only Quickshell's process
transport and unused screen UI are substituted; this does not test Wayland layers.
"""
import copy
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import (QObject, SIGNAL, QMetaObject, Q_ARG, Q_RETURN_ARG, QUrl,
                           QEvent, QCoreApplication, qInstallMessageHandler)
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest


ROOT = Path(__file__).resolve().parents[1]
APP = QGuiApplication.instance() or QGuiApplication([])
FULL = {"wifi": {"enabled": True, "name": "Example network"}, "dnd": {"enabled": False},
        "bluetooth": {"enabled": True}, "notifier": "Plasma", "brightness": 42,
        "sound": {"value": 38, "muted": False}}


def value(obj, name):
    result = obj.property(name)
    return result.toVariant() if hasattr(result, "toVariant") else result


def call(obj, method, *args):
    result = QMetaObject.invokeMethod(obj, method, Q_RETURN_ARG("QVariant"),
                                     *[Q_ARG("QVariant", arg) for arg in args])
    return result.toVariant() if hasattr(result, "toVariant") else result


def block(source, pattern):
    """Extract a balanced source block, ignoring quoted strings and comments."""
    matches = list(re.finditer(pattern, source, re.MULTILINE))
    if len(matches) != 1:
        raise AssertionError(f"Expected one production block: {pattern}")
    start = matches[0].start()
    opening = source.index("{", matches[0].start())
    depth = 0
    quote = None
    comment = None
    index = opening
    while index < len(source):
        char = source[index]
        pair = source[index:index + 2]
        if comment == "line":
            if char == "\n":
                comment = None
        elif comment == "block":
            if pair == "*/":
                comment = None
                index += 1
        elif quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = None
        elif pair in ("//", "/*"):
            comment = "line" if pair == "//" else "block"
            index += 1
        elif char in ("'", '"', "`"):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
        index += 1
    raise AssertionError(f"Unclosed production block: {pattern}")


def screen_fixture(source):
    imports = []
    for module, alias in (("ActionQueue", "ActionQueue"), ("FavoriteFolderLogic", "Folders")):
        matches = re.findall(r'^import "' + module + r'\.js" as ' + alias + '
    parts = [block(source, r"^    function " + name + r"\([^\n]*\) \{")
             for name in ("nativeAudio", "startNativeAudio", "nativeRadio", "deviceActionBlocked", "finishNativeRadio", "joinSecureWifi", "finishSecureWifiJoin", "runAction", "startAction", "nextAction", "cancelFilePlace", "hasFavoriteFolder", "openFilePlace", "discardPendingMicLevels")]
    parts.extend([
        block(source, r"^    BridgeProcess \{\n        id: action\b"),
        block(source, r"^    BridgeProcess \{\n        id: filePlaceRequest\b"),
        block(source, r"^    Timer \{\n        id: audioConfirm\b"),
        block(source, r"^    Connections \{\n        target: scene\.deviceState\b"),
        block(source, r"^    Connections \{\n        target: scene\.standaloneMonitor \? scene\.taskMonitor : null"),
        block(source, r"^    onPageChanged: \{"),
        block(source, r"^    onVolumeTargetChanged: \{"),
        block(source, r"^    Component\.onDestruction: \{"),
    ])
    declarations = []
    for name in ("deviceVerbs", "actionQueue", "volumeTarget", "device", "actionMessage", "pendingSettingTarget",
                 "wallpaperPicking", "wallpaperPickerMessage", "filePlacePending",
                 "filePlaceFavorite", "filePlaceMessage", "filePlaceBusy", "wifiSecureJoinReady",
                 "microphoneSelectionBusy", "microphoneTarget", "wifiDisconnecting"):
        # Preserve continuation lines of the production binding (e.g. volumeTarget).
        # Do not silently truncate a multiline expression to a different value.
        matches = re.findall(r"^    (?:readonly )?property [^\n]*\b" + name
                             + r": [^\n]+(?:\n {8,}[^\n]+)*", source, re.MULTILINE)
        if len(matches) != 1:
            raise AssertionError(f"Expected one production property: {name}")
        declarations.extend(matches)
    for name in ("wifiSecureJoinFinished", "wifiOpenJoinFinished", "btPairingReplied"):
        signals = re.findall(r"^    signal " + name + r"\([^\n]+", source, re.MULTILINE)
        if len(signals) != 1:
            raise AssertionError(f"Expected the production {name} signal")
        declarations.extend(signals)
    for name in ("onMicrophoneTargetChanged", "onMicrophoneSelectionBusyChanged"):
        matches = re.findall(r"^    " + name + r": [^\n]+", source, re.MULTILINE)
        if len(matches) != 1:
            raise AssertionError(f"Expected the production {name} handler")
        declarations.extend(matches)
    return "\n".join(imports) + "\n" + """import QtQuick
import Quickshell
Scope {
    id: scene
    required property var deviceState
    property string helper: "/fixture/bridge.py"
    property string page: ""
    property string displayedPage: ""
    // Unused UI dependencies referenced by the extracted lifecycle handlers.
    property QtObject theme: QtObject {
        property bool settingsLoaded: true
        property var favoriteFolders: []
        function dismissNotice() {}
    }
    property bool capabilitiesComplete: true
    property var sheetOwner: null
    property var progressMedia: null
    property bool standaloneMode: false
    property bool standaloneMonitor: false
    property var taskMonitor: null
    property var sessionActions: []
    property var sessionExtras: null
    property var lockRouter: null
    property var audioState: null
    readonly property var liveVolume: audioState && audioState.ready === true && audioState.percent >= 0 ? audioState : null
    property bool countedFocus: false
    property int sessionExtrasRequest: 0
    property QtObject shellFocus: QtObject { property int count: 0 }
    property int windowRefreshes: 0
    property var notices: []
    property QtObject actionBridge: action
    function probeCapabilities() {}
    function refreshWindows() { windowRefreshes++; }
    function showNotice(text) { notices = notices.concat([text]); }
    function closeSheet() { page = ""; return true; }
    Timer { id: closeRefresh; interval: 450; onTriggered: scene.refreshWindows() }
""" + "\n".join(declarations + parts) + "\n}\n"


class ScreenActionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="mm-screen-actions-")
        self.addCleanup(temporary.cleanup)
        # One level down: StandaloneWindowMonitor imports "../SystemMetricFeed.js",
        # as it does from companion-shell/standalone/.
        work = Path(temporary.name) / "shell"
        work.mkdir()
        quickshell = work / "Quickshell"
        io = quickshell / "Io"
        io.mkdir(parents=True)
        (quickshell / "qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\nScope 1.0 Scope.qml\n")
        (quickshell / "Quickshell.qml").write_text(
            'pragma Singleton\nimport QtQml\nQtObject { property var screens: []; function env(key) { return key === "MARSHMALLOW_COMPOSITOR" ? "hyprland" : ""; } function shellPath(path) { return "/fixture/" + path; } }\n')
        (quickshell / "Scope.qml").write_text(
            'import QtQml\nQtObject { default property list<QtObject> data }\n')
        (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nStdioCollector 1.0 StdioCollector.qml\nSplitParser 1.0 SplitParser.qml\n")
        (io / "SplitParser.qml").write_text("import QtQml\nQtObject { signal read(string line) }\n")
        (io / "StdioCollector.qml").write_text(
            'import QtQml\nQtObject { property string text: ""; signal streamFinished() }\n')
        (io / "Process.qml").write_text("""import QtQml
QtObject {
    property var command: []
    property var environment: ({})
    property bool running: false
    property bool stdinEnabled: false
    property QtObject stdout
    property var writes: []
    function write(line) { writes = writes.concat([line]); }
    property int starts: 0
    property var commands: []
    signal exited(int code, int status)
    onRunningChanged: if (running) {
        starts++;
        commands = commands.concat([command.slice()]);
    }
    function output(payload) { stdout.text = payload; stdout.streamFinished(); }
    function finish(code, status) { running = false; exited(code, status); }
    function complete(payload, code, status) { output(payload); finish(code, status); }
    function signal(number) { finish(128 + number, 1); }
}
""")
        for name in ("DeviceState.qml", "BridgeProcess.qml", "ActionQueue.js", "FavoriteFolderLogic.js"):
            shutil.copy2(ROOT / "companion-shell" / name, work / name)
        for name in ("StandaloneWindowMonitor.qml", "StandaloneLogic.js",
                     "WorkspacePresetState.qml", "WorkspacePresetLogic.js"):
            shutil.copy2(ROOT / "companion-shell/standalone" / name, work / name)
        for folder in (work, work.parent):
            shutil.copy2(ROOT / "companion-shell/SystemMetricFeed.js", folder / "SystemMetricFeed.js")
        source = (ROOT / "companion-shell/ScreenShell.qml").read_text(encoding="utf-8")
        (work / "ActionScreen.qml").write_text(screen_fixture(source), encoding="utf-8")
        (work / "Harness.qml").write_text("""import QtQml
QtObject {
    id: harness
    property QtObject monitor: StandaloneWindowMonitor {}
    property QtObject audio: QtObject {
        property bool ready: true
        property bool sinkReady: true
        property bool sourceReady: true
        property var sink: null
        property var source: null
        property bool sourceSelectionBusy: false
        property int micPercent: 45
        property int percent: 30
        property int defaultSink: 1
        property bool muted: false
        property int writes: 0
        property bool acceptWrite: true
        function requestSound(verb,arg) {
            writes++;
            const level=Number(arg);
            if (acceptWrite) percent=level;
            return {id:1,level:level,muted:muted};
        }
        function soundObservation(expected) { return {matches:percent===expected.level,value:{sound:{value:percent,muted:muted}}}; }
    }
    property QtObject shared: DeviceState { eventFields: harness.monitor.deviceFields }
    property QtObject first: ActionScreen { deviceState: harness.shared; taskMonitor: harness.monitor }
    property QtObject second: ActionScreen { deviceState: harness.shared; taskMonitor: harness.monitor }
}
""", encoding="utf-8")
        self.warnings = []
        previous = qInstallMessageHandler(lambda kind, context, message: self.warnings.append(message))
        self.addCleanup(lambda: qInstallMessageHandler(previous))
        self.engine = QQmlEngine()
        self.engine.addImportPath(str(work))
        self.component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(work / "Harness.qml")))
        self.assertEqual(self.component.status(), QQmlComponent.Ready,
                         "\n".join(error.toString() for error in self.component.errors()))
        self.harness = self.component.create()
        self.assertIsNotNone(self.harness)
        self.state = self.harness.property("shared")
        self.monitor = self.harness.property("monitor")
        self.audio = self.harness.property("audio")
        self.daemon = self.monitor.findChild(QObject, "standaloneDaemon")
        self.a = self.harness.property("first")
        self.b = self.harness.property("second")
        self.action_a = self.a.property("actionBridge")
        self.action_b = self.b.property("actionBridge")
        self.worker_a = self.action_a.findChild(QObject, "bridgeWorker")
        self.worker_b = self.action_b.findChild(QObject, "bridgeWorker")
        self.reader_transport = self.state.findChild(QObject, "deviceReader")
        reader = self.reader_transport.findChild(QObject, "bridgeWorker")
        QTest.qWait(10)
        self.assertTrue(reader.property("running"), "\n".join(self.warnings))
        self.assertEqual(value(reader, "environment"), {})
        self.complete(reader, {"ok": True, "value": FULL})
        self.assertFalse(self.state.property("mutationBusy"))

    def tearDown(self):
        # Destroy screens first, while their shared service still exists.
        for screen in (self.a, self.b):
            if screen is not None:
                screen.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.harness.deleteLater()
        self.component.deleteLater()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.warnings, [], "QML emitted warnings")

    def complete(self, worker, result, code=0, status=0):
        call(worker, "complete", json.dumps(result), code, status)
        QTest.qWait(10)

    def command(self, worker):
        return value(worker, "command")[2:]

    def enable_native_radios(self):
        for screen in (self.a,self.b):
            screen.setProperty("standaloneMode",True)
            screen.setProperty("standaloneMonitor",True)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":True,
            "value":{"wifi":{"enabled":True,"name":"Example network"},"radioControl":True,"radioSetting":True}}))
        QTest.qWait(10)

    def reply_radio(self,ok,error="",enabled=False):
        request = json.loads(value(self.daemon,"writes")[-1])
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
             "requestId":request["requestId"],"ok":ok,"error":error,
             "value":{"wifi":{"enabled":enabled,"name":""},"radioControl":True,"radioSetting":enabled}}))
        QTest.qWait(10)

    def test_power_profile_refuses_busy_output_and_revoked_capability(self):
        self.enable_native_radios()
        call(self.monitor, "accept", json.dumps({"version":1,"kind":"device","service":"power-profiles","ok":True,
            "value":{"powerProfile":"balanced","powerProfiles":["power-saver","balanced"],"profileControl":True}}))
        QTest.qWait(10)
        self.assertTrue(call(self.a, "runAction", "power-profile", "power-saver"))
        self.assertFalse(call(self.b, "runAction", "power-profile", "power-saver"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        req = json.loads(value(self.daemon, "writes")[-1])
        call(self.monitor, "accept", json.dumps({"version":1,"kind":"device-action","service":"power-profiles",
            "requestId":req["requestId"],"ok":True,"error":"",
            "value":{"powerProfile":"power-saver","powerProfiles":["power-saver","balanced"],"profileControl":True}}))
        QTest.qWait(10)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(self.state.property("powerProfileMessage"), "전원 모드를 변경했습니다.")
        self.assertEqual(value(self.b, "actionQueue"), [])
        call(self.monitor, "accept", json.dumps({"version":1,"kind":"device","service":"power-profiles","ok":False,"value":None}))
        QTest.qWait(10)
        self.assertFalse(call(self.b, "runAction", "power-profile", "balanced"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertIn("사용할 수 없습니다", self.state.property("powerProfileMessage"))

    def test_plasma_session_actions_are_never_queued_behind_device_work(self):
        call(self.a, "runAction", "brightness", "80")
        call(self.b, "runAction", "volume", "65")
        for kind in ("lock", "logout", "reboot", "shutdown"):
            with self.subTest(kind=kind):
                # Both the owner of the busy helper and another output with
                # a queued write must reject the request without replay.
                self.assertFalse(call(self.a, "runAction", "session", kind))
                self.assertFalse(call(self.b, "runAction", "session", kind))
                self.assertIn("앞선 작업", self.a.property("actionMessage"))
                self.assertIn("앞선 작업", self.b.property("actionMessage"))
                self.assertEqual(value(self.a, "actionQueue"), [])
                self.assertEqual(value(self.b, "actionQueue"), [["volume", "65"]])
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["volume", "65"])
        changed["sound"]["value"] = 65
        self.complete(self.worker_b, {"ok": True, "value": changed})
        QTest.qWait(10)
        self.assertEqual(self.worker_a.property("starts"), 1)
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(call(self.b, "runAction", "session", "lock"))
        self.assertEqual(self.command(self.worker_b), ["session", "lock"])
        self.assertEqual(self.worker_b.property("starts"), 2)

    def test_plasma_idle_output_rejects_session_while_other_output_mutates(self):
        call(self.a, "runAction", "brightness", "80")
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertFalse(call(self.b, "runAction", "session", "logout"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertEqual(self.worker_b.property("starts"), 0)
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.worker_b.property("starts"), 0)

    def test_standalone_session_actions_are_capability_gated_and_never_queued(self):
        self.a.setProperty("standaloneMode",True)
        self.a.setProperty("sessionActions",["lock","suspend"])
        call(self.a,"runAction","session","shutdown")
        self.assertEqual(self.worker_a.property("starts"),0)
        call(self.a,"runAction","brightness","80")
        self.assertFalse(call(self.a,"runAction","session","suspend"))
        self.assertEqual(value(self.a,"actionQueue"),[])
        self.complete(self.worker_a,{"ok":True,"value":{**FULL,"brightness":80}})
        self.assertTrue(call(self.a,"runAction","session","suspend"))
        self.assertEqual(self.command(self.worker_a),["session","suspend"])

    def test_native_lock_router_takes_lock_and_suspend_without_bridge(self):
        router = QQmlComponent(self.engine)
        router.setData(b"""import QtQml
QtObject {
    property bool nativeOn: true
    property var requests: []
    function handles(kind) { return nativeOn && (kind === "lock" || kind === "suspend"); }
    function request(kind) { requests = requests.concat([kind]); return true; }
}""", self.component.url().resolved(QUrl("RouterDouble.qml")))
        double = router.create()
        self.router_double = double
        self.a.setProperty("standaloneMode", True)
        self.a.setProperty("sessionActions", ["lock", "suspend", "logout"])
        self.a.setProperty("lockRouter", double)
        self.assertTrue(call(self.a, "runAction", "session", "lock"))
        self.assertTrue(call(self.a, "runAction", "session", "suspend"))
        self.assertEqual(value(double, "requests"), ["lock", "suspend"])
        self.assertEqual(self.worker_a.property("starts"), 0)
        # Logout and a swaylock provider keep the unchanged bridge path.
        double.setProperty("nativeOn", False)
        self.assertTrue(call(self.a, "runAction", "session", "lock"))
        self.assertEqual(self.command(self.worker_a), ["session", "lock"])

    def test_workspace_focus_routes_to_native_monitor_only(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,"windows":[],"outputs":["DP-1"],
                  "capabilities":["window-list","workspace-list","workspace-focus"],
                  "workspaces":[{"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        call(self.monitor,"accept",json.dumps(snapshot))
        self.assertFalse(call(self.a,"runAction","focus-workspace","hyprland:3"))
        self.assertTrue(call(self.a,"runAction","focus-workspace","hyprland:2"))
        self.assertFalse(call(self.b,"runAction","focus-workspace","hyprland:2"))
        req=json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(req["workspaceRef"],"hyprland:2")
        self.assertEqual(req["targets"],[])
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(self.worker_b.property("starts"),0)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"action","backend":"hyprland","sessionEpoch":1,
             "requestId":req["requestId"],"ok":True,"completed":1}))
        self.assertEqual(len(value(self.a,"notices")),1)

    def test_workspace_moves_route_to_native_monitor_only(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,
                  "windows":[{"id":"0xabc","appId":"firefox","output":"DP-1","active":True,"workspace":2}],
                  "outputs":["DP-1"],"capabilities":["window-list","window-move-workspace"]}
        call(self.monitor,"accept",json.dumps(snapshot))
        for bad in ({"id":"0xabc","workspace":2},{"id":"0xabc","workspace":"3"},{"id":"0xabc"},None):
            self.assertFalse(call(self.a,"runAction","move-workspace",bad))
        self.assertEqual(value(self.daemon,"writes"),[])
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertTrue(call(self.a,"runAction","move-workspace",{"id":"0xabc","workspace":3}))
        req=json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(req["verb"],"move-workspace")
        self.assertEqual(req["workspace"],3)
        self.assertEqual(req["sessionEpoch"],1)
        self.assertFalse(call(self.b,"runAction","move-workspace",{"id":"0xabc","workspace":4}))
        self.assertEqual(len(value(self.daemon,"writes")),1)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"action","backend":"hyprland",
            "sessionEpoch":1,"requestId":req["requestId"],"ok":True,"completed":1}))
        self.assertEqual(len(value(self.a,"notices")),1)
        self.assertEqual(value(self.b,"notices"),[])
        self.assertFalse(self.monitor.property("actionBusy"))
        self.a.setProperty("standaloneMode",False)
        self.assertFalse(call(self.a,"runAction","move-workspace",{"id":"0xabc","workspace":4}))
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(len(value(self.daemon,"writes")),1)

    def test_native_volume_holds_lease_until_observed_without_cli(self):
        self.enable_native_radios()
        self.a.setProperty("audioState",self.audio)
        self.b.setProperty("audioState",self.audio)
        call(self.a,"runAction","volume","70")
        self.assertEqual(self.audio.property("writes"),1)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"),0)
        call(self.b,"runAction","brightness","50")
        self.assertEqual(self.worker_b.property("starts"),0)
        QTest.qWait(220)
        self.assertEqual(self.command(self.worker_b),["brightness","50"])
        self.assertEqual(value(self.state,"value")["sound"]["value"],70)
        self.assertEqual(self.worker_a.property("starts"),0)

    def test_output_change_discards_only_queued_absolute_volume(self):
        self.enable_native_radios()
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        call(self.a, "runAction", "brightness", "80")
        self.assertTrue(self.state.property("mutationBusy"))
        call(self.b, "runAction", "volume", "65")
        call(self.b, "runAction", "brightness", "50")
        self.assertEqual(value(self.b, "actionQueue"), [["volume", "65"], ["brightness", "50"]])
        self.audio.setProperty("defaultSink", 2)
        self.assertEqual(value(self.b, "actionQueue"), [["brightness", "50"]])
        self.complete(self.worker_a, {"ok": True, "value": {**FULL, "brightness": 80}})
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertEqual(self.audio.property("writes"), 0)
        self.complete(self.worker_b, {"ok": True, "value": {**FULL, "brightness": 50}})
        call(self.b, "runAction", "volume", "25")
        self.assertEqual(self.audio.property("writes"), 1)

    def test_replaced_sink_with_same_id_discards_only_old_volume_request(self):
        self.enable_native_radios()
        first_sink, second_sink = QObject(self.audio), QObject(self.audio)
        first_sink.setProperty("id", 1)
        second_sink.setProperty("id", 1)
        self.audio.setProperty("sink", first_sink)
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        call(self.a, "runAction", "brightness", "80")
        call(self.b, "runAction", "volume", "65")
        call(self.b, "runAction", "brightness", "50")
        self.assertEqual(value(self.b, "actionQueue"), [["volume", "65"], ["brightness", "50"]])
        self.audio.setProperty("sink", second_sink)
        self.assertEqual(self.audio.property("defaultSink"), 1)
        self.assertEqual(value(self.b, "actionQueue"), [["brightness", "50"]])
        self.complete(self.worker_a, {"ok": True, "value": {**FULL, "brightness": 80}})
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertEqual(self.audio.property("writes"), 0)

    def test_paired_device_list_reuses_live_record(self):
        self.enable_native_radios()
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"bluetooth","ok":True,
            "value":{"bluetooth":{"enabled":True},"btDevices":[{"address":"00:11:22:33:44:55","name":"Speaker","connected":True}],"radioControl":True}}))
        call(self.a,"runAction","bt-list","")
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(value(self.state,"displayValue")["btDevices"][0]["name"],"Speaker")

    def test_native_radio_serializes_other_screen_and_never_spawns_cli(self):
        self.enable_native_radios()
        call(self.a,"runAction","wifi","off")
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"),0)
        call(self.b,"runAction","volume","65")
        QTest.qWait(10)
        self.assertEqual(value(self.b,"actionQueue"),[["volume","65"]])
        self.assertEqual(self.worker_b.property("starts"),0)
        self.reply_radio(True)
        self.assertFalse(self.monitor.property("radioBusy"))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.command(self.worker_b),["volume","65"])
        self.assertFalse(value(self.state,"displayValue")["wifi"]["enabled"])
        self.assertEqual(self.worker_a.property("starts"),0)

    def test_rejected_native_radio_does_not_fall_back_to_cli(self):
        self.enable_native_radios()
        call(self.a,"runAction","wifi","off")
        self.reply_radio(False,"rejected",True)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(len(value(self.daemon,"writes")),1)
        self.assertIn("권한",self.a.property("actionMessage"))
        self.assertTrue(value(self.state,"displayValue")["wifi"]["enabled"])

    def test_secured_wifi_join_is_never_queued_and_reports_to_its_screen(self):
        secret = "correct horse 7"
        network = {"name": "Home", "bssid": "AA:BB:CC:DD:EE:0F"}
        finished = []
        QObject.connect(self.a, SIGNAL("wifiSecureJoinFinished(bool,QString,QString)"),
                        lambda ok, error, message: finished.append((ok, error, message)))
        self.enable_native_radios()
        self.assertFalse(self.a.property("wifiSecureJoinReady"), "the daemon has not offered joins")
        self.assertFalse(call(self.a, "joinSecureWifi", network, secret))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":True,
            "value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True}}))
        QTest.qWait(10)
        self.assertTrue(self.a.property("wifiSecureJoinReady"))
        call(self.b,"runAction","volume","65")
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertFalse(call(self.a, "joinSecureWifi", network, secret), "a busy shell refuses instead of queueing")
        self.assertEqual(value(self.a, "actionQueue"), [])
        self.complete(self.worker_b, {"ok": True, "value": {"sound": {"value": 65, "muted": False}}})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(call(self.a, "joinSecureWifi", network, secret))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"), 0, "no helper process sees the password")
        call(self.b,"runAction","wifi","off")
        self.assertNotIn(secret, json.dumps(value(self.b, "actionQueue")))
        request = json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(request["setting"]["password"], secret)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
             "requestId":request["requestId"],"ok":False,"error":"wrong-password",
             "value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True}}))
        QTest.qWait(10)
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0][:2], (False, "wrong-password"))
        self.assertNotIn(secret, json.dumps(finished))
        self.assertEqual(self.a.property("actionMessage"), "", "the form shows its own message")
        self.assertEqual(len([w for w in value(self.daemon,"writes") if "wifi-join-secure" in w]), 1, "no automatic retry")

    def test_queued_volume_keeps_priority_over_later_close(self):
        call(self.a, "runAction", "brightness", "80")
        call(self.b, "runAction", "volume", "65")
        call(self.b, "runAction", "close", "123")
        QTest.qWait(10)
        self.assertEqual(self.worker_a.property("starts"), 1)
        self.assertEqual(self.worker_b.property("starts"), 0)
        self.assertEqual(value(self.b, "actionQueue"), [["volume", "65"], ["close", "123"]])
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["volume", "65"])
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_b.property("starts"), 1)
        changed["sound"]["value"] = 65
        self.complete(self.worker_b, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["close", "123"])
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_b.property("starts"), 2)
        self.complete(self.worker_b, {"ok": True})
        # Closing a window schedules a refresh rather than a capture notice.
        QTest.qWait(500)
        self.assertEqual(value(self.b, "windowRefreshes"), 1)
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertEqual(value(self.state, "value"), changed)

    def test_shared_busy_coalesces_only_consecutive_absolute_levels(self):
        call(self.a, "runAction", "brightness", "80")
        for volume in ("10", "20", "35"):
            call(self.b, "runAction", "volume", volume)
        call(self.b, "runAction", "close", "123")
        for volume in ("45", "60"):
            call(self.b, "runAction", "volume", volume)
        QTest.qWait(10)
        # The other output owns the mutation lease: coalescing must work while
        # this output has not started a helper, without crossing a user action.
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_b.property("starts"), 0)
        self.assertEqual(value(self.b, "actionQueue"),
                         [["volume", "35"], ["close", "123"], ["volume", "60"]])

        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["volume", "35"])
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(value(self.b, "actionQueue"), [["close", "123"], ["volume", "60"]])
        changed["sound"]["value"] = 35
        self.complete(self.worker_b, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["close", "123"])
        self.assertFalse(self.state.property("mutationBusy"))
        self.complete(self.worker_b, {"ok": True})
        self.assertEqual(self.command(self.worker_b), ["volume", "60"])
        self.assertTrue(self.state.property("mutationBusy"))
        changed["sound"]["value"] = 60
        self.complete(self.worker_b, {"ok": True, "value": changed})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertEqual(self.worker_b.property("starts"), 3)
        self.assertEqual(value(self.state, "value"), changed)

    def test_full_queue_keeps_lease_and_allows_latest_level_to_replace_tail(self):
        call(self.a, "runAction", "brightness", "80")
        for _ in range(7):
            call(self.b, "runAction", "sound", "toggle")
        call(self.b, "runAction", "volume", "30")
        call(self.b, "runAction", "volume", "65")
        queued = [["sound", "toggle"]] * 7 + [["volume", "65"]]
        self.assertEqual(value(self.b, "actionQueue"), queued)
        token = self.state.property("mutationToken")
        call(self.b, "runAction", "close", "123")
        QTest.qWait(10)
        self.assertEqual(value(self.b, "actionQueue"), queued)
        self.assertIn("앞선 작업", self.b.property("actionMessage"))
        self.assertEqual(self.worker_b.property("starts"), 0)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.state.property("mutationToken"), token)
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["sound", "toggle"])
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertEqual(value(self.b, "actionQueue"), queued[1:])

    def test_stdout_alone_does_not_release_the_write_or_start_the_next_screen(self):
        call(self.a, "runAction", "volume", "72")
        call(self.b, "runAction", "brightness", "50")
        token = self.state.property("mutationToken")
        newer = copy.deepcopy(FULL)
        newer["sound"]["value"] = 72
        call(self.worker_a, "output", json.dumps({"ok": True, "value": newer}))
        QTest.qWait(10)
        self.assertEqual(self.state.property("mutationToken"), token)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(value(self.state, "value"), FULL)
        self.assertEqual(self.worker_b.property("starts"), 0)
        call(self.worker_a, "finish", 0, 0)
        QTest.qWait(10)
        self.assertEqual(value(self.state, "value"), newer)
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertGreater(self.state.property("mutationToken"), token)

    def test_failure_clears_its_queue_and_releases_other_screen(self):
        call(self.a, "runAction", "volume", "72")
        call(self.a, "runAction", "close", "123")
        call(self.b, "runAction", "brightness", "50")
        self.complete(self.worker_a, {"ok": False, "message": "Device unavailable"}, code=1)
        self.assertEqual(value(self.a, "actionQueue"), [])
        self.assertEqual(self.a.property("actionMessage"), "Device unavailable")
        self.assertEqual(self.worker_a.property("starts"), 1)
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertEqual(value(self.state, "value"), FULL)
        recovered = copy.deepcopy(FULL)
        recovered["brightness"] = 50
        self.complete(self.worker_b, {"ok": True, "value": recovered})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(self.state.property("stale"))

    def test_file_place_request_cancels_when_leaving_page(self):
        self.a.setProperty("page", "apps")
        self.assertTrue(call(self.a, "openFilePlace", "downloads"))
        request = self.a.findChild(QObject, "filePlaceRequest")
        worker = request.findChild(QObject, "bridgeWorker")
        self.assertEqual(value(worker, "command")[-2:], ["file-place", "downloads"])
        self.assertTrue(self.a.property("filePlacePending"))
        self.assertFalse(call(self.a, "openFilePlace", "documents"))
        self.a.setProperty("page", "controls")
        self.assertFalse(self.a.property("filePlacePending"))
        self.assertEqual(self.a.property("filePlaceMessage"), "")
        self.a.setProperty("page", "apps")
        self.complete(worker, {"ok": False, "message": "late"})
        self.assertEqual(self.a.property("filePlaceMessage"), "")
        self.assertFalse(self.a.property("filePlaceBusy"))
        self.assertTrue(call(self.a, "openFilePlace", "documents"))
        self.complete(worker, {"ok": False, "message": "missing"})
        self.assertTrue(self.a.property("filePlaceMessage"))
        self.assertEqual(self.a.property("page"), "apps")

    def test_literal_folder_uses_existing_cancelable_navigation_request(self):
        self.a.setProperty("page", "apps")
        self.assertTrue(call(self.a, "openFilePlace", "folder:~/Work/Case #1"))
        request = self.a.findChild(QObject, "filePlaceRequest")
        worker = request.findChild(QObject, "bridgeWorker")
        self.assertEqual(value(worker, "command")[-2:], ["file-folder", "~/Work/Case #1"])
        self.assertFalse(call(self.a, "openFilePlace", "folder:~/Other"))
        call(self.a, "cancelFilePlace")
        self.complete(worker, {"ok": False, "message": "late"})
        self.assertEqual(self.a.property("filePlaceMessage"), "")
        self.assertFalse(self.a.property("filePlaceBusy"))
        self.assertFalse(call(self.a, "openFilePlace", "folder:"))

    def test_destroyed_screen_releases_its_mutation_for_another_output(self):
        self.a.setProperty("page", "controls")
        call(self.a, "runAction", "volume", "72")
        call(self.b, "runAction", "brightness", "50")
        token = self.state.property("mutationToken")
        self.assertEqual(len(value(self.state, "viewers")), 1)
        self.a.deleteLater()
        self.a = None
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QTest.qWait(10)
        self.assertEqual(len(value(self.state, "viewers")), 0)
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertGreater(self.state.property("mutationToken"), token)

    def test_forgotten_owners_late_reply_cannot_release_the_next_lease(self):
        call(self.a, "runAction", "volume", "72")
        call(self.b, "runAction", "brightness", "50")
        call(self.state, "forget", self.a)
        QTest.qWait(10)
        token = self.state.property("mutationToken")
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        late = copy.deepcopy(FULL)
        late["sound"]["value"] = 72
        self.complete(self.worker_a, {"ok": True, "value": late})
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.state.property("mutationToken"), token)
        self.assertEqual(value(self.state, "value"), FULL)


if __name__ == "__main__":
    unittest.main()
, source, re.MULTILINE)
        if len(matches) != 1:
            raise AssertionError(f"Expected the production {module} import")
        imports.extend(matches)
    parts = [block(source, r"^    function " + name + r"\([^\n]*\) \{")
             for name in ("nativeAudio", "startNativeAudio", "nativeRadio", "deviceActionBlocked", "finishNativeRadio", "joinSecureWifi", "finishSecureWifiJoin", "runAction", "startAction", "nextAction", "cancelFilePlace", "openFilePlace")]
    parts.extend([
        block(source, r"^    BridgeProcess \{\n        id: action\b"),
        block(source, r"^    BridgeProcess \{\n        id: filePlaceRequest\b"),
        block(source, r"^    Timer \{\n        id: audioConfirm\b"),
        block(source, r"^    Connections \{\n        target: scene\.deviceState\b"),
        block(source, r"^    Connections \{\n        target: scene\.standaloneMonitor \? scene\.taskMonitor : null"),
        block(source, r"^    onPageChanged: \{"),
        block(source, r"^    onVolumeTargetChanged: \{"),
        block(source, r"^    Component\.onDestruction: \{"),
    ])
    declarations = []
    for name in ("deviceVerbs", "actionQueue", "volumeTarget", "device", "actionMessage", "pendingSettingTarget",
                 "wallpaperPicking", "wallpaperPickerMessage", "filePlacePending",
                 "filePlaceMessage", "filePlaceBusy", "wifiSecureJoinReady"):
        matches = re.findall(r"^    (?:readonly )?property [^\n]*\b" + name + r": [^\n]+", source, re.MULTILINE)
        if len(matches) != 1:
            raise AssertionError(f"Expected one production property: {name}")
        declarations.extend(matches)
    signals = re.findall(r"^    signal wifiSecureJoinFinished\([^\n]+", source, re.MULTILINE)
    if len(signals) != 1:
        raise AssertionError("Expected the production secured Wi-Fi join signal")
    declarations.extend(signals)
    return "\n".join(queue_import) + "\n" + """import QtQuick
import Quickshell
Scope {
    id: scene
    required property var deviceState
    property string helper: "/fixture/bridge.py"
    property string page: ""
    property string displayedPage: ""
    // Unused UI dependencies referenced by the extracted lifecycle handlers.
    property QtObject theme: QtObject { function dismissNotice() {} }
    property bool capabilitiesComplete: true
    property var sheetOwner: null
    property var progressMedia: null
    property bool standaloneMode: false
    property bool standaloneMonitor: false
    property var taskMonitor: null
    property var sessionActions: []
    property var sessionExtras: null
    property var lockRouter: null
    property var audioState: null
    readonly property var liveVolume: audioState && audioState.ready === true && audioState.percent >= 0 ? audioState : null
    property bool countedFocus: false
    property int sessionExtrasRequest: 0
    property QtObject shellFocus: QtObject { property int count: 0 }
    property int windowRefreshes: 0
    property var notices: []
    property QtObject actionBridge: action
    function probeCapabilities() {}
    function refreshWindows() { windowRefreshes++; }
    function showNotice(text) { notices = notices.concat([text]); }
    function closeSheet() { page = ""; return true; }
    Timer { id: closeRefresh; interval: 450; onTriggered: scene.refreshWindows() }
""" + "\n".join(declarations + parts) + "\n}\n"


class ScreenActionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="mm-screen-actions-")
        self.addCleanup(temporary.cleanup)
        # One level down: StandaloneWindowMonitor imports "../SystemMetricFeed.js",
        # as it does from companion-shell/standalone/.
        work = Path(temporary.name) / "shell"
        work.mkdir()
        quickshell = work / "Quickshell"
        io = quickshell / "Io"
        io.mkdir(parents=True)
        (quickshell / "qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\nScope 1.0 Scope.qml\n")
        (quickshell / "Quickshell.qml").write_text(
            'pragma Singleton\nimport QtQml\nQtObject { property var screens: []; function env(key) { return key === "MARSHMALLOW_COMPOSITOR" ? "hyprland" : ""; } function shellPath(path) { return "/fixture/" + path; } }\n')
        (quickshell / "Scope.qml").write_text(
            'import QtQml\nQtObject { default property list<QtObject> data }\n')
        (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nStdioCollector 1.0 StdioCollector.qml\nSplitParser 1.0 SplitParser.qml\n")
        (io / "SplitParser.qml").write_text("import QtQml\nQtObject { signal read(string line) }\n")
        (io / "StdioCollector.qml").write_text(
            'import QtQml\nQtObject { property string text: ""; signal streamFinished() }\n')
        (io / "Process.qml").write_text("""import QtQml
QtObject {
    property var command: []
    property var environment: ({})
    property bool running: false
    property bool stdinEnabled: false
    property QtObject stdout
    property var writes: []
    function write(line) { writes = writes.concat([line]); }
    property int starts: 0
    property var commands: []
    signal exited(int code, int status)
    onRunningChanged: if (running) {
        starts++;
        commands = commands.concat([command.slice()]);
    }
    function output(payload) { stdout.text = payload; stdout.streamFinished(); }
    function finish(code, status) { running = false; exited(code, status); }
    function complete(payload, code, status) { output(payload); finish(code, status); }
    function signal(number) { finish(128 + number, 1); }
}
""")
        for name in ("DeviceState.qml", "BridgeProcess.qml", "ActionQueue.js"):
            shutil.copy2(ROOT / "companion-shell" / name, work / name)
        for name in ("StandaloneWindowMonitor.qml", "StandaloneLogic.js",
                     "WorkspacePresetState.qml", "WorkspacePresetLogic.js"):
            shutil.copy2(ROOT / "companion-shell/standalone" / name, work / name)
        for folder in (work, work.parent):
            shutil.copy2(ROOT / "companion-shell/SystemMetricFeed.js", folder / "SystemMetricFeed.js")
        source = (ROOT / "companion-shell/ScreenShell.qml").read_text(encoding="utf-8")
        (work / "ActionScreen.qml").write_text(screen_fixture(source), encoding="utf-8")
        (work / "Harness.qml").write_text("""import QtQml
QtObject {
    id: harness
    property QtObject monitor: StandaloneWindowMonitor {}
    property QtObject audio: QtObject {
        property bool ready: true
        property bool sinkReady: true
        property bool sourceReady: true
        property int micPercent: 45
        property int percent: 30
        property int defaultSink: 1
        property bool muted: false
        property int writes: 0
        property bool acceptWrite: true
        function requestSound(verb,arg) {
            writes++;
            const level=Number(arg);
            if (acceptWrite) percent=level;
            return {id:1,level:level,muted:muted};
        }
        function soundObservation(expected) { return {matches:percent===expected.level,value:{sound:{value:percent,muted:muted}}}; }
    }
    property QtObject shared: DeviceState { eventFields: harness.monitor.deviceFields }
    property QtObject first: ActionScreen { deviceState: harness.shared; taskMonitor: harness.monitor }
    property QtObject second: ActionScreen { deviceState: harness.shared; taskMonitor: harness.monitor }
}
""", encoding="utf-8")
        self.warnings = []
        previous = qInstallMessageHandler(lambda kind, context, message: self.warnings.append(message))
        self.addCleanup(lambda: qInstallMessageHandler(previous))
        self.engine = QQmlEngine()
        self.engine.addImportPath(str(work))
        self.component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(work / "Harness.qml")))
        self.assertEqual(self.component.status(), QQmlComponent.Ready,
                         "\n".join(error.toString() for error in self.component.errors()))
        self.harness = self.component.create()
        self.assertIsNotNone(self.harness)
        self.state = self.harness.property("shared")
        self.monitor = self.harness.property("monitor")
        self.audio = self.harness.property("audio")
        self.daemon = self.monitor.findChild(QObject, "standaloneDaemon")
        self.a = self.harness.property("first")
        self.b = self.harness.property("second")
        self.action_a = self.a.property("actionBridge")
        self.action_b = self.b.property("actionBridge")
        self.worker_a = self.action_a.findChild(QObject, "bridgeWorker")
        self.worker_b = self.action_b.findChild(QObject, "bridgeWorker")
        self.reader_transport = self.state.findChild(QObject, "deviceReader")
        reader = self.reader_transport.findChild(QObject, "bridgeWorker")
        QTest.qWait(10)
        self.assertTrue(reader.property("running"))
        self.complete(reader, {"ok": True, "value": FULL})
        self.assertFalse(self.state.property("mutationBusy"))

    def tearDown(self):
        # Destroy screens first, while their shared service still exists.
        for screen in (self.a, self.b):
            if screen is not None:
                screen.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.harness.deleteLater()
        self.component.deleteLater()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.warnings, [], "QML emitted warnings")

    def complete(self, worker, result, code=0, status=0):
        call(worker, "complete", json.dumps(result), code, status)
        QTest.qWait(10)

    def command(self, worker):
        return value(worker, "command")[2:]

    def enable_native_radios(self):
        for screen in (self.a,self.b):
            screen.setProperty("standaloneMode",True)
            screen.setProperty("standaloneMonitor",True)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":True,
            "value":{"wifi":{"enabled":True,"name":"Example network"},"radioControl":True,"radioSetting":True}}))
        QTest.qWait(10)

    def reply_radio(self,ok,error="",enabled=False):
        request = json.loads(value(self.daemon,"writes")[-1])
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
             "requestId":request["requestId"],"ok":ok,"error":error,
             "value":{"wifi":{"enabled":enabled,"name":""},"radioControl":True,"radioSetting":enabled}}))
        QTest.qWait(10)

    def test_power_profile_refuses_busy_output_and_revoked_capability(self):
        self.enable_native_radios()
        call(self.monitor, "accept", json.dumps({"version":1,"kind":"device","service":"power-profiles","ok":True,
            "value":{"powerProfile":"balanced","powerProfiles":["power-saver","balanced"],"profileControl":True}}))
        QTest.qWait(10)
        self.assertTrue(call(self.a, "runAction", "power-profile", "power-saver"))
        self.assertFalse(call(self.b, "runAction", "power-profile", "power-saver"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        req = json.loads(value(self.daemon, "writes")[-1])
        call(self.monitor, "accept", json.dumps({"version":1,"kind":"device-action","service":"power-profiles",
            "requestId":req["requestId"],"ok":True,"error":"",
            "value":{"powerProfile":"power-saver","powerProfiles":["power-saver","balanced"],"profileControl":True}}))
        QTest.qWait(10)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(self.state.property("powerProfileMessage"), "전원 모드를 변경했습니다.")
        self.assertEqual(value(self.b, "actionQueue"), [])
        call(self.monitor, "accept", json.dumps({"version":1,"kind":"device","service":"power-profiles","ok":False,"value":None}))
        QTest.qWait(10)
        self.assertFalse(call(self.b, "runAction", "power-profile", "balanced"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertIn("사용할 수 없습니다", self.state.property("powerProfileMessage"))

    def test_plasma_session_actions_are_never_queued_behind_device_work(self):
        call(self.a, "runAction", "brightness", "80")
        call(self.b, "runAction", "volume", "65")
        for kind in ("lock", "logout", "reboot", "shutdown"):
            with self.subTest(kind=kind):
                # Both the owner of the busy helper and another output with
                # a queued write must reject the request without replay.
                self.assertFalse(call(self.a, "runAction", "session", kind))
                self.assertFalse(call(self.b, "runAction", "session", kind))
                self.assertIn("앞선 작업", self.a.property("actionMessage"))
                self.assertIn("앞선 작업", self.b.property("actionMessage"))
                self.assertEqual(value(self.a, "actionQueue"), [])
                self.assertEqual(value(self.b, "actionQueue"), [["volume", "65"]])
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["volume", "65"])
        changed["sound"]["value"] = 65
        self.complete(self.worker_b, {"ok": True, "value": changed})
        QTest.qWait(10)
        self.assertEqual(self.worker_a.property("starts"), 1)
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(call(self.b, "runAction", "session", "lock"))
        self.assertEqual(self.command(self.worker_b), ["session", "lock"])
        self.assertEqual(self.worker_b.property("starts"), 2)

    def test_plasma_idle_output_rejects_session_while_other_output_mutates(self):
        call(self.a, "runAction", "brightness", "80")
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertFalse(call(self.b, "runAction", "session", "logout"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertEqual(self.worker_b.property("starts"), 0)
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.worker_b.property("starts"), 0)

    def test_standalone_session_actions_are_capability_gated_and_never_queued(self):
        self.a.setProperty("standaloneMode",True)
        self.a.setProperty("sessionActions",["lock","suspend"])
        call(self.a,"runAction","session","shutdown")
        self.assertEqual(self.worker_a.property("starts"),0)
        call(self.a,"runAction","brightness","80")
        self.assertFalse(call(self.a,"runAction","session","suspend"))
        self.assertEqual(value(self.a,"actionQueue"),[])
        self.complete(self.worker_a,{"ok":True,"value":{**FULL,"brightness":80}})
        self.assertTrue(call(self.a,"runAction","session","suspend"))
        self.assertEqual(self.command(self.worker_a),["session","suspend"])

    def test_native_lock_router_takes_lock_and_suspend_without_bridge(self):
        router = QQmlComponent(self.engine)
        router.setData(b"""import QtQml
QtObject {
    property bool nativeOn: true
    property var requests: []
    function handles(kind) { return nativeOn && (kind === "lock" || kind === "suspend"); }
    function request(kind) { requests = requests.concat([kind]); return true; }
}""", self.component.url().resolved(QUrl("RouterDouble.qml")))
        double = router.create()
        self.router_double = double
        self.a.setProperty("standaloneMode", True)
        self.a.setProperty("sessionActions", ["lock", "suspend", "logout"])
        self.a.setProperty("lockRouter", double)
        self.assertTrue(call(self.a, "runAction", "session", "lock"))
        self.assertTrue(call(self.a, "runAction", "session", "suspend"))
        self.assertEqual(value(double, "requests"), ["lock", "suspend"])
        self.assertEqual(self.worker_a.property("starts"), 0)
        # Logout and a swaylock provider keep the unchanged bridge path.
        double.setProperty("nativeOn", False)
        self.assertTrue(call(self.a, "runAction", "session", "lock"))
        self.assertEqual(self.command(self.worker_a), ["session", "lock"])

    def test_workspace_focus_routes_to_native_monitor_only(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,"windows":[],"outputs":["DP-1"],
                  "capabilities":["window-list","workspace-list","workspace-focus"],
                  "workspaces":[{"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        call(self.monitor,"accept",json.dumps(snapshot))
        self.assertFalse(call(self.a,"runAction","focus-workspace","hyprland:3"))
        self.assertTrue(call(self.a,"runAction","focus-workspace","hyprland:2"))
        self.assertFalse(call(self.b,"runAction","focus-workspace","hyprland:2"))
        req=json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(req["workspaceRef"],"hyprland:2")
        self.assertEqual(req["targets"],[])
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(self.worker_b.property("starts"),0)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"action","backend":"hyprland","sessionEpoch":1,
             "requestId":req["requestId"],"ok":True,"completed":1}))
        self.assertEqual(len(value(self.a,"notices")),1)

    def test_workspace_moves_route_to_native_monitor_only(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,
                  "windows":[{"id":"0xabc","appId":"firefox","output":"DP-1","active":True,"workspace":2}],
                  "outputs":["DP-1"],"capabilities":["window-list","window-move-workspace"]}
        call(self.monitor,"accept",json.dumps(snapshot))
        for bad in ({"id":"0xabc","workspace":2},{"id":"0xabc","workspace":"3"},{"id":"0xabc"},None):
            self.assertFalse(call(self.a,"runAction","move-workspace",bad))
        self.assertEqual(value(self.daemon,"writes"),[])
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertTrue(call(self.a,"runAction","move-workspace",{"id":"0xabc","workspace":3}))
        req=json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(req["verb"],"move-workspace")
        self.assertEqual(req["workspace"],3)
        self.assertEqual(req["sessionEpoch"],1)
        self.assertFalse(call(self.b,"runAction","move-workspace",{"id":"0xabc","workspace":4}))
        self.assertEqual(len(value(self.daemon,"writes")),1)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"action","backend":"hyprland",
            "sessionEpoch":1,"requestId":req["requestId"],"ok":True,"completed":1}))
        self.assertEqual(len(value(self.a,"notices")),1)
        self.assertEqual(value(self.b,"notices"),[])
        self.assertFalse(self.monitor.property("actionBusy"))
        self.a.setProperty("standaloneMode",False)
        self.assertFalse(call(self.a,"runAction","move-workspace",{"id":"0xabc","workspace":4}))
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(len(value(self.daemon,"writes")),1)

    def test_native_volume_holds_lease_until_observed_without_cli(self):
        self.enable_native_radios()
        self.a.setProperty("audioState",self.audio)
        self.b.setProperty("audioState",self.audio)
        call(self.a,"runAction","volume","70")
        self.assertEqual(self.audio.property("writes"),1)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"),0)
        call(self.b,"runAction","brightness","50")
        self.assertEqual(self.worker_b.property("starts"),0)
        QTest.qWait(220)
        self.assertEqual(self.command(self.worker_b),["brightness","50"])
        self.assertEqual(value(self.state,"value")["sound"]["value"],70)
        self.assertEqual(self.worker_a.property("starts"),0)

    def test_output_change_discards_only_queued_absolute_volume(self):
        self.enable_native_radios()
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        call(self.a, "runAction", "brightness", "80")
        self.assertTrue(self.state.property("mutationBusy"))
        call(self.b, "runAction", "volume", "65")
        call(self.b, "runAction", "brightness", "50")
        self.assertEqual(value(self.b, "actionQueue"), [["volume", "65"], ["brightness", "50"]])
        self.audio.setProperty("defaultSink", 2)
        self.assertEqual(value(self.b, "actionQueue"), [["brightness", "50"]])
        self.complete(self.worker_a, {"ok": True, "value": {**FULL, "brightness": 80}})
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertEqual(self.audio.property("writes"), 0)
        self.complete(self.worker_b, {"ok": True, "value": {**FULL, "brightness": 50}})
        call(self.b, "runAction", "volume", "25")
        self.assertEqual(self.audio.property("writes"), 1)

    def test_paired_device_list_reuses_live_record(self):
        self.enable_native_radios()
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"bluetooth","ok":True,
            "value":{"bluetooth":{"enabled":True},"btDevices":[{"address":"00:11:22:33:44:55","name":"Speaker","connected":True}],"radioControl":True}}))
        call(self.a,"runAction","bt-list","")
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(value(self.state,"displayValue")["btDevices"][0]["name"],"Speaker")

    def test_native_radio_serializes_other_screen_and_never_spawns_cli(self):
        self.enable_native_radios()
        call(self.a,"runAction","wifi","off")
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"),0)
        call(self.b,"runAction","volume","65")
        QTest.qWait(10)
        self.assertEqual(value(self.b,"actionQueue"),[["volume","65"]])
        self.assertEqual(self.worker_b.property("starts"),0)
        self.reply_radio(True)
        self.assertFalse(self.monitor.property("radioBusy"))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.command(self.worker_b),["volume","65"])
        self.assertFalse(value(self.state,"displayValue")["wifi"]["enabled"])
        self.assertEqual(self.worker_a.property("starts"),0)

    def test_rejected_native_radio_does_not_fall_back_to_cli(self):
        self.enable_native_radios()
        call(self.a,"runAction","wifi","off")
        self.reply_radio(False,"rejected",True)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(len(value(self.daemon,"writes")),1)
        self.assertIn("권한",self.a.property("actionMessage"))
        self.assertTrue(value(self.state,"displayValue")["wifi"]["enabled"])

    def test_secured_wifi_join_is_never_queued_and_reports_to_its_screen(self):
        secret = "correct horse 7"
        network = {"name": "Home", "bssid": "AA:BB:CC:DD:EE:0F"}
        finished = []
        QObject.connect(self.a, SIGNAL("wifiSecureJoinFinished(bool,QString,QString)"),
                        lambda ok, error, message: finished.append((ok, error, message)))
        self.enable_native_radios()
        self.assertFalse(self.a.property("wifiSecureJoinReady"), "the daemon has not offered joins")
        self.assertFalse(call(self.a, "joinSecureWifi", network, secret))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":True,
            "value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True}}))
        QTest.qWait(10)
        self.assertTrue(self.a.property("wifiSecureJoinReady"))
        call(self.b,"runAction","volume","65")
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertFalse(call(self.a, "joinSecureWifi", network, secret), "a busy shell refuses instead of queueing")
        self.assertEqual(value(self.a, "actionQueue"), [])
        self.complete(self.worker_b, {"ok": True, "value": {"sound": {"value": 65, "muted": False}}})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(call(self.a, "joinSecureWifi", network, secret))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"), 0, "no helper process sees the password")
        call(self.b,"runAction","wifi","off")
        self.assertNotIn(secret, json.dumps(value(self.b, "actionQueue")))
        request = json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(request["setting"]["password"], secret)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
             "requestId":request["requestId"],"ok":False,"error":"wrong-password",
             "value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True}}))
        QTest.qWait(10)
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0][:2], (False, "wrong-password"))
        self.assertNotIn(secret, json.dumps(finished))
        self.assertEqual(self.a.property("actionMessage"), "", "the form shows its own message")
        self.assertEqual(len([w for w in value(self.daemon,"writes") if "wifi-join-secure" in w]), 1, "no automatic retry")

    def test_queued_volume_keeps_priority_over_later_close(self):
        call(self.a, "runAction", "brightness", "80")
        call(self.b, "runAction", "volume", "65")
        call(self.b, "runAction", "close", "123")
        QTest.qWait(10)
        self.assertEqual(self.worker_a.property("starts"), 1)
        self.assertEqual(self.worker_b.property("starts"), 0)
        self.assertEqual(value(self.b, "actionQueue"), [["volume", "65"], ["close", "123"]])
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["volume", "65"])
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_b.property("starts"), 1)
        changed["sound"]["value"] = 65
        self.complete(self.worker_b, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["close", "123"])
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_b.property("starts"), 2)
        self.complete(self.worker_b, {"ok": True})
        # Closing a window schedules a refresh rather than a capture notice.
        QTest.qWait(500)
        self.assertEqual(value(self.b, "windowRefreshes"), 1)
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertEqual(value(self.state, "value"), changed)

    def test_shared_busy_coalesces_only_consecutive_absolute_levels(self):
        call(self.a, "runAction", "brightness", "80")
        for volume in ("10", "20", "35"):
            call(self.b, "runAction", "volume", volume)
        call(self.b, "runAction", "close", "123")
        for volume in ("45", "60"):
            call(self.b, "runAction", "volume", volume)
        QTest.qWait(10)
        # The other output owns the mutation lease: coalescing must work while
        # this output has not started a helper, without crossing a user action.
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_b.property("starts"), 0)
        self.assertEqual(value(self.b, "actionQueue"),
                         [["volume", "35"], ["close", "123"], ["volume", "60"]])

        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["volume", "35"])
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(value(self.b, "actionQueue"), [["close", "123"], ["volume", "60"]])
        changed["sound"]["value"] = 35
        self.complete(self.worker_b, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["close", "123"])
        self.assertFalse(self.state.property("mutationBusy"))
        self.complete(self.worker_b, {"ok": True})
        self.assertEqual(self.command(self.worker_b), ["volume", "60"])
        self.assertTrue(self.state.property("mutationBusy"))
        changed["sound"]["value"] = 60
        self.complete(self.worker_b, {"ok": True, "value": changed})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertEqual(self.worker_b.property("starts"), 3)
        self.assertEqual(value(self.state, "value"), changed)

    def test_full_queue_keeps_lease_and_allows_latest_level_to_replace_tail(self):
        call(self.a, "runAction", "brightness", "80")
        for _ in range(7):
            call(self.b, "runAction", "sound", "toggle")
        call(self.b, "runAction", "volume", "30")
        call(self.b, "runAction", "volume", "65")
        queued = [["sound", "toggle"]] * 7 + [["volume", "65"]]
        self.assertEqual(value(self.b, "actionQueue"), queued)
        token = self.state.property("mutationToken")
        call(self.b, "runAction", "close", "123")
        QTest.qWait(10)
        self.assertEqual(value(self.b, "actionQueue"), queued)
        self.assertIn("앞선 작업", self.b.property("actionMessage"))
        self.assertEqual(self.worker_b.property("starts"), 0)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.state.property("mutationToken"), token)
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 80
        self.complete(self.worker_a, {"ok": True, "value": changed})
        self.assertEqual(self.command(self.worker_b), ["sound", "toggle"])
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertEqual(value(self.b, "actionQueue"), queued[1:])

    def test_stdout_alone_does_not_release_the_write_or_start_the_next_screen(self):
        call(self.a, "runAction", "volume", "72")
        call(self.b, "runAction", "brightness", "50")
        token = self.state.property("mutationToken")
        newer = copy.deepcopy(FULL)
        newer["sound"]["value"] = 72
        call(self.worker_a, "output", json.dumps({"ok": True, "value": newer}))
        QTest.qWait(10)
        self.assertEqual(self.state.property("mutationToken"), token)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(value(self.state, "value"), FULL)
        self.assertEqual(self.worker_b.property("starts"), 0)
        call(self.worker_a, "finish", 0, 0)
        QTest.qWait(10)
        self.assertEqual(value(self.state, "value"), newer)
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertGreater(self.state.property("mutationToken"), token)

    def test_failure_clears_its_queue_and_releases_other_screen(self):
        call(self.a, "runAction", "volume", "72")
        call(self.a, "runAction", "close", "123")
        call(self.b, "runAction", "brightness", "50")
        self.complete(self.worker_a, {"ok": False, "message": "Device unavailable"}, code=1)
        self.assertEqual(value(self.a, "actionQueue"), [])
        self.assertEqual(self.a.property("actionMessage"), "Device unavailable")
        self.assertEqual(self.worker_a.property("starts"), 1)
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertEqual(value(self.state, "value"), FULL)
        recovered = copy.deepcopy(FULL)
        recovered["brightness"] = 50
        self.complete(self.worker_b, {"ok": True, "value": recovered})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(self.state.property("stale"))

    def test_file_place_request_cancels_when_leaving_page(self):
        self.a.setProperty("page", "apps")
        self.assertTrue(call(self.a, "openFilePlace", "downloads"))
        request = self.a.findChild(QObject, "filePlaceRequest")
        worker = request.findChild(QObject, "bridgeWorker")
        self.assertEqual(value(worker, "command")[-2:], ["file-place", "downloads"])
        self.assertTrue(self.a.property("filePlacePending"))
        self.assertFalse(call(self.a, "openFilePlace", "documents"))
        self.a.setProperty("page", "controls")
        self.assertFalse(self.a.property("filePlacePending"))
        self.assertEqual(self.a.property("filePlaceMessage"), "")
        self.a.setProperty("page", "apps")
        self.complete(worker, {"ok": False, "message": "late"})
        self.assertEqual(self.a.property("filePlaceMessage"), "")
        self.assertFalse(self.a.property("filePlaceBusy"))
        self.assertTrue(call(self.a, "openFilePlace", "documents"))
        self.complete(worker, {"ok": False, "message": "missing"})
        self.assertTrue(self.a.property("filePlaceMessage"))
        self.assertEqual(self.a.property("page"), "apps")

    def test_literal_folder_uses_existing_cancelable_navigation_request(self):
        self.a.setProperty("page", "apps")
        self.assertTrue(call(self.a, "openFilePlace", "folder:~/Work/Case #1"))
        request = self.a.findChild(QObject, "filePlaceRequest")
        worker = request.findChild(QObject, "bridgeWorker")
        self.assertEqual(value(worker, "command")[-2:], ["file-folder", "~/Work/Case #1"])
        self.assertFalse(call(self.a, "openFilePlace", "folder:~/Other"))
        call(self.a, "cancelFilePlace")
        self.complete(worker, {"ok": False, "message": "late"})
        self.assertEqual(self.a.property("filePlaceMessage"), "")
        self.assertFalse(self.a.property("filePlaceBusy"))
        self.assertFalse(call(self.a, "openFilePlace", "folder:"))

    def test_destroyed_screen_releases_its_mutation_for_another_output(self):
        self.a.setProperty("page", "controls")
        call(self.a, "runAction", "volume", "72")
        call(self.b, "runAction", "brightness", "50")
        token = self.state.property("mutationToken")
        self.assertEqual(len(value(self.state, "viewers")), 1)
        self.a.deleteLater()
        self.a = None
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QTest.qWait(10)
        self.assertEqual(len(value(self.state, "viewers")), 0)
        self.assertEqual(self.worker_b.property("starts"), 1)
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertGreater(self.state.property("mutationToken"), token)

    def test_forgotten_owners_late_reply_cannot_release_the_next_lease(self):
        call(self.a, "runAction", "volume", "72")
        call(self.b, "runAction", "brightness", "50")
        call(self.state, "forget", self.a)
        QTest.qWait(10)
        token = self.state.property("mutationToken")
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        late = copy.deepcopy(FULL)
        late["sound"]["value"] = 72
        self.complete(self.worker_a, {"ok": True, "value": late})
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.state.property("mutationToken"), token)
        self.assertEqual(value(self.state, "value"), FULL)


if __name__ == "__main__":
    unittest.main()
