#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Real Qt QML monitor, isolated fake Quickshell process transport."""
import json
from pathlib import Path
import tempfile
import unittest
from PySide6.QtCore import QObject, QMetaObject, Q_ARG, Q_RETURN_ARG, QUrl, QEvent, QCoreApplication, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QJSValue, QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]
APP = QGuiApplication.instance() or QGuiApplication([])
ROW = {"id":"0xabc", "appId":"firefox", "output":"DP-1", "active":True}
SNAPSHOT = {"version":1,"backend":"hyprland","ok":True,"windows":[ROW],"outputs":["DP-1"],"capabilities":["window-list","window-focus","window-close"]}


def call(obj, method, *args):
    return QMetaObject.invokeMethod(obj, method, Q_RETURN_ARG("QVariant"), *[Q_ARG("QVariant", arg) for arg in args])


def move_to_workspace(monitor, window, workspace):
    # QML callers may omit trailing optional arguments, invokeMethod may not.
    # An empty QJSValue is `undefined`, unlike None, which arrives as null.
    meta = monitor.metaObject()
    arity = max(meta.method(i).parameterCount() for i in range(meta.methodCount())
                if bytes(meta.method(i).name()) == b"moveToWorkspace")
    return call(monitor, "moveToWorkspace", window, workspace, None, *[QJSValue()] * (arity - 3))


def prop(obj, name):
    value = obj.property(name)
    return value.toVariant() if hasattr(value, "toVariant") else value


class MonitorFixture(unittest.TestCase):
    backend = "hyprland"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="mm-monitor-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        io = root / "Quickshell/Io"
        io.mkdir(parents=True)
        (root / "Quickshell/qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\n")
        (root / "Quickshell/Quickshell.qml").write_text('pragma Singleton\nimport QtQml\nQtObject { property var screens: [{name: "DP-1", x: 0, y: 0, width: 1920, height: 1080}]; function env(key) { return key === "MARSHMALLOW_COMPOSITOR" ? ' + json.dumps(self.backend) + ' : ""; } }\n')
        (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nSplitParser 1.0 SplitParser.qml\n")
        (io / "SplitParser.qml").write_text("import QtQml\nQtObject { signal read(string line) }\n")
        (io / "Process.qml").write_text("""import QtQml
QtObject {
    property var command: []
    property bool stdinEnabled: false
    property bool running: false
    property QtObject stdout
    property int starts: 0
    property int kills: 0
    property var writes: []
    onRunningChanged: if (running) starts++
    function write(line) { writes = writes.concat([line]); }
    function signal(number) { kills++; running = false; }
}
""")
        self.warnings = []
        previous = qInstallMessageHandler(lambda kind, context, message: self.warnings.append(message))
        self.addCleanup(lambda: qInstallMessageHandler(previous))
        self.engine = QQmlEngine()
        self.engine.addImportPath(str(root))
        self.component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(ROOT / "companion-shell/standalone/StandaloneWindowMonitor.qml")))
        self.assertEqual(self.component.status(), QQmlComponent.Ready, "\n".join(e.toString() for e in self.component.errors()))
        self.monitor = self.component.createWithInitialProperties({"restartMinimumMs":20,"restartMaximumMs":80,"initialTimeoutMs":200,"actionTimeoutMs":50,"stableMs":100})
        self.assertIsNotNone(self.monitor)
        self.worker = self.monitor.findChild(QObject, "standaloneDaemon")
        self.events = []
        self.monitor.actionFinished.connect(lambda owner, verb, ok, message: self.events.append((verb,ok,message)))
        QTest.qWait(15)

    def tearDown(self):
        self.monitor.deleteLater()
        self.component.deleteLater()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.warnings, [])

    def accept(self, value):
        call(self.monitor, "accept", json.dumps(value))


class MonitorTests(MonitorFixture):
    def action(self):
        return call(self.monitor, "windowAction", "close", "0xabc", None, None)

    def undo_snapshot(self, workspace=1, epoch=1, include_origin=True):
        spaces = [{"id":"hyprland:"+str(i),"index":i,"name":"","output":"DP-1",
                   "active":i==2,"focused":i==2} for i in ([1,2,3] if include_origin else [2,3])]
        return {**SNAPSHOT,"sessionEpoch":epoch,"windows":[{**ROW,"workspace":workspace}],
                "capabilities":SNAPSHOT["capabilities"]+["workspace-list","window-move-workspace-ref"],
                "workspaces":spaces}

    def acknowledge_move(self, ok=True):
        self.accept({"version":1,"kind":"action","backend":"hyprland","sessionEpoch":1,
                     "requestId":prop(self.monitor,"pending"),"ok":ok,"completed":1 if ok else 0,
                     "error":"" if ok else "dispatch-failed"})

    def test_workspace_undo_waits_for_observation_and_ack_and_is_single_use(self):
        self.accept(self.undo_snapshot())
        self.assertTrue(move_to_workspace(self.monitor,"0xabc","hyprland:2"))
        self.assertFalse(prop(self.monitor,"workspaceUndoAvailable"))
        self.acknowledge_move()
        self.assertFalse(prop(self.monitor,"workspaceUndoAvailable"))
        self.accept(self.undo_snapshot(2))
        self.assertTrue(prop(self.monitor,"workspaceUndoAvailable"))
        self.assertEqual(prop(self.monitor,"workspaceUndoLabel"),"1")
        self.assertTrue(call(self.monitor,"undoWorkspaceMove",None))
        req=json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(req["workspaceRef"],"hyprland:1")
        self.assertEqual(req["targets"],[{"id":"0xabc","appId":"firefox"}])
        self.assertFalse(prop(self.monitor,"workspaceUndoAvailable"))
        self.acknowledge_move()
        self.accept(self.undo_snapshot(1))
        self.assertFalse(call(self.monitor,"undoWorkspaceMove",None))

    def test_workspace_undo_retires_on_external_move_or_disconnection(self):
        self.accept(self.undo_snapshot())
        self.assertTrue(move_to_workspace(self.monitor,"0xabc","hyprland:2"))
        self.accept(self.undo_snapshot(2))
        self.assertFalse(prop(self.monitor,"workspaceUndoAvailable"))
        self.acknowledge_move()
        self.assertTrue(prop(self.monitor,"workspaceUndoAvailable"))
        self.accept(self.undo_snapshot(3))
        self.assertFalse(prop(self.monitor,"workspaceUndoAvailable"))
        self.accept(self.undo_snapshot(2))
        self.assertFalse(prop(self.monitor,"workspaceUndoAvailable"))
        self.assertTrue(move_to_workspace(self.monitor,"0xabc","hyprland:1"))
        self.acknowledge_move()
        self.accept(self.undo_snapshot(1))
        self.assertTrue(prop(self.monitor,"workspaceUndoAvailable"))
        self.accept({"version":1,"backend":"hyprland","ok":False,"error":"disconnected","sessionEpoch":1})
        self.assertFalse(prop(self.monitor,"workspaceUndoAvailable"))

    def test_auxiliary_lists_publish_only_when_their_content_changes(self):
        ws={"id":"hyprland:1","index":1,"name":"one","output":"DP-1","active":True,"focused":True}
        display={"name":"DP-1","width":1920,"height":1080,"scale":1.25,"refreshHz":60,"transform":"normal"}
        snap={**SNAPSHOT,"sessionEpoch":1,
              "capabilities":SNAPSHOT["capabilities"]+["workspace-list","display-details"],
              "workspaces":[ws],"displays":[display]}
        workspace_changes=[];display_changes=[]
        self.monitor.workspacesChanged.connect(lambda:workspace_changes.append(1))
        self.monitor.displaysChanged.connect(lambda:display_changes.append(1))
        self.accept(snap)
        self.assertEqual(len(workspace_changes),1)
        self.assertEqual(len(display_changes),1)
        self.accept({**snap,"windows":[{**ROW,"title":"new title"}]})
        self.accept({**snap,"windows":[]})
        self.assertEqual(len(workspace_changes),1)
        self.assertEqual(len(display_changes),1)
        self.accept({**snap,"workspaces":[{**ws,"name":"renamed"}]})
        self.assertEqual(len(workspace_changes),2)
        self.assertEqual(len(display_changes),1)
        self.accept({**snap,"displays":[{**display,"refreshHz":120}]})
        self.assertEqual(len(display_changes),2)
        self.accept({"version":1,"backend":"hyprland","ok":False,"error":"disconnected","sessionEpoch":1})
        self.assertEqual(prop(self.monitor,"workspaces"),[])
        self.assertEqual(prop(self.monitor,"displays"),[])
        self.assertEqual(len(display_changes),3)

    def test_app_summary_signals_only_change_with_their_own_content(self):
        changes = dict(ids=0, counts=0, attention=0)
        def changed(key):
            changes[key] += 1
        self.monitor.appIdsChanged.connect(lambda: changed("ids"))
        self.monitor.appCountsChanged.connect(lambda: changed("counts"))
        self.monitor.attentionIdsChanged.connect(lambda: changed("attention"))
        self.accept({**SNAPSHOT, "sessionEpoch":1})
        self.assertEqual(changes, dict(ids=1, counts=1, attention=0))
        # Title, focus and unrelated capabilities are still observed by
        # snapshot consumers, but must not republish running app badges.
        self.accept({**SNAPSHOT, "sessionEpoch":1, "windows":[{**ROW,"title":"new title","active":False}]})
        self.assertEqual(changes, dict(ids=1, counts=1, attention=0))
        self.assertEqual(prop(self.monitor,"windows")[0]["title"],"new title")
        self.assertEqual(prop(self.monitor,"activeAppId"),"")
        second = {**ROW,"id":"0xdef","active":False}
        self.accept({**SNAPSHOT, "sessionEpoch":1, "windows":[ROW, second]})
        self.assertEqual(changes, dict(ids=1, counts=2, attention=0))
        self.assertEqual(prop(self.monitor,"appCounts"),{"firefox":2})
        self.accept({**SNAPSHOT, "sessionEpoch":1, "windows":[ROW,{**second,"urgent":True}]})
        self.assertEqual(changes, dict(ids=1, counts=2, attention=1))
        self.assertEqual(prop(self.monitor,"attentionIds"),["firefox"])
        self.accept({**SNAPSHOT, "sessionEpoch":1, "windows":[ROW,{**second,"appId":"chat","urgent":True}]})
        self.assertEqual(changes, dict(ids=2, counts=3, attention=2))
        self.accept({"version":1,"backend":"hyprland","ok":False,"error":"disconnected","sessionEpoch":1})
        self.assertEqual(changes, dict(ids=3, counts=4, attention=3))
        self.assertEqual(prop(self.monitor,"appIds"),[])
        self.assertEqual(prop(self.monitor,"appCounts"),{})
        self.assertEqual(prop(self.monitor,"attentionIds"),[])
        # An older connection cannot republish its retired app summary.
        self.accept({**SNAPSHOT, "sessionEpoch":1})
        self.assertEqual(changes, dict(ids=3, counts=4, attention=3))
        self.accept({**SNAPSHOT, "sessionEpoch":2})
        self.assertEqual(changes, dict(ids=4, counts=5, attention=3))

    def test_idle_protocol_availability_is_independent_and_revocable(self):
        self.accept({"version":1,"kind":"display","ok":False,"displays":[],"idleInhibitAvailable":True})
        self.assertTrue(prop(self.monitor,"idleInhibitAvailable"))
        self.accept({"version":1,"kind":"display","ok":False,"displays":[],"idleInhibitAvailable":"true"})
        self.assertFalse(prop(self.monitor,"idleInhibitAvailable"))
        self.accept({"version":1,"kind":"display","ok":False,"displays":[],"idleInhibitAvailable":True})
        self.accept({"version":1,"kind":"display","ok":False,"displays":[],"outputPowerAvailable":True})
        self.assertTrue(prop(self.monitor,"outputPowerAvailable"))
        self.assertFalse(prop(self.monitor,"idleInhibitAvailable"))
        self.accept({"version":2,"kind":"display","ok":False,"displays":[],"outputPowerAvailable":True})
        self.assertFalse(prop(self.monitor,"outputPowerAvailable"))
        self.accept({"version":1,"kind":"display","ok":False,"displays":[],"idleInhibitAvailable":True,"outputPowerAvailable":True})
        self.worker.setProperty("running",False)
        self.assertFalse(prop(self.monitor,"idleInhibitAvailable"))
        self.assertFalse(prop(self.monitor,"outputPowerAvailable"))

    def test_logind_lock_requests_are_forwarded_only_when_well_formed(self):
        requests = []
        self.monitor.sessionRequested.connect(lambda request: requests.append(request))
        self.accept({"version":1,"kind":"session-request","request":"unlock"})
        self.accept({"version":1,"kind":"session-request","request":"lock"})
        for bad in ({"version":2,"kind":"session-request","request":"unlock"},
                    {"version":1,"kind":"session-request","request":"suspend"},
                    {"version":1,"kind":"session-request","request":["unlock"]},
                    {"version":1,"kind":"session-request"}):
            self.accept(bad)
        self.assertEqual(requests, ["unlock", "lock"])
        # A request is not a state: nothing about the snapshot or lifecycle changes.
        self.assertIsNone(prop(self.monitor,"sessionLifecycle"))

    def test_native_session_lifecycle_is_independent_and_cleared_on_bad_record_or_exit(self):
        lifecycle = {"version":1,"kind":"session-lifecycle","available":True,
                     "active":True,"preparingForSleep":False,"lockedHint":False}
        self.accept(lifecycle)
        expected = {"active":True,"preparingForSleep":False,"lockedHint":False}
        self.assertEqual(prop(self.monitor,"sessionLifecycle"),expected)
        self.accept({**SNAPSHOT,"sessionEpoch":1})
        self.accept({"version":1,"backend":"hyprland","ok":False,
                     "error":"window-protocol-unavailable","sessionEpoch":1})
        self.assertEqual(prop(self.monitor,"sessionLifecycle"),expected)
        self.accept({**lifecycle,"preparingForSleep":True,"lockedHint":True})
        self.assertEqual(prop(self.monitor,"sessionLifecycle"),
                         {**expected,"preparingForSleep":True,"lockedHint":True})
        self.accept({**lifecycle,"lockedHint":"true"})
        self.assertIsNone(prop(self.monitor,"sessionLifecycle"))
        self.accept(lifecycle)
        self.accept({"version":1,"kind":"session-lifecycle","available":False})
        self.assertIsNone(prop(self.monitor,"sessionLifecycle"))
        self.accept(lifecycle)
        self.worker.setProperty("running",False)
        self.assertIsNone(prop(self.monitor,"sessionLifecycle"))

    def test_display_feed_survives_window_protocol_failure_and_clears_on_daemon_exit(self):
        display={"name":"DP-1","width":1920,"height":1080,"refreshHz":60,"scale":2,
                 "transform":"normal","scaleKind":"integer-buffer"}
        self.accept({"version":1,"kind":"display","ok":True,"displays":[display]})
        self.assertFalse(prop(self.monitor,"ready"))
        self.assertEqual(prop(self.monitor,"displays"),[display])
        self.accept({**SNAPSHOT,"sessionEpoch":1})
        self.accept({"version":1,"backend":"hyprland","ok":False,
                     "error":"window-protocol-unavailable","sessionEpoch":1})
        self.assertFalse(prop(self.monitor,"ready"))
        self.assertEqual(prop(self.monitor,"displays"),[display])
        self.accept({"version":1,"kind":"display","ok":True,"displays":[{**display,"scale":1.5}]})
        self.assertEqual(prop(self.monitor,"displays"),[])
        self.accept({"version":1,"kind":"display","ok":True,"displays":[display]})
        self.worker.setProperty("running",False)
        self.assertEqual(prop(self.monitor,"displays"),[])

    def test_dock_action_rejects_retired_output(self):
        self.accept(SNAPSHOT)
        self.assertTrue(prop(self.monitor, "ready"))
        self.assertFalse(call(self.monitor, "activateApp", "firefox", None, None, "HDMI-retired"))
        self.assertEqual(prop(self.worker, "writes"), [])
        # The same observed output still dispatches exactly its own window.
        self.assertTrue(call(self.monitor, "activateApp", "firefox", None, None, "DP-1"))
        request = json.loads(prop(self.worker, "writes")[-1])
        self.assertEqual(request["targets"], [{"id": "0xabc", "appId": "firefox"}])

    def test_crash_clears_snapshot_and_never_replays_action(self):
        self.accept(SNAPSHOT)
        self.assertTrue(prop(self.monitor,"ready"))
        # Bind the action to the fixture's observed output, not a stale dock.
        self.assertTrue(call(self.monitor, "activateApp", "firefox", None, None, "DP-1"))
        self.assertEqual(len(prop(self.worker,"writes")),1)
        self.worker.setProperty("running",False)
        self.assertFalse(prop(self.monitor,"ready"))
        self.assertFalse(self.events[0][1])
        QTest.qWait(40)
        self.assertEqual(prop(self.worker,"starts"),2)
        self.accept(SNAPSHOT)
        self.assertTrue(prop(self.monitor,"ready"))
        self.assertEqual(len(prop(self.worker,"writes")),1)

    def test_timeout_and_malformed_ack_restart_without_replay(self):
        self.accept(SNAPSHOT)
        self.assertTrue(call(self.monitor,"activateApp","firefox",None,None,"DP-1"))
        QTest.qWait(70)
        self.assertEqual(prop(self.worker,"kills"),1)
        self.assertFalse(prop(self.monitor,"ready"))
        self.assertEqual(len(self.events),1)
        QTest.qWait(35)
        self.accept(SNAPSHOT)
        self.assertTrue(call(self.monitor,"activateApp","firefox",None,None,"DP-1"))
        request = json.loads(prop(self.worker,"writes")[-1])
        self.accept({"version":1,"kind":"action","backend":"hyprland","requestId":request["requestId"],"ok":True,"completed":0})
        self.assertEqual(prop(self.worker,"kills"),2)
        self.assertEqual(len(self.events),2)
        self.assertTrue(all(not e[1] for e in self.events))

    def test_radio_action_is_separate_from_compositor_and_never_replayed(self):
        self.accept(SNAPSHOT)
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":{"wifi":{"enabled":True,"name":"test"},"radioControl":True}})
        replies = []
        self.monitor.deviceActionFinished.connect(lambda owner, verb, result: replies.append((verb,result.toVariant() if hasattr(result,"toVariant") else result)))
        self.assertTrue(call(self.monitor,"canRadio","wifi"))
        self.assertTrue(call(self.monitor,"sendRadio","wifi","off",None))
        self.assertTrue(prop(self.monitor,"radioBusy"))
        self.assertFalse(call(self.monitor,"sendRadio","wifi","on",None))
        req=json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(req["kind"],"device-action")
        self.accept({"version":1,"backend":"hyprland","ok":False,"error":"disconnected"})
        self.assertTrue(prop(self.monitor,"radioBusy"))
        self.accept({"version":1,"kind":"device-action","service":"network","requestId":req["requestId"],"ok":True,"error":"","value":{"wifi":{"enabled":False,"name":""},"radioControl":True,"radioSetting":False}})
        self.assertFalse(prop(self.monitor,"radioBusy"))
        self.assertEqual(len(replies),1)
        self.assertTrue(replies[0][1]["ok"])
        self.assertFalse(prop(self.monitor,"deviceFields")["wifi"]["enabled"])
        self.assertTrue(call(self.monitor,"sendRadio","wifi","on",None))
        self.worker.setProperty("running",False)
        self.assertEqual(len(replies),2)
        self.assertFalse(replies[1][1]["ok"])
        QTest.qWait(40)
        self.assertEqual(len(prop(self.worker,"writes")),2)

    def test_secured_wifi_join_sends_the_password_once_and_never_keeps_it(self):
        secret = "correct horse 7"
        network = {"name": "Home", "bssid": "aa:bb:cc:dd:ee:0f", "signal": 80}
        replies = []
        self.monitor.deviceActionFinished.connect(lambda owner, verb, result: replies.append((verb, result.toVariant() if hasattr(result, "toVariant") else result)))
        self.accept(SNAPSHOT)
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"connectionControl":True}})
        self.assertFalse(call(self.monitor, "canRadio", "wifi-join-secure"), "an older daemon cannot join")
        self.assertFalse(call(self.monitor, "sendWifiJoin", network, secret, None))
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"connectionControl":True,"joinControl":True}})
        self.assertTrue(call(self.monitor, "canRadio", "wifi-join-secure"))
        for password in ("short", "x" * 65, "tab\there!"):
            self.assertFalse(call(self.monitor, "sendWifiJoin", network, password, None))
        self.assertFalse(call(self.monitor, "sendWifiJoin", {**network, "bssid": "--help"}, secret, None))
        self.assertEqual(prop(self.worker, "writes"), [])
        self.assertTrue(call(self.monitor, "sendWifiJoin", network, secret, None))
        self.assertFalse(call(self.monitor, "sendWifiJoin", network, secret, None), "one request at a time")
        writes = prop(self.worker, "writes")
        self.assertEqual(len(writes), 1)
        req = json.loads(writes[0])
        self.assertEqual((req["verb"], req["setting"]), ("wifi-join-secure", {"name": "Home", "bssid": "AA:BB:CC:DD:EE:0F", "password": secret}))
        slots = prop(self.monitor, "radioSlots")
        self.assertEqual(slots["network"]["setting"], {"name":"Home","bssid":"AA:BB:CC:DD:EE:0F"})
        self.assertNotIn(secret, json.dumps(slots))
        failed = {"version":1,"kind":"device-action","service":"network","requestId":req["requestId"],"ok":False,
                  "error":"wrong-password","value":{"wifi":{"enabled":True,"name":""},"radioControl":True,"joinControl":True}}
        self.accept(failed)
        self.assertFalse(prop(self.monitor, "radioBusy"))
        self.assertEqual(replies[-1][0], "wifi-join-secure")
        self.assertEqual(replies[-1][1]["error"], "wrong-password")
        self.assertIn("암호가 맞지 않습니다", replies[-1][1]["message"])
        self.assertNotIn(secret, json.dumps(replies))
        self.assertEqual(prop(self.monitor, "radioSlots"), {})
        # Success is only what the daemon observed for this very name.
        self.assertTrue(call(self.monitor, "sendWifiJoin", network, secret, None))
        req = json.loads(prop(self.worker, "writes")[-1])
        self.accept({**failed, "requestId": req["requestId"], "ok": True, "error": "", "value": {"wifi": {"enabled": True, "name": "Home"}, "joinControl": True}})
        self.assertTrue(replies[-1][1]["ok"])
        self.assertEqual(prop(self.monitor, "deviceFields")["wifi"]["name"], "Home")
        # A daemon crash fails the join and nothing is written again.
        self.assertTrue(call(self.monitor, "sendWifiJoin", network, secret, None))
        self.worker.setProperty("running", False)
        self.assertFalse(replies[-1][1]["ok"])
        QTest.qWait(40)
        self.assertEqual(len(prop(self.worker, "writes")), 3)

    def test_hidden_wifi_join_sends_name_security_and_password_once(self):
        secret = "correct horse 7"
        replies = []
        self.monitor.deviceActionFinished.connect(lambda owner, verb, result: replies.append((verb, result.toVariant() if hasattr(result, "toVariant") else result)))
        self.accept(SNAPSHOT)
        base = {"wifi":{"enabled":True,"name":""},"radioControl":True,"connectionControl":True,"joinControl":True}
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":base})
        self.assertFalse(call(self.monitor, "canRadio", "wifi-join-hidden"), "an older daemon cannot join hidden networks")
        self.assertFalse(call(self.monitor, "sendWifiHiddenJoin", {"name": "Lab", "security": "personal"}, secret, None))
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":{**base,"hiddenJoinControl":True}})
        self.assertTrue(call(self.monitor, "canRadio", "wifi-join-hidden"))
        for network, password in (({"name": "", "security": "personal"}, secret),
                                  ({"name": "가" * 11, "security": "personal"}, secret),
                                  ({"name": "bad\nname", "security": "open"}, ""),
                                  ({"name": "Lab", "security": "wep"}, secret),
                                  ({"name": "Lab", "security": "personal"}, "short"),
                                  ({"name": "Lab", "security": "open"}, secret)):
            self.assertFalse(call(self.monitor, "sendWifiHiddenJoin", network, password, None), (network, password))
        self.assertEqual(prop(self.worker, "writes"), [])
        self.assertTrue(call(self.monitor, "sendWifiHiddenJoin", {"name": "가" * 10, "security": "wpa3"}, secret, None))
        req = json.loads(prop(self.worker, "writes")[-1])
        self.assertEqual((req["verb"], req["setting"]), ("wifi-join-hidden", {"name": "가" * 10, "security": "wpa3", "password": secret}))
        slots = prop(self.monitor, "radioSlots")
        self.assertEqual(slots["network"]["setting"], {"name": "가" * 10, "security": "wpa3"})
        self.assertNotIn(secret, json.dumps(slots))
        failed = {"version":1,"kind":"device-action","service":"network","requestId":req["requestId"],"ok":False,
                  "error":"not-found","value":{**base,"hiddenJoinControl":True}}
        self.accept(failed)
        self.assertEqual(replies[-1][0], "wifi-join-hidden")
        self.assertEqual(replies[-1][1]["error"], "not-found")
        self.assertIn("이 이름의 네트워크를 찾지 못했습니다", replies[-1][1]["message"])
        self.assertNotIn(secret, json.dumps(replies))
        # An open hidden network carries no password field at all.
        self.assertTrue(call(self.monitor, "sendWifiHiddenJoin", {"name": "Cafe", "security": "open"}, "", None))
        req = json.loads(prop(self.worker, "writes")[-1])
        self.assertEqual(req["setting"], {"name": "Cafe", "security": "open"})
        self.accept({**failed, "requestId": req["requestId"], "ok": True, "error": "",
                     "value": {"wifi": {"enabled": True, "name": "Cafe"}, "hiddenJoinControl": True}})
        self.assertTrue(replies[-1][1]["ok"])
        self.assertEqual(len(prop(self.worker, "writes")), 2, "no automatic retry")

    def test_saved_vpn_rows_are_live_only_and_each_request_names_one_uuid(self):
        uuid = "0b1e8a4e-5c3d-4f6a-9b2c-1d2e3f4a5b6c"
        row = {"uuid": uuid, "name": "Home OpenVPN", "kind": "openvpn", "state": "inactive"}
        network = lambda vpn, control=True, state="inactive": {"wifi": {"enabled": True, "name": "Cafe"}, "radioControl": True,
            "connectionControl": True, "vpnControl": control, "vpn": None if vpn is None else [{**row, "state": state}]}
        replies = []
        self.monitor.deviceActionFinished.connect(lambda owner, verb, result: replies.append((verb, result.toVariant() if hasattr(result, "toVariant") else result)))
        self.accept(SNAPSHOT)
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":{"wifi":{"enabled":True,"name":""},"radioControl":True}})
        self.assertFalse(call(self.monitor, "canRadio", "vpn-connect"), "an older daemon has no VPN control")
        self.assertNotIn("vpnProfiles", prop(self.monitor, "deviceFields"))
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":network(True)})
        self.assertTrue(call(self.monitor, "canRadio", "vpn-connect"))
        self.assertTrue(call(self.monitor, "canRadio", "vpn-disconnect"))
        self.assertEqual(prop(self.monitor, "deviceFields")["vpnProfiles"], [row])
        for bad in ("Home OpenVPN", uuid.upper(), "", "--help"):
            self.assertFalse(call(self.monitor, "sendRadio", "vpn-connect", bad, None))
        self.assertEqual(prop(self.worker, "writes"), [])
        self.assertTrue(call(self.monitor, "sendRadio", "vpn-connect", uuid, None))
        self.assertFalse(call(self.monitor, "sendRadio", "vpn-disconnect", uuid, None), "one network request at a time")
        req = json.loads(prop(self.worker, "writes")[-1])
        self.assertEqual((req["kind"], req["verb"], req["setting"]), ("device-action", "vpn-connect", uuid))
        self.accept({"version":1,"kind":"device-action","service":"network","requestId":req["requestId"],"ok":False,
                     "error":"no-secrets","value":network(True)})
        self.assertFalse(prop(self.monitor, "radioBusy"))
        self.assertEqual(replies[-1][0], "vpn-connect")
        self.assertEqual(replies[-1][1]["error"], "no-secrets")
        self.assertIn("배포판의 네트워크 설정 도구", replies[-1][1]["message"])
        self.assertTrue(call(self.monitor, "sendRadio", "vpn-connect", uuid, None))
        req = json.loads(prop(self.worker, "writes")[-1])
        self.accept({"version":1,"kind":"device-action","service":"network","requestId":req["requestId"],"ok":True,
                     "error":"","value":network(True, state="active")})
        self.assertTrue(replies[-1][1]["ok"])
        self.assertEqual(prop(self.monitor, "deviceFields")["vpnProfiles"][0]["state"], "active")
        # A failed VPN read hides the rows and the control without touching Wi-Fi.
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":network(None, control=False)})
        self.assertFalse(call(self.monitor, "canRadio", "vpn-connect"))
        self.assertTrue(call(self.monitor, "canRadio", "wifi"))
        self.assertNotIn("vpnProfiles", prop(self.monitor, "deviceFields"))
        self.assertEqual(prop(self.monitor, "deviceFields")["wifi"]["name"], "Cafe")
        self.assertEqual(len(prop(self.worker, "writes")), 2)

    def test_invalid_brightness_reply_cannot_publish_success(self):
        self.accept(SNAPSHOT)
        self.accept({"version":1,"kind":"device","service":"backlight","ok":True,
                     "value":{"brightness":42,"brightnessControl":True}})
        replies = []
        self.monitor.deviceActionFinished.connect(lambda owner,verb,result:
            replies.append((verb,result.toVariant() if hasattr(result,"toVariant") else result)))
        self.assertTrue(call(self.monitor,"sendRadio","brightness","70",None))
        request = json.loads(prop(self.worker,"writes")[-1])
        self.accept({"version":1,"kind":"device-action","service":"backlight",
                     "requestId":request["requestId"],"ok":True,"error":"",
                     "value":{"brightness":None,"brightnessControl":False}})
        self.assertEqual(len(replies),1)
        self.assertFalse(replies[0][1]["ok"])
        self.assertFalse(prop(self.monitor,"radioBusy"))
        self.assertEqual(prop(self.worker,"kills"),1)
        self.assertEqual(len(prop(self.worker,"writes")),1)

    def test_bluetooth_pairing_is_capability_gated_and_independent_of_radio_actions(self):
        bt={"version":1,"kind":"device","service":"bluetooth","ok":True,
            "value":{"bluetooth":{"enabled":True},"btDevices":[],"radioControl":True,"connectionControl":True,"pairingControl":False}}
        self.accept(SNAPSHOT)
        self.accept(bt)
        self.assertFalse(prop(self.monitor,"canBtPairing"))
        self.assertFalse(call(self.monitor,"sendBtPairing","discover-start",None,None))
        self.assertEqual(prop(self.worker,"writes"),[])
        self.accept({**bt,"value":{**bt["value"],"pairingControl":True}})
        self.assertTrue(prop(self.monitor,"canBtPairing"))
        replies=[]
        self.monitor.btPairingReplied.connect(lambda owner, verb, ok, message: replies.append((verb,ok,message)))
        # A pending window action does not block pairing, and the reverse.
        self.assertTrue(self.action())
        self.assertTrue(call(self.monitor,"sendBtPairing","discover-start",None,None))
        self.assertFalse(call(self.monitor,"sendBtPairing","pair","not-an-address",None))
        self.assertFalse(call(self.monitor,"sendBtPairing","confirm","yes",None))
        request=json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(request,{"version":1,"kind":"bt-pairing-action","requestId":request["requestId"],"verb":"discover-start"})
        self.accept({"version":1,"kind":"bt-pairing","discovering":True,"pairing":None,"result":None,
                     "nearby":[{"address":"AA:BB:CC:00:00:01","name":"키보드","kind":"keyboard","signal":3}]})
        self.assertEqual(prop(self.monitor,"btPairing")["nearby"][0]["name"],"키보드")
        self.accept({"version":1,"kind":"bt-pairing-action","requestId":request["requestId"],"verb":"discover-start","ok":True,"error":""})
        self.assertEqual(replies,[("discover-start",True,"")])
        self.assertTrue(call(self.monitor,"sendBtPairing","pair","aa:bb:cc:00:00:01",None))
        pair=json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(pair["address"],"AA:BB:CC:00:00:01")
        self.accept({"version":1,"kind":"bt-pairing-action","requestId":pair["requestId"],"verb":"pair","ok":False,"error":"powered-off"})
        self.assertEqual(replies[-1],("pair",False,"블루투스가 꺼져 있습니다."))
        # Unknown or repeated replies are ignored; nothing is replayed.
        self.accept({"version":1,"kind":"bt-pairing-action","requestId":pair["requestId"],"verb":"pair","ok":True,"error":""})
        self.assertEqual(len(replies),2)
        self.assertEqual(prop(self.worker,"kills"),0)
        self.assertTrue(call(self.monitor,"sendBtPairing","cancel",None,None))
        self.worker.setProperty("running",False)
        self.assertEqual(replies[-1][0:2],("cancel",False),"a lost daemon fails pending pairing requests")
        self.assertIsNone(prop(self.monitor,"btPairing"))
        self.assertFalse(prop(self.monitor,"canBtPairing"))

    def test_malformed_bluetooth_pairing_state_restarts_without_replay(self):
        self.accept(SNAPSHOT)
        self.accept({"version":1,"kind":"device","service":"bluetooth","ok":True,
                     "value":{"bluetooth":{"enabled":True},"btDevices":[],"radioControl":True,"connectionControl":True,"pairingControl":True}})
        self.assertTrue(call(self.monitor,"sendBtPairing","discover-start",None,None))
        self.accept({"version":1,"kind":"bt-pairing","discovering":True,"nearby":[{"address":"AA:BB:CC:00:00:01","name":"","kind":"keyboard","signal":3}],"pairing":None,"result":None})
        self.assertEqual(prop(self.worker,"kills"),1)
        self.assertIsNone(prop(self.monitor,"btPairing"))
        QTest.qWait(60)
        self.assertEqual(len(prop(self.worker,"writes")),1)

    def test_backend_mismatch_invalidates_pending_window_action(self):
        self.accept(SNAPSHOT)
        self.assertTrue(call(self.monitor, "activateApp", "firefox", None, None, "DP-1"))
        request = json.loads(prop(self.worker, "writes")[-1])
        self.accept({"version":1,"backend":"ext-toplevel","ok":True,
                     "windows":[],"outputs":[],"capabilities":["window-list"]})
        self.assertFalse(prop(self.monitor,"ready"))
        self.assertEqual(prop(self.worker,"kills"),1)
        self.assertEqual(len(self.events),1)
        self.assertFalse(self.events[0][1])
        self.accept({"version":1,"kind":"action","backend":"hyprland",
                     "requestId":request["requestId"],"ok":True,"completed":1})
        self.assertEqual(len(self.events),1)
        QTest.qWait(40)
        self.accept(SNAPSHOT)
        self.assertTrue(prop(self.monitor,"ready"))
        self.assertEqual(len(prop(self.worker,"writes")),1)

    def test_reconnect_epoch_rejects_old_ack(self):
        self.accept({**SNAPSHOT, "sessionEpoch": 1})
        self.assertTrue(call(self.monitor,"activateApp","firefox",None,None,"DP-1"))
        old = json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(old["sessionEpoch"],1)
        self.accept({**SNAPSHOT, "sessionEpoch": 2})
        self.assertEqual(len(self.events),1)
        self.assertFalse(self.events[0][1])
        self.assertTrue(prop(self.monitor,"ready"))
        self.assertTrue(call(self.monitor,"activateApp","firefox",None,None,"DP-1"))
        new = json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(new["sessionEpoch"],2)
        ack = {"version":1,"kind":"action","backend":"hyprland","requestId":new["requestId"],
               "ok":True,"completed":1}
        self.accept({**ack,"sessionEpoch":1})
        self.assertTrue(prop(self.monitor,"actionBusy"))
        self.accept({**ack,"sessionEpoch":2})
        self.assertFalse(prop(self.monitor,"actionBusy"))
        self.assertEqual(len(self.events),2)
        self.assertTrue(self.events[-1][1])
        self.assertEqual(len(prop(self.worker,"writes")),2)

    def test_connection_messages_distinguish_unavailable_protocol_and_recovery(self):
        self.assertEqual(prop(self.monitor,"connectionState"),"connecting")
        self.assertTrue(prop(self.monitor,"connectionMessage"))
        self.accept({"version":1,"backend":"hyprland","ok":False,
                     "error":"window-protocol-unavailable","sessionEpoch":1})
        self.assertEqual(prop(self.monitor,"connectionState"),"unavailable")
        self.assertIn("권한",prop(self.monitor,"connectionMessage"))
        self.accept({**SNAPSHOT,"sessionEpoch":2})
        self.assertEqual(prop(self.monitor,"connectionState"),"ready")
        self.assertEqual(prop(self.monitor,"connectionMessage"),"")
        self.accept({"version":1,"backend":"hyprland","ok":False,
                     "error":"disconnected","sessionEpoch":2})
        self.assertEqual(prop(self.monitor,"connectionState"),"reconnecting")
        self.assertIn("연결",prop(self.monitor,"connectionMessage"))
        self.worker.setProperty("running",False)
        self.assertEqual(prop(self.monitor,"connectionState"),"restarting")
        QTest.qWait(40)
        self.assertEqual(prop(self.monitor,"connectionState"),"connecting")

    def test_oversized_record_is_rejected_before_parsing(self):
        self.accept(SNAPSHOT)
        call(self.monitor,"accept","x"*(8*1024*1024+1))
        self.assertFalse(prop(self.monitor,"ready"))
        self.assertEqual(prop(self.worker,"kills"),1)
        self.assertIn("크기",prop(self.monitor,"connectionMessage"))

    def test_retired_epochs_cannot_restore_snapshot_or_clear_new_connection(self):
        self.accept({**SNAPSHOT,"sessionEpoch":1})
        self.accept({"version":1,"backend":"hyprland","ok":False,"error":"disconnected","sessionEpoch":1})
        self.assertFalse(prop(self.monitor,"ready"))
        self.accept({**SNAPSHOT,"sessionEpoch":1})
        self.assertFalse(prop(self.monitor,"ready"))
        self.accept({**SNAPSHOT,"sessionEpoch":2})
        self.assertTrue(prop(self.monitor,"ready"))
        self.accept({"version":1,"backend":"hyprland","ok":False,"error":"disconnected","sessionEpoch":1})
        self.assertTrue(prop(self.monitor,"ready"))
        self.accept({**SNAPSHOT,"sessionEpoch":1})
        self.assertEqual(prop(self.monitor,"snapshot")["sessionEpoch"],2)
        self.accept(SNAPSHOT)
        self.assertFalse(prop(self.monitor,"ready"))
        self.assertEqual(prop(self.worker,"kills"),1)
        QTest.qWait(40)
        self.accept({**SNAPSHOT,"sessionEpoch":1})
        self.assertTrue(prop(self.monitor,"ready"),"new daemon process may begin at epoch one")

    def test_urgent_windows_reach_the_app_bar_and_clear_with_the_snapshot(self):
        self.assertEqual(prop(self.monitor,"attentionIds"),[])
        self.accept({**SNAPSHOT,"sessionEpoch":1,
            "windows":[ROW,{**ROW,"id":"0xdef","appId":"chat","active":False,"urgent":True}]})
        self.assertEqual(prop(self.monitor,"attentionIds"),["chat"])
        self.accept({**SNAPSHOT,"sessionEpoch":1,
            "windows":[{**ROW,"active":False},{**ROW,"id":"0xdef","appId":"chat","active":True,"urgent":True}]})
        self.assertEqual(prop(self.monitor,"attentionIds"),[])

    def test_existing_workspace_move_requires_current_window_and_destination(self):
        snapshot={**SNAPSHOT,"sessionEpoch":1,
            "capabilities":SNAPSHOT["capabilities"]+["workspace-list","workspace-focus","window-move-workspace-ref"],
            "windows":[{**ROW,"workspace":1}],
            "workspaces":[{"id":"hyprland:1","index":1,"name":"1","output":"DP-1","active":True,"focused":True},
                          {"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        self.accept(snapshot)
        for window,destination in (("0xabc","hyprland:1"),("0xabc","hyprland:3"),("0xdef","hyprland:2")):
            self.assertFalse(move_to_workspace(self.monitor,window,destination))
        self.assertTrue(move_to_workspace(self.monitor,"0xabc","hyprland:2"))
        req=json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(req["verb"],"move-workspace-ref")
        self.assertEqual(req["workspaceRef"],"hyprland:2")
        self.assertEqual(req["targets"],[{"id":"0xabc","appId":"firefox"}])
        self.assertFalse(call(self.monitor,"focusWorkspace","hyprland:2",None))
        self.accept({"version":1,"kind":"action","backend":"hyprland","sessionEpoch":1,
                     "requestId":req["requestId"],"ok":True,"completed":1})
        self.assertEqual(self.events[-1][:2],("move-workspace-ref",True))

    def test_workspace_focus_uses_existing_id_and_serializes_requests(self):
        snapshot={**SNAPSHOT,"sessionEpoch":1,"capabilities":SNAPSHOT["capabilities"]+["workspace-list","workspace-focus"],
                  "workspaces":[{"id":"hyprland:1","index":1,"name":"1","output":"DP-1","active":True,"focused":True},
                                {"id":"hyprland:2","index":2,"name":"2","output":"DP-1","active":False,"focused":False}]}
        self.accept(snapshot)
        for bad in ("hyprland:1","hyprland:3","niri:2",None):
            self.assertFalse(call(self.monitor,"focusWorkspace",bad,None))
        self.assertTrue(call(self.monitor,"focusWorkspace","hyprland:2",None))
        self.assertFalse(call(self.monitor,"focusWorkspace","hyprland:2",None))
        req=json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(req["targets"],[])
        self.assertEqual(req["workspaceRef"],"hyprland:2")
        self.assertEqual(req["sessionEpoch"],1)
        self.accept({"version":1,"kind":"action","backend":"hyprland","sessionEpoch":1,
                     "requestId":req["requestId"],"ok":True,"completed":1})
        self.assertEqual(self.events[-1][:2],("focus-workspace",True))
        self.accept({"version":1,"backend":"hyprland","ok":False,"error":"disconnected","sessionEpoch":1})
        self.assertEqual(prop(self.monitor,"workspaces"),[])
        self.assertFalse(call(self.monitor,"focusWorkspace","hyprland:2",None))

    def test_workspace_move_validates_target_and_never_writes_invalid_requests(self):
        snapshot = {**SNAPSHOT, "sessionEpoch": 1,
                    "capabilities": SNAPSHOT["capabilities"] + ["window-move-workspace"],
                    "windows": [{**ROW,"workspace":2}]}
        self.accept(snapshot)
        for target in (0, 2, 10000, "3", 1.5, None):
            self.assertFalse(call(self.monitor,"windowAction","move-workspace","0xabc",None,target))
        self.assertEqual(len(prop(self.worker,"writes")),0)
        self.assertTrue(call(self.monitor,"windowAction","move-workspace","0xabc",None,3))
        req = json.loads(prop(self.worker,"writes")[-1])
        self.assertEqual(req["workspace"],3)
        self.assertEqual(req["sessionEpoch"],1)
        self.assertEqual(req["targets"],[{"id":"0xabc","appId":"firefox"}])

    def test_window_request_epoch_retires_during_pending_publication(self):
        self.accept({**SNAPSHOT, "sessionEpoch": 1})
        invoked = []
        def replace_epoch():
            if not prop(self.monitor, "pending") or invoked:
                return
            invoked.append(True)
            self.accept({**SNAPSHOT, "sessionEpoch": 2})
        self.monitor.pendingChanged.connect(replace_epoch)
        try:
            self.assertFalse(self.action())
            self.assertEqual(prop(self.worker, "writes"), [])
            self.assertEqual(prop(self.monitor, "pending"), 0)
            self.assertEqual(prop(self.monitor, "pendingCount"), 0)
        finally:
            self.monitor.pendingChanged.disconnect(replace_epoch)
        self.assertTrue(self.action())
        self.assertEqual(json.loads(prop(self.worker, "writes")[-1])["sessionEpoch"], 2)

    def test_window_request_retirement_rejects_reentrant_pending_release(self):
        self.accept({**SNAPSHOT, "sessionEpoch": 1})
        self.assertTrue(self.action())
        pending = prop(self.monitor, "pending")
        nested = []
        def reenter():
            if not prop(self.monitor, "pending"):
                nested.append(self.action())
        self.monitor.pendingChanged.connect(reenter)
        try:
            self.accept({"version":1,"kind":"action","backend":"hyprland","sessionEpoch":1,
                         "requestId":pending,"ok":True,"completed":1})
            self.assertEqual(nested, [False])
            self.assertEqual(len(prop(self.worker, "writes")), 1)
        finally:
            self.monitor.pendingChanged.disconnect(reenter)
        self.assertTrue(self.action())
        self.assertEqual(prop(self.monitor, "pendingCount"), 1)
        self.assertEqual(len(prop(self.worker, "writes")), 2)

    def test_system_metrics_are_independent_of_diagnostics_and_clear_on_failure(self):
        self.accept(SNAPSHOT)
        reading = {"cpuPercent": 32, "memPercent": 75, "memUsedMb": 6, "memTotalMb": 8}
        record = {"version": 1, "kind": "device", "service": "system-metrics", "ok": True,
                  "value": {"systemMetrics": reading}}
        self.accept(record)
        self.assertEqual(prop(self.monitor, "deviceFields")["systemMetrics"], reading)
        self.accept({"version": 1, "kind": "device", "service": "session-services", "ok": True,
                     "value": {"sessionServices": {"available": True, "services": {
                         key: "owned" for key in ("notifications", "statusNotifierWatcher", "impanel", "fcitx5")},
                         "systemMetrics": {**reading, "cpuPercent": 2}}}})
        self.assertEqual(prop(self.monitor, "deviceFields")["systemMetrics"], reading)
        self.accept({**record, "ok": False, "value": None})
        self.assertIsNone(prop(self.monitor, "deviceFields")["systemMetrics"])
        self.assertIn("serviceDiagnostics", prop(self.monitor, "deviceFields"))
        self.accept({**record, "value": {"systemMetrics": {**reading, "cpuPercent": 101}}})
        self.assertIsNone(prop(self.monitor, "deviceFields")["systemMetrics"])
        self.accept(record)
        self.assertEqual(prop(self.monitor, "deviceFields")["systemMetrics"], reading)
        call(self.monitor, "helperStopped")
        self.assertNotIn("systemMetrics", prop(self.monitor, "deviceFields"))

    def test_invalid_device_record_clears_only_that_service(self):
        self.accept(SNAPSHOT)
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":{"wifi":{"enabled":True,"name":"test"}}})
        self.assertIn("wifi",prop(self.monitor,"deviceFields"))
        self.accept({"version":1,"kind":"device","service":"power-profiles","ok":True,
                     "value":{"powerProfile":"balanced","powerProfiles":["balanced","power-saver"],"profileControl":True}})
        self.assertTrue(call(self.monitor,"canRadio","power-profile"))
        self.accept({"version":1,"kind":"device","service":"network","ok":True,"value":{"wifi":{"enabled":1}}})
        self.assertNotIn("wifi",prop(self.monitor,"deviceFields"))
        self.assertEqual(prop(self.monitor,"deviceFields")["powerProfile"],"balanced")
        self.assertTrue(prop(self.monitor,"ready"))
        self.accept({"version":1,"kind":"device","service":"power-profiles","ok":True,
                     "value":{"powerProfile":"invalid","powerProfiles":["balanced"]}})
        self.assertNotIn("powerProfile",prop(self.monitor,"deviceFields"))
        self.assertFalse(call(self.monitor,"canRadio","power-profile"))


class MenuFocusTests(MonitorFixture):
    backend = "marshmallow"

    def setUp(self):
        super().setUp()
        self.snapshot = {**SNAPSHOT, "backend": self.backend, "sessionEpoch": 2,
                         "windows": [{**ROW, "id": "marshmallow:1", "active": False}]}
        self.accept(self.snapshot)
        self.results = self.engine.evaluate("var results = []; results")
        self.callback = self.engine.evaluate("(ok) => results.push(ok)")

    def focus(self):
        return call(self.monitor, "windowActionWithResult", "activate", "marshmallow:1",
                    None, self.callback)

    def reply(self):
        return {"version": 1, "kind": "action", "backend": self.backend, "sessionEpoch": 2,
                "requestId": prop(self.monitor, "pending"), "ok": True, "completed": 1}

    def test_only_the_matching_focus_result_settles_the_menu_request(self):
        self.assertTrue(self.focus())
        other = self.engine.evaluate("(ok) => results.push('other')")
        self.assertFalse(call(self.monitor, "windowActionWithResult", "activate",
                              "marshmallow:1", None, other))  # busy: cannot steal the receipt
        reply = self.reply()
        self.accept({**reply, "requestId": reply["requestId"] + 1})
        self.accept({**reply, "sessionEpoch": 1})
        self.accept({**reply, "backend": "hyprland"})
        self.assertEqual(self.results.toVariant(), [])
        self.accept({**reply, "ok": False, "completed": 0, "error": "window-closed"})
        self.accept(reply)
        self.assertEqual(self.results.toVariant(), [False])
        # A different surface can activate the same target with the same owner.
        self.assertTrue(call(self.monitor, "windowAction", "activate", "marshmallow:1", None, QJSValue()))
        self.accept(self.reply())
        self.assertEqual(self.results.toVariant(), [False])
        self.assertTrue(self.focus())
        self.accept(self.reply())
        self.assertEqual(self.results.toVariant(), [False, True])
        self.assertEqual([(verb, ok) for verb, ok, _ in self.events],
                         [("activate", False), ("activate", True), ("activate", True)])

    def test_invalid_focus_reply_fails_once_on_daemon_restart(self):
        self.assertTrue(self.focus())
        self.accept({**self.reply(), "completed": 0})
        self.assertEqual(self.results.toVariant(), [False])
        self.assertEqual(prop(self.worker, "kills"), 1)
        self.assertEqual(len(self.events), 1)

    def test_retired_or_timed_out_focus_does_not_report_success(self):
        self.assertTrue(self.focus())
        old = self.reply()
        self.accept({**self.snapshot, "sessionEpoch": 3})
        self.accept(old)
        self.assertEqual(self.results.toVariant(), [False])
        self.assertTrue(self.focus())
        QTest.qWait(120)
        self.assertEqual(self.results.toVariant(), [False, False])
        self.assertEqual(len(prop(self.worker, "writes")), 2)


if __name__ == "__main__":
    unittest.main()
