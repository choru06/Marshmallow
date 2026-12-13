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


def production_property(source, name):
    # Preserve continuation lines of a production binding (e.g. volumeTarget).
    matches = re.findall(r"^    (?:readonly )?property [^\n]*\b" + name
                         + r": [^\n]+(?:\n {8,}[^\n]+)*", source, re.MULTILINE)
    if len(matches) != 1:
        raise AssertionError(f"Expected one production property: {name}")
    return matches[0]


def screen_fixture(source):
    roots = re.findall(r"^[A-Z]\w* \{\n    id: scene$", source, re.MULTILINE)
    if len(roots) != 1:
        raise AssertionError("Expected one production screen root")
    imports = []
    for module, alias in (("ActionQueue", "ActionQueue"), ("FavoriteFolderLogic", "Folders")):
        matches = re.findall(r'^import "' + module + r'\.js" as ' + alias + '$', source, re.MULTILINE)
        if len(matches) != 1:
            raise AssertionError(f"Expected the production {module} import")
        imports.extend(matches)
    # StandaloneLogic.js is copied next to the fixture, not under standalone/.
    if len(re.findall(r'^import "standalone/StandaloneLogic\.js" as StandaloneLogic$', source, re.MULTILINE)) != 1:
        raise AssertionError("Expected the production StandaloneLogic import")
    imports.append('import "StandaloneLogic.js" as StandaloneLogic')
    parts = [block(source, r"^    function " + name + r"\([^\n]*\) \{")
             for name in ("nativeAudio", "audioAuthority", "audioAuthorityCurrent", "startNativeAudio",
                          "finishNativeAudio", "nativeRadio", "nativeMutationScope", "deviceActionBlocked",
                          "finishNativeRadio", "acquireRadioSlot", "finishRadioSlot", "startRadioSlot",
                          "joinSecureWifi", "joinHiddenWifi", "runAction", "startAction", "releaseActionMutation",
                          "completeAction", "nextAction", "cancelDisplayIdentification", "discardPendingMicLevels",
                          "cancelFilePlace", "releaseFilePlaceBusy", "hasFavoriteFolder", "filePlaceCurrent",
                          "validatePendingFavorite", "startFilePlace", "openFavoriteFolder", "openFilePlace")]
    parts.extend([
        block(source, r"^    BridgeProcess \{\n        id: action\b"),
        block(source, r"^    BridgeProcess \{\n        id: filePlaceRequest\b"),
        block(source, r"^    Connections \{\n        target: scene\.theme\n        ignoreUnknownSignals: true\n"
                      r"        function onFavoriteFoldersChanged\(\)"),
        block(source, r"^    Timer \{\n        id: audioConfirm\b"),
        block(source, r"^    Connections \{\n        target: scene\.deviceState\b"),
        block(source, r"^    Connections \{\n        target: scene\.standaloneMonitor \? scene\.taskMonitor : null"),
        block(source, r"^    onPageChanged: \{"),
        block(source, r"^    onVolumeTargetChanged: \{"),
        block(source, r"^    Component\.onDestruction: \{"),
    ])
    declarations = []
    for name in ("deviceVerbs", "actionQueue", "actionDispatchGate", "nativeRadioTokens", "nativeRadioBusy", "sinkSelectionBusy", "volumeTarget", "device", "displayedPage", "pendingSettingTarget",
                 "wallpaperPicking", "wallpaperPickerMessage", "filePlacePending",
                 "filePlaceFavorite", "filePlaceMessage", "filePlaceReserved", "filePlaceGate", "filePlaceBusy", "wifiSecureJoinReady", "wifiHiddenJoinReady",
                 "microphoneSelectionBusy", "microphoneTarget", "wifiDisconnecting", "vpnReady"):
        declarations.append(production_property(source, name))
    for name in ("wifiSecureJoinFinished", "wifiHiddenJoinFinished", "wifiOpenJoinFinished", "btPairingReplied", "vpnActionFinished"):
        signals = re.findall(r"^    signal " + name + r"\([^\n]+", source, re.MULTILINE)
        if len(signals) != 1:
            raise AssertionError(f"Expected the production {name} signal")
        declarations.extend(signals)
    for name in ("onMicrophoneTargetChanged", "onMicrophoneSelectionBusyChanged", "onSinkSelectionBusyChanged"):
        matches = re.findall(r"^    " + name + r": [^\n]+(?:\n {8,}[^\n]+)*", source, re.MULTILINE)
        if len(matches) != 1:
            raise AssertionError(f"Expected the production {name} handler")
        declarations.extend(matches)
    return "\n".join([*imports, "import QtQuick", "import Quickshell", roots[0]]) + """
    required property var deviceState
    property string helper: "/fixture/bridge.py"
    // Unused UI dependencies referenced by the extracted lifecycle handlers.
    property QtObject theme: QtObject {
        property bool settingsLoaded: true
        property var favoriteFolders: []
        function dismissNotice() {}
    }
    property bool capabilitiesComplete: true
    property var progressMedia: null
    property bool standaloneMode: false
    property bool standaloneMonitor: false
    property var sessionActions: []
    property var sessionExtras: null
    property var lockRouter: null
    property var audioState: null
    property var displayIdentification: null
    property var targetScreen: null
    readonly property var liveVolume: audioState && audioState.ready === true && audioState.percent >= 0 ? audioState : null
    property bool countedFocus: false
    property QtObject shellFocus: QtObject { property int count: 0 }
    property int windowRefreshes: 0
    property var notices: []
    property QtObject actionBridge: action
    function probeCapabilities() {}
    function refreshWindows() { windowRefreshes++; }
    function showNotice(text) { notices = notices.concat([text]); }
    function retireSharedLease() { deviceState.forget(scene); }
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
        for name in ("DeviceState.qml", "BridgeProcess.qml", "BridgeRequestLogic.js",
                     "ActionQueue.js", "FavoriteFolderLogic.js", "RecentOpenLogic.js"):
            shutil.copy2(ROOT / "companion-shell" / name, work / name)
        for name in ("StandaloneWindowMonitor.qml", "StandaloneLogic.js",
                     "WorkspacePresetState.qml", "WorkspacePresetLogic.js"):
            shutil.copy2(ROOT / "companion-shell/standalone" / name, work / name)
        for folder in (work, work.parent):
            shutil.copy2(ROOT / "companion-shell/SystemMetricFeed.js", folder / "SystemMetricFeed.js")
        # Keep the same QML inheritance as ScreenShell, without creating dock
        # windows. Each output inherits its own copy of the production state.
        dock_state = (ROOT / "companion-shell/DockState.qml").read_text(encoding="utf-8")
        inherited = [production_property(dock_state, name) for name in
                     ("page", "actionMessage", "sessionExtrasRequest", "sheetOwner", "taskMonitor")]
        (work / "DockState.qml").write_text(
            "import Quickshell\nScope {\n" + "\n".join(inherited) + "\n}\n", encoding="utf-8")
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
        property double sinkEpoch: 0
        property double sourceEpoch: 0
        onSinkChanged: sinkEpoch++
        onSourceChanged: sourceEpoch++
        onSinkReadyChanged: sinkEpoch++
        onSourceReadyChanged: sourceEpoch++
        property bool sourceSelectionBusy: false
        property bool sinkSelectionBusy: false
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

    def test_revoked_bridge_lease_does_not_start_or_block_other_output(self):
        revoked = []
        def retire():
            token = self.action_a.property("mutationToken")
            if token and not revoked:
                revoked.append(token)
                call(self.a, "retireSharedLease")
        QObject.connect(self.action_a, SIGNAL("mutationTokenChanged()"), retire)
        self.assertFalse(call(self.a, "runAction", "volume", "42"))
        self.assertEqual(len(revoked), 1)
        self.assertEqual(self.worker_a.property("starts"), 0)
        self.assertEqual(self.action_a.property("mutationToken"), 0)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(call(self.b, "runAction", "volume", "60"))
        self.assertEqual(self.command(self.worker_b), ["volume", "60"])
        self.complete(self.worker_b, {"ok": True, "value": FULL})
        self.assertFalse(self.state.property("mutationBusy"))

    def test_rejected_bridge_start_releases_shared_mutation(self):
        # A non-string argv is rejected before any Process starts.
        self.assertFalse(call(self.a, "runAction", "volume", 42))
        self.assertFalse(self.worker_a.property("running"))
        self.assertEqual(self.action_a.property("mutationToken"), 0)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(value(self.a, "actionMessage"))
        self.assertTrue(call(self.b, "runAction", "volume", "60"))
        self.assertEqual(self.command(self.worker_b), ["volume", "60"])
        self.complete(self.worker_b, {"ok": True, "value": FULL})
        self.assertFalse(self.state.property("mutationBusy"))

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

    def test_window_and_secure_wifi_use_independent_reply_slots(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,"windows":[],"outputs":["DP-1"],
                  "capabilities":["window-list","workspace-list","workspace-focus"],
                  "workspaces":[{"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        call(self.monitor,"accept",json.dumps(snapshot))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":True,
            "value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True}}))
        finished=[]
        QObject.connect(self.a,SIGNAL("wifiSecureJoinFinished(bool,QString,QString)"),
                        lambda ok,error,message: finished.append((ok,error,message)))
        self.assertTrue(call(self.a,"joinSecureWifi",{"name":"Home","bssid":"AA:BB:CC:DD:EE:0F"},"correct horse 7"))
        radio=json.loads(value(self.daemon,"writes")[-1])
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertFalse(self.monitor.property("actionBusy"))
        # Even across outputs, a window request has an independent deadline.
        self.assertTrue(call(self.b,"runAction","focus-workspace","hyprland:2"))
        window=json.loads(value(self.daemon,"writes")[-1])
        self.assertNotEqual(radio["requestId"],window["requestId"])
        self.assertTrue(self.monitor.property("actionBusy"))
        self.assertFalse(call(self.b,"runAction","focus-workspace","hyprland:2"))
        # A mismatched kind/id or service cannot release either slot.
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"action","backend":"hyprland",
            "sessionEpoch":1,"requestId":radio["requestId"],"ok":True,"completed":1}))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"bluetooth",
            "requestId":radio["requestId"],"ok":False,"error":"unavailable","value":None}))
        self.assertTrue(self.monitor.property("actionBusy"))
        self.assertTrue(self.monitor.property("radioBusy"))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"action","backend":"hyprland",
            "sessionEpoch":1,"requestId":window["requestId"],"ok":True,"completed":1}))
        self.assertFalse(self.monitor.property("actionBusy"))
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(finished,[])
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
            "requestId":radio["requestId"],"ok":True,"error":"",
            "value":{"wifi":{"enabled":True,"name":"Home"},"radioControl":True,"radioSetting":True,"joinControl":True}}))
        self.assertFalse(self.monitor.property("radioBusy"))
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(len(finished),1)
        self.assertTrue(finished[0][0])
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(self.worker_b.property("starts"),0)

    def test_window_epoch_change_retires_only_window_reply(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,"windows":[],"outputs":["DP-1"],
                  "capabilities":["window-list","workspace-list","workspace-focus"],
                  "workspaces":[{"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        call(self.monitor,"accept",json.dumps(snapshot))
        self.assertTrue(call(self.b,"runAction","focus-workspace","hyprland:2"))
        window=json.loads(value(self.daemon,"writes")[-1])
        call(self.a,"runAction","wifi","off")
        radio=json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(radio["kind"],"device-action")
        self.assertTrue(self.monitor.property("radioBusy"))
        call(self.monitor,"accept",json.dumps({**snapshot,"sessionEpoch":2}))
        self.assertFalse(self.monitor.property("actionBusy"))
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertTrue(self.state.property("mutationBusy"))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"action","backend":"hyprland",
            "sessionEpoch":1,"requestId":window["requestId"],"ok":True,"completed":1}))
        self.assertTrue(self.monitor.property("radioBusy"))
        self.reply_radio(True)
        self.assertFalse(self.monitor.property("radioBusy"))
        self.assertFalse(self.state.property("mutationBusy"))

    def test_window_timeout_waits_for_radio_completion_before_restart(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,"windows":[],"outputs":["DP-1"],
                  "capabilities":["window-list","workspace-list","workspace-focus"],
                  "workspaces":[{"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        call(self.monitor,"accept",json.dumps(snapshot))
        self.assertTrue(call(self.b,"runAction","focus-workspace","hyprland:2"))
        call(self.a,"runAction","wifi","off")
        self.assertTrue(self.monitor.property("radioBusy"))
        call(self.monitor,"windowTimedOut")
        self.assertTrue(self.monitor.property("windowRecoveryPending"))
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertTrue(self.daemon.property("running"))
        self.assertFalse(call(self.b,"runAction","focus-workspace","hyprland:2"))
        # Keep the device reply alive, but do not revive the retired window slot.
        call(self.monitor,"accept",json.dumps(snapshot))
        self.assertFalse(self.monitor.property("ready"))
        self.reply_radio(True)
        self.assertFalse(self.monitor.property("radioBusy"))
        self.assertFalse(self.monitor.property("windowRecoveryPending"))
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(self.daemon.property("running"))
        self.assertEqual(len(value(self.daemon,"writes")),2)

    def test_daemon_stop_releases_both_reply_slots_without_replay(self):
        self.enable_native_radios()
        snapshot={"version":1,"backend":"hyprland","ok":True,"sessionEpoch":1,"windows":[],"outputs":["DP-1"],
                  "capabilities":["window-list","workspace-list","workspace-focus"],
                  "workspaces":[{"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        call(self.monitor,"accept",json.dumps(snapshot))
        call(self.a,"runAction","wifi","off")
        self.assertTrue(call(self.b,"runAction","focus-workspace","hyprland:2"))
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertTrue(self.monitor.property("actionBusy"))
        call(self.monitor,"stopUnresponsive","test transport loss")
        self.assertFalse(self.monitor.property("radioBusy"))
        self.assertFalse(self.monitor.property("actionBusy"))
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(len(value(self.daemon,"writes")),2)
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(self.worker_b.property("starts"),0)

    def advertise_parallel_actions(self):
        self.enable_native_radios()
        for service, fields in (
            ("network", {"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True}),
            ("bluetooth", {"bluetooth":{"enabled":True},"btDevices":[],"radioControl":True}),
            ("backlight", {"brightness":42,"brightnessControl":True}),
            ("power-profiles", {"powerProfile":"balanced","powerProfiles":["balanced","power-saver"],"profileControl":True}),
        ):
            call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":service,
                "ok":True,"parallelActions":True,"value":fields}))

    def test_blocked_native_queue_head_does_not_delay_other_services(self):
        self.advertise_parallel_actions()
        self.assertTrue(call(self.a,"runAction","wifi","off"))
        wifi=json.loads(value(self.daemon,"writes")[-1])
        call(self.b,"runAction","wifi","on")
        call(self.b,"runAction","brightness","70")
        call(self.b,"runAction","bluetooth","off")
        QTest.qWait(10)
        requests=[json.loads(line) for line in value(self.daemon,"writes")]
        self.assertEqual([r["verb"] for r in requests],["wifi","brightness","bluetooth"])
        self.assertEqual([r[:2] for r in value(self.b,"actionQueue")],[["wifi","on"]])
        for service,request,fields in (
            ("backlight",requests[1],{"brightness":70,"brightnessControl":True}),
            ("bluetooth",requests[2],{"bluetooth":{"enabled":False},"btDevices":[],"radioControl":True}),
        ):
            call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":service,
                "requestId":request["requestId"],"ok":True,"error":"","value":fields}))
        QTest.qWait(10)
        self.assertEqual(len(value(self.daemon,"writes")),3)
        self.assertTrue(self.monitor.property("radioBusy"))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
            "requestId":wifi["requestId"],"ok":True,"error":"",
            "value":{"wifi":{"enabled":False,"name":""},"radioControl":True,"radioSetting":False,"joinControl":True}}))
        QTest.qWait(10)
        followup=json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual((followup["verb"],followup["setting"]),("wifi","on"))
        self.assertEqual(len(value(self.daemon,"writes")),4)
        self.assertEqual(value(self.b,"actionQueue"),[])
        self.reply_radio(True,enabled=True)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(self.worker_b.property("starts"),0)

    def test_parallel_radio_slots_complete_out_of_order(self):
        self.advertise_parallel_actions()
        self.assertTrue(call(self.a,"joinSecureWifi",{"name":"Home","bssid":"AA:BB:CC:DD:EE:0F"},"correct horse 7"))
        wifi=json.loads(value(self.daemon,"writes")[-1])
        self.assertTrue(call(self.a,"runAction","brightness","70"))
        brightness=json.loads(value(self.daemon,"writes")[-1])
        self.assertTrue(call(self.b,"runAction","bluetooth","off"))
        bt=json.loads(value(self.daemon,"writes")[-1])
        self.assertTrue(call(self.a,"runAction","power-profile","power-saver"))
        profile=json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual(len({r["requestId"] for r in (wifi,brightness,bt,profile)}),4)
        self.assertEqual(len(value(self.monitor,"radioSlots")),4)
        self.assertFalse(call(self.monitor,"sendRadio","wifi","off",self.b))
        self.assertNotIn("correct horse 7", str(value(self.monitor,"radioSlots")))
        for service,request,fields in (
            ("backlight",brightness,{"brightness":70,"brightnessControl":True}),
            ("power-profiles",profile,{"powerProfile":"power-saver","powerProfiles":["balanced","power-saver"],"profileControl":True}),
            ("bluetooth",bt,{"bluetooth":{"enabled":False},"btDevices":[],"radioControl":True}),
            ("network",wifi,{"wifi":{"enabled":True,"name":"Home"},"radioControl":True,"radioSetting":True,"joinControl":True}),
        ):
            call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":service,
                "requestId":request["requestId"],"ok":True,"error":"","value":fields}))
            self.assertNotIn(service,value(self.monitor,"radioSlots"))
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(self.monitor.property("radioBusy"))
        display=value(self.state,"displayValue")
        self.assertEqual(display["brightness"],70)
        self.assertEqual(display["powerProfile"],"power-saver")
        self.assertFalse(display["bluetooth"]["enabled"])
        self.assertEqual(display["wifi"]["name"],"Home")
        self.assertEqual(self.worker_a.property("starts"),0)
        self.assertEqual(self.worker_b.property("starts"),0)

    def test_older_daemon_keeps_single_radio_slot(self):
        self.enable_native_radios()
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"backlight",
            "ok":True,"value":{"brightness":42,"brightnessControl":True}}))
        self.assertFalse(self.monitor.property("parallelRadioActions"))
        call(self.a,"runAction","wifi","off")
        self.assertFalse(call(self.monitor,"sendRadio","brightness","70",self.b))
        self.assertEqual(len(value(self.daemon,"writes")),1)
        self.reply_radio(True)
        self.assertTrue(call(self.b,"runAction","brightness","70"))

    def test_radio_timeout_defers_restart_until_other_radio_reply(self):
        self.advertise_parallel_actions()
        call(self.a,"runAction","wifi","off")
        wifi=json.loads(value(self.daemon,"writes")[-1])
        self.assertTrue(call(self.b,"runAction","brightness","70"))
        brightness=json.loads(value(self.daemon,"writes")[-1])
        call(self.monitor,"radioTimedOut","backlight")
        self.assertTrue(self.monitor.property("windowRecoveryPending"))
        self.assertTrue(self.daemon.property("running"))
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertNotIn("backlight",value(self.monitor,"radioSlots"))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"backlight",
            "requestId":brightness["requestId"],"ok":True,"error":"","value":{"brightness":70,"brightnessControl":True}}))
        self.assertTrue(self.monitor.property("radioBusy"))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
            "requestId":wifi["requestId"],"ok":True,"error":"",
            "value":{"wifi":{"enabled":False,"name":""},"radioControl":True,"radioSetting":False}}))
        self.assertFalse(self.monitor.property("radioBusy"))
        self.assertFalse(self.monitor.property("parallelRadioActions"))
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(self.daemon.property("running"))
        self.assertEqual(len(value(self.daemon,"writes")),2)

    def test_queued_native_radio_is_not_replayed_after_service_replacement(self):
        self.advertise_parallel_actions()
        call(self.a,"runAction","wifi","off")
        call(self.b,"runAction","wifi","on")
        queued = value(self.b,"actionQueue")
        self.assertEqual(queued[0][:2],["wifi","on"])
        self.assertIsInstance(queued[0][2],str)
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":False,"value":None}))
        # A new owner appears before the first request completes.
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":True,
            "parallelActions":True,"value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True}}))
        self.reply_radio(False,"unavailable",True)
        QTest.qWait(10)
        self.assertEqual(value(self.b,"actionQueue"),[])
        self.assertEqual(len(value(self.daemon,"writes")),1)
        self.assertEqual(self.worker_b.property("starts"),0)

    def test_orphaned_radio_request_still_blocks_session_actions(self):
        self.advertise_parallel_actions()
        self.b.setProperty("sessionActions",["logout"])
        call(self.a,"runAction","wifi","off")
        self.a.deleteLater()
        self.a = None
        QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        QTest.qWait(10)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertFalse(call(self.b,"runAction","session","logout"))
        self.assertEqual(self.worker_b.property("starts"),0)
        self.assertEqual(value(self.b,"actionQueue"),[])
        self.reply_radio(True)
        self.assertTrue(call(self.b,"runAction","session","logout"))
        self.assertEqual(self.command(self.worker_b),["session","logout"])

    def test_native_audio_during_wifi_on_same_and_other_output(self):
        self.enable_native_radios()
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        call(self.a,"runAction","wifi","off")
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertTrue(call(self.a,"runAction","volume","70"))
        self.assertEqual(self.audio.property("writes"),1)
        call(self.b,"runAction","volume","65")
        self.assertEqual(self.audio.property("writes"),1, "same audio lease is shared across outputs")
        self.assertEqual([row[:2] for row in value(self.b,"actionQueue")],[["volume","65"]])
        self.assertEqual(self.worker_a.property("starts"),0)
        QTest.qWait(220)
        self.assertTrue(self.monitor.property("radioBusy"))
        self.assertEqual(self.audio.property("writes"),2, "other output need not wait for Wi-Fi")
        QTest.qWait(220)
        self.assertEqual(value(self.state,"value")["sound"]["value"],65)
        self.assertTrue(self.state.property("mutationBusy"))
        self.reply_radio(True)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(value(self.state,"value")["sound"]["value"],65)
        self.assertFalse(value(self.state,"displayValue")["wifi"]["enabled"])
        self.assertEqual(self.worker_b.property("starts"),0)

    def test_native_radio_during_audio_observation_keeps_audio_lease(self):
        self.enable_native_radios()
        self.a.setProperty("audioState",self.audio)
        call(self.a,"runAction","volume","70")
        call(self.a,"runAction","wifi","off")
        self.assertTrue(self.monitor.property("radioBusy"))
        self.reply_radio(True)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertFalse(self.monitor.property("radioBusy"))
        QTest.qWait(220)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(value(self.state,"value")["sound"]["value"],70)
        self.assertFalse(value(self.state,"displayValue")["wifi"]["enabled"])

    def test_native_audio_completion_cannot_retire_replacement_provider_lease(self):
        self.enable_native_radios()
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        component = QQmlComponent(self.engine, self.component.url().resolved(QUrl("DeviceState.qml")))
        self.assertEqual(component.status(), QQmlComponent.Ready,
                         "\n".join(error.toString() for error in component.errors()))
        replacement = component.create()
        self.assertIsNotNone(replacement)
        replacement.setParent(self.harness)
        QTest.qWait(10)
        reader = replacement.findChild(QObject, "deviceReader").findChild(QObject, "bridgeWorker")
        self.complete(reader, {"ok": True, "value": FULL})

        self.assertTrue(call(self.a, "runAction", "volume", "70"))
        self.assertTrue(self.state.property("mutationBusy"))
        token = value(self.state, "scopedMutations")["audio"]["token"]
        # Token numbers are local to DeviceState; force an equal number in
        # the replacement so releasing the wrong owner is observable.
        replacement.setProperty("serial", token - 1)
        self.assertEqual(call(replacement, "beginScopedMutation", self.b, "audio"), token)
        self.a.setProperty("deviceState", replacement)
        QTest.qWait(220)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(replacement.property("mutationBusy"))
        self.assertEqual(value(replacement, "value")["sound"]["value"], FULL["sound"]["value"])
        self.assertEqual(self.audio.property("writes"), 1)

        # The original provider must immediately serve a second screen.
        self.assertTrue(call(self.b, "runAction", "volume", "60"))
        QTest.qWait(220)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(value(self.state, "value")["sound"]["value"], 60)
        call(replacement, "finishMutation", token, {"ok": True, "value": {"sound": FULL["sound"]}})
        self.a.setProperty("deviceState", self.state)

        # A fresh gesture must wait for the original receipt even when the
        # replacement DeviceState has no active mutation of its own.
        self.assertTrue(call(self.a, "runAction", "volume", "72"))
        self.a.setProperty("deviceState", replacement)
        self.assertFalse(replacement.property("mutationBusy"))
        call(self.a, "runAction", "volume", "80")
        self.assertEqual([row[:2] for row in value(self.a, "actionQueue")], [["volume", "80"]])
        call(self.a, "nextAction")
        self.assertEqual([row[:2] for row in value(self.a, "actionQueue")], [["volume", "80"]])
        self.assertEqual(self.audio.property("writes"), 3)
        QTest.qWait(440)
        self.assertEqual(self.audio.property("writes"), 4)
        self.assertEqual(value(self.a, "actionQueue"), [])
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(replacement.property("mutationBusy"))
        self.assertEqual(value(replacement, "value")["sound"]["value"], 80)
        self.a.setProperty("deviceState", self.state)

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

    def test_pending_output_selection_drops_only_output_commands_across_screens(self):
        self.enable_native_radios()
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        call(self.a, "runAction", "brightness", "80")
        for verb, argument in (("volume", "65"), ("sound", "mute"), ("set-sink", "9"), ("brightness", "50")):
            call(self.b, "runAction", verb, argument)
        self.assertEqual(len(value(self.b, "actionQueue")), 4)
        self.audio.setProperty("sinkSelectionBusy", True)
        self.assertEqual(value(self.b, "actionQueue"), [["brightness", "50"]])
        for screen in (self.a, self.b):
            for verb, argument in (("volume", "80"), ("sound", "up"), ("set-sink", "9")):
                self.assertFalse(call(screen, "runAction", verb, argument))
        self.assertEqual(self.audio.property("writes"), 0)
        self.complete(self.worker_a, {"ok": True, "value": {**FULL, "brightness": 80}})
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.complete(self.worker_b, {"ok": True, "value": {**FULL, "brightness": 50}})
        self.audio.setProperty("sinkSelectionBusy", False)
        self.assertTrue(call(self.b, "runAction", "volume", "25"))
        self.assertEqual(self.audio.property("writes"), 1)

    def test_output_change_discards_only_queued_absolute_volume(self):
        self.enable_native_radios()
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        call(self.a, "runAction", "brightness", "80")
        self.assertTrue(self.state.property("mutationBusy"))
        call(self.b, "runAction", "volume", "65")
        call(self.b, "runAction", "brightness", "50")
        self.assertEqual([row[:2] for row in value(self.b, "actionQueue")], [["volume", "65"], ["brightness", "50"]])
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
        self.assertEqual([row[:2] for row in value(self.b, "actionQueue")], [["volume", "65"], ["brightness", "50"]])
        self.audio.setProperty("sink", second_sink)
        self.assertEqual(self.audio.property("defaultSink"), 1)
        self.assertEqual(value(self.b, "actionQueue"), [["brightness", "50"]])
        self.complete(self.worker_a, {"ok": True, "value": {**FULL, "brightness": 80}})
        self.assertEqual(self.command(self.worker_b), ["brightness", "50"])
        self.assertEqual(self.audio.property("writes"), 0)

    def test_native_sound_queue_retires_on_provider_loss_and_recovers(self):
        self.enable_native_radios()
        self.a.setProperty("audioState", self.audio)
        self.b.setProperty("audioState", self.audio)
        call(self.a, "runAction", "brightness", "80")
        call(self.b, "runAction", "sound", "mute")
        self.assertEqual([row[:2] for row in value(self.b, "actionQueue")], [["sound", "mute"]])
        self.audio.setProperty("sinkReady", False)
        self.complete(self.worker_a, {"ok": True, "value": {**FULL, "brightness": 80}})
        QTest.qWait(10)
        self.assertEqual(value(self.b, "actionQueue"), [])
        self.assertEqual(self.audio.property("writes"), 0)
        self.assertEqual(self.worker_b.property("starts"), 0)
        self.audio.setProperty("sinkReady", True)
        self.assertTrue(call(self.b, "runAction", "volume", "25"))
        self.assertEqual(self.audio.property("writes"), 1)
        QTest.qWait(220)
        self.assertEqual(value(self.state, "value")["sound"]["value"], 25)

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

    def test_hidden_wifi_join_is_never_queued_and_reports_to_its_screen(self):
        secret = "correct horse 7"
        finished = []
        QObject.connect(self.a, SIGNAL("wifiHiddenJoinFinished(bool,QString,QString)"),
                        lambda ok, error, message: finished.append((ok, error, message)))
        self.enable_native_radios()
        hidden = {"name": "Lab", "security": "personal"}
        self.assertFalse(self.a.property("wifiHiddenJoinReady"), "the daemon has not offered hidden joins")
        self.assertFalse(call(self.a, "joinHiddenWifi", hidden, secret))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device","service":"network","ok":True,
            "value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True,
                     "hiddenJoinControl":True}}))
        QTest.qWait(10)
        self.assertTrue(self.a.property("wifiHiddenJoinReady"))
        for network, password in (({"name": "", "security": "personal"}, secret), ({"name": "가" * 11, "security": "personal"}, secret),
                                  ({"name": "Lab", "security": "wep"}, secret), (hidden, "short"),
                                  ({"name": "Lab", "security": "open"}, secret)):
            self.assertFalse(call(self.a, "joinHiddenWifi", network, password), (network, password))
        self.assertFalse(self.state.property("mutationBusy"), "a refused join releases the device lease")
        self.assertTrue(call(self.a, "joinHiddenWifi", hidden, secret))
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertEqual(self.worker_a.property("starts"), 0, "no helper process sees the password")
        call(self.b,"runAction","wifi","off")
        self.assertNotIn(secret, json.dumps(value(self.b, "actionQueue")))
        request = json.loads(value(self.daemon,"writes")[-1])
        self.assertEqual((request["verb"], request["setting"]),
                         ("wifi-join-hidden", {"name": "Lab", "security": "personal", "password": secret}))
        call(self.monitor,"accept",json.dumps({"version":1,"kind":"device-action","service":"network",
             "requestId":request["requestId"],"ok":False,"error":"not-found",
             "value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"radioSetting":True,"joinControl":True,
                      "hiddenJoinControl":True}}))
        QTest.qWait(10)
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0][:2], (False, "not-found"))
        self.assertIn("이 이름의 네트워크를 찾지 못했습니다", finished[0][2])
        self.assertNotIn(secret, json.dumps(finished))
        self.assertEqual(self.a.property("actionMessage"), "", "the form shows its own message")
        self.assertEqual(len([w for w in value(self.daemon,"writes") if "wifi-join-hidden" in w]), 1, "no automatic retry")

    def test_vpn_actions_name_a_shown_profile_and_are_never_queued(self):
        uuid = "0b1e8a4e-5c3d-4f6a-9b2c-1d2e3f4a5b6c"
        row = {"uuid": uuid, "name": "Home OpenVPN", "kind": "openvpn", "state": "inactive"}
        network = {"wifi": {"enabled": True, "name": "Example network"}, "radioControl": True, "radioSetting": True,
                   "vpnControl": True, "vpn": [row]}
        finished = []
        QObject.connect(self.a, SIGNAL("vpnActionFinished(QString,bool,QString,QString)"),
                        lambda verb, ok, error, message: finished.append((verb, ok, error, message)))
        self.enable_native_radios()
        self.assertFalse(self.a.property("vpnReady"), "the daemon has not offered VPN control")
        self.assertFalse(call(self.a, "runAction", "vpn-connect", uuid))
        self.assertEqual(self.a.property("actionMessage"), "선택한 VPN을 다시 확인하세요.")
        call(self.monitor, "accept", json.dumps({"version": 1, "kind": "device", "service": "network", "ok": True, "value": network}))
        QTest.qWait(10)
        self.assertTrue(self.a.property("vpnReady"))
        self.assertFalse(call(self.a, "runAction", "vpn-disconnect", uuid), "the profile is not up")
        self.assertFalse(call(self.a, "runAction", "vpn-connect", "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d"), "not a shown profile")
        call(self.b, "runAction", "volume", "65")
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertFalse(call(self.a, "runAction", "vpn-connect", uuid), "a busy shell refuses instead of queueing")
        self.assertEqual(value(self.a, "actionQueue"), [])
        self.assertEqual(self.a.property("actionMessage"), "앞선 작업을 마친 뒤 다시 시도하세요.")
        self.complete(self.worker_b, {"ok": True, "value": {"sound": {"value": 65, "muted": False}}})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertTrue(call(self.a, "runAction", "vpn-connect", uuid))
        self.assertTrue(self.state.property("mutationBusy"), "the shared device lease is held")
        self.assertEqual(self.worker_a.property("starts"), 0, "never sent to the Plasma bridge")
        request = json.loads(value(self.daemon, "writes")[-1])
        self.assertEqual((request["verb"], request["setting"]), ("vpn-connect", uuid))
        call(self.monitor, "accept", json.dumps({"version": 1, "kind": "device-action", "service": "network",
             "requestId": request["requestId"], "ok": False, "error": "no-secrets", "value": network}))
        QTest.qWait(10)
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0][:3], ("vpn-connect", False, "no-secrets"))
        self.assertIn("배포판의 네트워크 설정 도구", finished[0][3])
        self.assertEqual(self.a.property("actionMessage"), "", "the VPN card shows its own message")
        self.assertEqual(len([w for w in value(self.daemon, "writes") if "vpn-connect" in w]), 1, "no automatic retry")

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
        for _ in range(100):
            if self.worker_b.property("starts"):
                break
            QTest.qWait(10)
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
        self.assertTrue(self.a.property("filePlaceBusy"))
        self.a.setProperty("page", "apps")
        self.assertFalse(call(self.a, "openFilePlace", "documents"))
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
