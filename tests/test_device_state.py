"""Exercise the real shared device service with deterministic process results.

Requires PySide6. Only Quickshell's Scope, Process and stdout collector are stubs;
the production DeviceState.qml, Qt bindings, timers and queued calls run unchanged.
"""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QObject, QMetaObject, Q_ARG, Q_RETURN_ARG, QUrl, QEvent, QCoreApplication, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest, QSignalSpy

ROOT = Path(__file__).resolve().parents[1]
APP = QGuiApplication.instance() or QGuiApplication([])
FULL = {"wifi": {"enabled": True, "name": "Example network"}, "dnd": {"enabled": False},
        "bluetooth": {"enabled": True}, "notifier": "Plasma", "brightness": 42,
        "sound": {"value": 38, "muted": False}}


def value(obj, name):
    result = obj.property(name)
    return result.toVariant() if hasattr(result, "toVariant") else result


def call(obj, method, *args):
    # Production BridgeProcess uses JSON.parse. PySide QVariantList/QVariantMap
    # wrapping can turn nested arrays into sequences and null into undefined.
    # Exercise the same JSON types for bridge replies, not Python conversions.
    if any(isinstance(arg, (dict, list)) for arg in args):
        method, args = "invokeJson", (method, json.dumps(args, ensure_ascii=False))
    result = QMetaObject.invokeMethod(obj, method, Q_RETURN_ARG("QVariant"),
                                     *[Q_ARG("QVariant", arg) for arg in args])
    return result.toVariant() if hasattr(result, "toVariant") else result


class DeviceStateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-device-state-")
        self.addCleanup(temporary.cleanup)
        imports = Path(temporary.name)
        quickshell = imports / "Quickshell"
        io = quickshell / "Io"
        io.mkdir(parents=True)
        (quickshell / "qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\nScope 1.0 Scope.qml\n")
        (quickshell / "Quickshell.qml").write_text(
            'pragma Singleton\nimport QtQml\nQtObject { function shellPath(path) { return "/fixture/" + path; } function env(name) { return ""; } }\n')
        (quickshell / "Scope.qml").write_text(
            'import QtQml\nQtObject { id: scope; default property list<QtObject> data; '
            'function callJson(method, payload) { return scope[method].apply(scope, JSON.parse(payload)); } }\n')
        (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nStdioCollector 1.0 StdioCollector.qml\n")
        (io / "StdioCollector.qml").write_text(
            'import QtQml\nQtObject { property string text: ""; signal streamFinished() }\n')
        (io / "Process.qml").write_text('''import QtQml
QtObject {
    property var command: []
    property var environment: ({})
    property bool running: false
    property var processId: running ? 1234 : null
    property QtObject stdout
    property int starts: 0
    property int stops: 0
    property var commands: []
    signal exited(int code, int status)
    onRunningChanged: if (running) {
        starts++;
        commands = commands.concat([command.slice()]);
    }
    function complete(payload, code, status) {
        stdout.text = payload;
        stdout.streamFinished();
        running = false;
        exited(code, status);
    }
    function signal(number) {
        stops++;
        running = false;
        exited(137, 1);
    }
}
''')
        self.warnings = []
        previous = qInstallMessageHandler(lambda kind, context, message: self.warnings.append(message))
        self.addCleanup(lambda: qInstallMessageHandler(previous))
        self.engine = QQmlEngine()
        self.engine.addImportPath(str(imports))
        self.component = QQmlComponent(self.engine)
        self.component.setData(b'''import QtQml
import "." as Shell
Shell.DeviceState {
    id: device
    function invokeJson(method, argumentsJson) {
        return device[method].apply(device, JSON.parse(argumentsJson));
    }
}''', QUrl.fromLocalFile(str(ROOT / "companion-shell/DeviceStateTestHarness.qml")))
        self.assertEqual(self.component.status(), QQmlComponent.Ready,
                         "\n".join(error.toString() for error in self.component.errors()))
        self.state = self.component.create()
        self.assertIsNotNone(self.state)
        self.engine.globalObject().setProperty("deviceStateUnderTest", self.engine.newQObject(self.state))
        self.transport = self.state.findChild(QObject, "deviceReader")
        self.assertIsNotNone(self.transport)
        self.reader = self.transport.findChild(QObject, "bridgeWorker")
        self.assertIsNotNone(self.reader)
        self.owners = [QObject(), QObject(), QObject()]
        self.assertEqual(self.reader.property("starts"), 1, "\n".join(self.warnings))
        QTest.qWait(10)
        self.assertEqual(self.reader.property("starts"), 1, "initial read must not be duplicated by a timer")
        self.assertEqual(value(self.reader, "command"), ["python3", "/fixture/bridge.py", "status"])
        self.assertEqual(value(self.reader, "environment"), {})

    def tearDown(self):
        self.state.deleteLater()
        self.component.deleteLater()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.warnings, [])

    def call_json(self, method, *args):
        # Production BridgeProcess passes JSON.parse() values. Python nested
        # QVariantLists/None may arrive as Qt sequence wrappers/undefined
        # instead of JS arrays/null, so exercise this actual JS boundary.
        encoded = ", ".join("JSON.parse(" + json.dumps(json.dumps(arg)) + ")" for arg in args)
        result = self.engine.evaluate("deviceStateUnderTest." + method + "(" + encoded + ")")
        self.assertFalse(result.isError(), result.toString())
        return result.toVariant()

    def complete(self, snapshot=None, *, code=0, status=0, raw=None, ok=True):
        payload = raw if raw is not None else json.dumps({"ok": ok, "value": snapshot})
        call(self.reader, "complete", payload, code, status)
        QTest.qWait(10)

    def initialize(self):
        self.complete(FULL)
        self.assertEqual(value(self.state, "value"), FULL)
        self.assertEqual(self.state.property("activeRead"), 0)

    def test_read_registration_does_not_erase_reentrant_mutation_refresh(self):
        self.initialize()
        tokens = []
        def mutate_during_registration():
            if self.state.property("activeRead") and not tokens:
                tokens.append(call(self.state, "beginMutation", self.owners[0]))
        self.state.activeReadChanged.connect(mutate_during_registration)
        starts = self.reader.property("starts")
        try:
            call(self.state, "refresh", True)
            self.assertEqual(len(tokens), 1)
            self.assertGreater(tokens[0], 0)
            self.assertEqual(self.reader.property("starts"), starts)
            self.assertEqual(self.state.property("activeRead"), 0)
            self.assertTrue(self.state.property("pendingFull"))
        finally:
            self.state.activeReadChanged.disconnect(mutate_during_registration)
        call(self.state, "finishMutation", tokens[0], {"ok": False})
        QTest.qWait(10)
        self.assertEqual(self.reader.property("starts"), starts + 1)
        self.complete(FULL)

    def test_full_mutation_keeps_fallback_after_native_provider_loss(self):
        self.initialize()
        self.state.setProperty("eventFields", {"wifi": FULL["wifi"]})
        token = call(self.state, "beginMutation", self.owners[0])
        self.assertGreater(token, 0)
        self.state.setProperty("eventFields", {})
        starts = self.reader.property("starts")
        call(self.state, "finishMutation", token, {"ok": True, "value": FULL})
        QTest.qWait(10)
        self.assertEqual(self.reader.property("starts"), starts + 1)
        self.assertEqual(value(self.reader, "command"), ["python3", "/fixture/bridge.py", "status"])
        self.complete(FULL)

    def test_write_lease_reserves_before_revision_signal(self):
        self.initialize()
        nested = []
        def acquire_again():
            if not nested:
                nested.append(call(self.state, "beginScopedMutation", self.owners[1], "audio"))
        self.state.revisionChanged.connect(acquire_again)
        try:
            token = call(self.state, "beginMutation", self.owners[0])
            self.assertGreater(token, 0)
            self.assertEqual(nested, [0])
            self.assertEqual(self.state.property("mutationToken"), token)
        finally:
            self.state.revisionChanged.disconnect(acquire_again)
        call(self.state, "finishMutation", token, {"ok": True, "value": FULL})
        self.assertFalse(self.state.property("mutationBusy"))

    def test_owner_disappearing_during_registration_cannot_receive_token(self):
        self.initialize()
        def retire_owner():
            call(self.state, "forget", self.owners[0])
        self.state.revisionChanged.connect(retire_owner)
        try:
            token = call(self.state, "beginScopedMutation", self.owners[0], "audio")
            self.assertEqual(token, 0)
            self.assertFalse(self.state.property("mutationBusy"))
            self.assertTrue(self.state.property("pendingFull"))
        finally:
            self.state.revisionChanged.disconnect(retire_owner)
        QTest.qWait(10)
        self.complete(FULL)

    def test_mutation_registration_rejects_nested_writers_and_owner_loss(self):
        self.initialize()
        nested = []
        def reenter():
            if not nested:
                nested.append(call(self.state, "beginScopedMutation", self.owners[1], "audio"))
        self.state.revisionChanged.connect(reenter)
        try:
            token = call(self.state, "beginMutation", self.owners[0])
        finally:
            self.state.revisionChanged.disconnect(reenter)
        self.assertGreater(token, 0)
        self.assertEqual(nested, [0])
        call(self.state, "finishMutation", token, {"ok": True, "value": FULL})
        def remove_owner():
            if self.state.property("mutationToken"):
                call(self.state, "forget", self.owners[0])
        self.state.mutationTokenChanged.connect(remove_owner)
        try:
            self.assertEqual(call(self.state, "beginMutation", self.owners[0]), 0)
        finally:
            self.state.mutationTokenChanged.disconnect(remove_owner)
        self.assertEqual(self.state.property("mutationToken"), 0)
        token = call(self.state, "beginScopedMutation", self.owners[1], "network")
        self.assertGreater(token, 0)
        call(self.state, "finishMutation", token, {"ok": True, "value": {"wifi": FULL["wifi"]}})

    def test_native_scopes_merge_only_owned_fields_and_preserve_exclusive_lease(self):
        self.initialize()
        audio = call(self.state,"beginScopedMutation",self.owners[0],"audio")
        network = call(self.state,"beginScopedMutation",self.owners[1],"network")
        self.assertGreater(audio,0)
        self.assertGreater(network,audio)
        self.assertEqual(call(self.state,"beginScopedMutation",self.owners[1],"audio"),0)
        self.assertEqual(call(self.state,"beginMutation",self.owners[0]),0)
        call(self.state,"finishMutation",network,{"ok":True,"value":{"wifi":{"enabled":False,"name":""}}})
        self.assertTrue(self.state.property("mutationBusy"))
        call(self.state,"finishMutation",audio,{"ok":True,"value":{"sound":{"value":73,"muted":False}}})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(value(self.state,"value")["wifi"]["enabled"])
        self.assertEqual(value(self.state,"value")["sound"]["value"],73)
        exclusive = call(self.state,"beginMutation",self.owners[0])
        self.assertGreater(exclusive,network)
        self.assertEqual(call(self.state,"beginScopedMutation",self.owners[1],"audio"),0)

    def test_scoped_reply_rejects_foreign_fields_and_late_tokens(self):
        self.initialize()
        audio = call(self.state,"beginScopedMutation",self.owners[0],"audio")
        network = call(self.state,"beginScopedMutation",self.owners[1],"network")
        previous = copy.deepcopy(value(self.state,"value"))
        call(self.state,"finishMutation",audio,{"ok":True,"value":{"sound":{"value":90,"muted":False},"brightness":99}})
        self.assertEqual(value(self.state,"value"),previous)
        self.assertTrue(self.state.property("mutationBusy"))
        self.assertTrue(self.state.property("stale"))
        next_audio = call(self.state,"beginScopedMutation",self.owners[0],"audio")
        self.assertGreater(next_audio,audio)
        call(self.state,"finishMutation",audio,{"ok":True,"value":{"sound":{"value":90,"muted":False}}})
        self.assertEqual(value(self.state,"value"),previous)
        call(self.state,"forget",self.owners[0])
        self.assertTrue(self.state.property("mutationBusy"))
        call(self.state,"finishMutation",network,{"ok":True,"value":{"wifi":{"enabled":False,"name":""}}})
        self.assertFalse(self.state.property("mutationBusy"))

    def test_snapshot_preserves_unknown_proto_keys_for_rejection(self):
        for payload in ({"inherited": True}, None, "ignored"):
            with self.subTest(payload=payload):
                self.assertFalse(self.call_json("validSnapshot", {**FULL, "__proto__": payload}, True))
                self.assertFalse(self.call_json("validPartial", {"brightness": 80, "__proto__": payload}))
        self.assertTrue(self.call_json("validSnapshot", FULL, True))
        self.assertTrue(self.call_json("validPartial", {"brightness": 80}))

    def test_power_profile_list_requires_unique_entries(self):
        for profiles in (["balanced", "balanced"], ["performance", "balanced", "performance"]):
            self.assertFalse(self.call_json("validPartial", {"powerProfiles": profiles}))
        self.assertTrue(self.call_json("validPartial", {"powerProfiles": ["balanced", "power-saver"]}))

    def test_wifi_disconnect_identity_requires_active_row_and_exact_format(self):
        uuid = "11111111-1111-1111-1111-111111111111"
        row = {"name": "Home", "active": True}
        self.assertTrue(self.call_json("validPartial", {"wifiList": [row]}))
        self.assertTrue(self.call_json("validPartial", {"wifiList": [{**row, "disconnectId": uuid + "@7"}]}))
        for token in (uuid, uuid + "@0", uuid + "@07", uuid + "@٧", uuid + "@7\n", None):
            with self.subTest(token=token):
                self.assertFalse(self.call_json("validPartial", {"wifiList": [{**row, "disconnectId": token}]}))
        self.assertFalse(self.call_json("validPartial", {
            "wifiList": [{**row, "active": False, "disconnectId": uuid + "@7"}]}))

    def test_native_metrics_take_priority_and_failed_observation_stays_unknown(self):
        reading = {"cpuPercent": 32, "memPercent": 75, "memUsedMb": 6, "memTotalMb": 8}
        fallback = {**reading, "cpuPercent": 9}
        self.complete({**FULL, "systemMetrics": fallback})
        self.assertEqual(value(self.state, "systemMetrics"), fallback)
        def events(fields):
            result = self.engine.evaluate("deviceStateUnderTest.eventFields = JSON.parse("
                                          + json.dumps(json.dumps(fields)) + ")")
            self.assertFalse(result.isError(), result.toString())
        diagnostics = {"systemMetrics": {**reading, "cpuPercent": 2}}
        events({"systemMetrics": reading, "serviceDiagnostics": diagnostics})
        self.assertEqual(value(self.state, "systemMetrics"), reading)
        self.assertEqual(value(self.state, "displayValue")["systemMetrics"], reading)
        events({"systemMetrics": None, "serviceDiagnostics": diagnostics})
        self.assertIsNone(value(self.state, "systemMetrics"))
        self.assertIsNone(value(self.state, "displayValue")["systemMetrics"])
        events({"serviceDiagnostics": diagnostics})
        self.assertEqual(value(self.state, "systemMetrics"), diagnostics["systemMetrics"])
        events({})
        self.assertEqual(value(self.state, "systemMetrics"), fallback)

    def test_bluetooth_battery_is_live_only_even_when_native_action_is_cached(self):
        row = {"address": "00:11:22:AA:BB:CC", "name": "Headphones", "connected": True,
               "batteryPercent": 64}
        self.complete({**FULL, "btDevices": [row]})
        cached = {key: item for key, item in row.items() if key != "batteryPercent"}
        self.assertEqual(value(self.state, "displayValue")["btDevices"], [cached])
        def events(fields):
            result = self.engine.evaluate("deviceStateUnderTest.eventFields = JSON.parse("
                                          + json.dumps(json.dumps(fields)) + ")")
            self.assertFalse(result.isError(), result.toString())
        events({"bluetooth": {"enabled": True}, "btDevices": [row]})
        self.assertEqual(value(self.state, "displayValue")["btDevices"], [row])
        events({"bluetooth": {"enabled": True}, "btDevices": [cached]})
        self.assertEqual(value(self.state, "displayValue")["btDevices"], [cached])
        events({})
        self.assertEqual(value(self.state, "displayValue")["btDevices"], [cached])

    def test_many_screens_share_one_reader_and_coalesce_refreshes(self):
        for owner in self.owners:
            call(self.state, "watch", owner, True)
        call(self.state, "watch", self.owners[0], True)
        self.assertEqual(len(value(self.state, "viewers")), 3)
        self.assertEqual(self.reader.property("starts"), 1)
        self.assertFalse(self.state.property("pendingFull"))
        self.complete(FULL)
        self.assertEqual(self.reader.property("starts"), 1)
        self.assertFalse(self.reader.property("running"))
        for owner in self.owners:
            call(self.state, "forget", owner)
        self.assertFalse(self.state.property("detailed"))

    def test_second_detailed_viewer_reuses_completed_snapshot(self):
        self.initialize()
        call(self.state, "watch", self.owners[0], True)
        self.complete(FULL)
        starts = self.reader.property("starts")
        for owner in self.owners[1:]:
            call(self.state, "watch", owner, True)
        self.assertEqual(self.reader.property("starts"), starts)
        for owner in self.owners:
            call(self.state, "forget", owner)
        call(self.state, "watch", self.owners[0], True)
        self.assertEqual(self.reader.property("starts"), starts + 1)
        self.complete(FULL)

    def test_live_skip_list_changes_only_when_provider_presence_changes(self):
        self.initialize()
        spy = QSignalSpy(self.state.liveRadiosChanged)
        def events(fields):
            result = self.engine.evaluate("deviceStateUnderTest.eventFields = JSON.parse("
                                          + json.dumps(json.dumps(fields)) + ")")
            self.assertFalse(result.isError(), result.toString())
        events({"wifi": {"enabled": True, "name": "one"},
                "sound": {"value": 20, "muted": False}})
        QTest.qWait(10)
        count = spy.count()
        self.assertGreater(count, 0)
        for level in range(21, 31):
            events({"wifi": {"enabled": True, "name": "two"},
                    "sound": {"value": level, "muted": False}})
        QTest.qWait(10)
        self.assertEqual(spy.count(), count)
        self.assertEqual(value(self.state, "liveRadios"), ["wifi", "sound"])
        events({"wifi": None})
        QTest.qWait(10)
        self.assertGreater(spy.count(), count)
        self.assertEqual(value(self.state, "liveRadios"), ["wifi"])
        self.assertEqual(value(self.reader, "command")[-2:], ["status-live", "wifi"])
        self.complete({**FULL, "wifi": None})

    def test_full_request_queued_during_glance_is_preserved(self):
        self.initialize()
        call(self.state, "refresh", False)
        self.assertEqual(value(self.reader, "command")[-1], "glance")
        call(self.state, "refresh", True)
        call(self.state, "refresh", False)
        self.complete({"wifi": {"enabled": False, "name": ""}, "dnd": {"enabled": True}})
        self.assertEqual(value(self.reader, "command")[-1], "status")
        self.assertEqual(value(self.state, "value")["sound"], FULL["sound"])
        self.assertEqual(self.reader.property("starts"), 3)
        self.complete(FULL)
        self.assertFalse(self.state.property("pending"))

    def test_mutation_invalidates_old_read_and_publishes_latest_action(self):
        self.initialize()
        call(self.state, "refresh", True)
        token = call(self.state, "beginMutation", self.owners[0])
        self.assertGreater(token, 0)
        newer = copy.deepcopy(FULL)
        newer["sound"]["value"] = 79
        call(self.state, "finishMutation", token, {"ok": True, "value": newer})
        self.assertEqual(value(self.state, "value"), newer)
        self.complete(FULL)
        self.assertEqual(value(self.state, "value"), newer)
        self.assertEqual(self.state.property("activeRead"), 0)
        self.assertFalse(self.state.property("stale"))

    def test_read_completion_during_mutation_cannot_overwrite_state(self):
        self.initialize()
        call(self.state, "refresh", False)
        token = call(self.state, "beginMutation", self.owners[0])
        self.complete({"wifi": None, "dnd": None})
        self.assertEqual(value(self.state, "value"), FULL)
        self.assertTrue(self.state.property("mutationBusy"))
        newer = copy.deepcopy(FULL)
        newer["brightness"] = 80
        call(self.state, "finishMutation", token, {"ok": True, "value": newer})
        self.assertEqual(value(self.state, "value"), newer)

    def test_partial_write_merges_only_its_fields_and_keeps_the_queued_full_read(self):
        self.initialize()
        token = call(self.state, "beginMutation", self.owners[0])
        call(self.state, "refresh", True)
        sound = {"value": 79, "muted": True}
        mic = {"available": True, "muted": True}
        call(self.state, "finishMutation", token, {"ok": True, "value": {"sound": sound, "mic": mic}})
        self.assertEqual(value(self.state, "value"), {**FULL, "sound": sound, "mic": mic})
        self.assertTrue(self.state.property("pendingFull"))
        QTest.qWait(10)
        self.assertEqual(value(self.reader, "command")[-1], "status")
        self.complete(FULL)
        self.assertEqual(value(self.state, "value"), {**FULL, "mic": mic})

    def test_standalone_idle_glance_is_skipped_when_wifi_is_live(self):
        self.initialize()
        self.state.setProperty("standaloneMode",True)
        self.state.setProperty("eventFields",{"wifi":{"enabled":True,"name":"fixture"},"sound":{"value":55,"muted":False}})
        QTest.qWait(10)
        starts=self.reader.property("starts")
        call(self.state,"refresh",False)
        self.assertEqual(self.reader.property("starts"),starts)
        call(self.state,"refresh",True)
        self.assertEqual(value(self.reader,"command")[-3:],["status-live","wifi","sound"])
        self.complete({**FULL,"wifi":None,"sound":None})
        self.assertEqual(value(self.state,"displayValue")["sound"]["value"],55)

    def test_only_the_standalone_session_reads_through_the_daemon(self):
        self.initialize()
        self.state.setProperty("daemon", "/fixture/daemon")
        # Plasma keeps the Python helper even if a daemon is configured.
        call(self.state, "refresh", True)
        self.assertEqual(value(self.reader, "command"), ["python3", "/fixture/bridge.py", "status"])
        self.complete(FULL)
        self.state.setProperty("standaloneMode", True)
        call(self.state, "refresh", True)
        self.assertEqual(value(self.reader, "command"), ["/fixture/daemon", "--device-status", "status"])
        self.complete(FULL)
        call(self.state, "refresh", False)
        self.assertEqual(value(self.reader, "command"), ["/fixture/daemon", "--device-status", "glance"])
        self.complete({"wifi": FULL["wifi"], "dnd": None})
        self.state.setProperty("eventFields", {"wifi": {"enabled": True, "name": "fixture"}})
        QTest.qWait(10)
        call(self.state, "refresh", True)
        self.assertEqual(value(self.reader, "command"), ["/fixture/daemon", "--device-status", "status", "wifi"])

    def test_live_radio_overlay_and_fallback_read(self):
        self.initialize()
        self.state.setProperty("eventFields", {"wifi": {"enabled": False, "name": ""}})
        QTest.qWait(10)
        self.assertEqual(value(self.state, "displayValue")["wifi"], {"enabled": False, "name": ""})
        call(self.state, "refresh", True)
        self.assertEqual(value(self.reader, "command")[-2:], ["status-live", "wifi"])
        # The active reduced read cannot satisfy the fallback after a disconnect.
        self.state.setProperty("eventFields", {})
        self.complete({**FULL, "wifi": None})
        QTest.qWait(10)
        self.assertEqual(value(self.reader, "command")[-1], "status")
        self.complete(FULL)
        self.assertEqual(value(self.state, "displayValue"), FULL)

    def test_radio_lists_merge_and_survive_periodic_status(self):
        self.initialize()
        fields = {"wifiList": [{"name": "집", "active": True}],
                  "btDevices": [{"address": "00:11:22:aa:bb:cc", "name": "헤드폰", "connected": False}]}
        for key, entries in fields.items():
            token = call(self.state, "beginMutation", self.owners[0])
            self.assertTrue(self.call_json("validPartial", {key: entries}))
            self.call_json("finishMutation", token, {"ok": True, "value": {key: entries}})
        self.assertEqual(value(self.state, "value"), {**FULL, **fields})
        self.assertTrue(self.call_json("validSnapshot", {**FULL, **fields}, True))
        call(self.state, "refresh", True)
        self.complete(FULL)
        self.assertEqual(value(self.state, "value"), {**FULL, **fields})
        token = call(self.state, "beginMutation", self.owners[0])
        self.call_json("finishMutation", token, {"ok": True, "value": {"wifiList": []}})
        self.assertEqual(value(self.state, "value"), {**FULL, **fields, "wifiList": []})
        call(self.state, "refresh", True)
        self.complete({**FULL, **fields})
        self.assertEqual(value(self.state, "value"), {**FULL, **fields})

    def test_malformed_radio_lists_are_rejected_as_partial_or_full(self):
        for fields in (
                {"wifiList": None}, {"wifiList": [{"name": "집", "active": "yes"}]},
                {"btDevices": [{"address": "--help", "name": "키보드", "connected": True}]},
                {"btDevices": [{"address": "00:11:22:AA:BB:CC", "name": "키보드", "connected": 1}]}):
            with self.subTest(fields=fields):
                self.assertFalse(self.call_json("validPartial", fields))
                self.assertFalse(self.call_json("validSnapshot", {**FULL, **fields}, True))
        # Explicitly present undefined must not be mistaken for omitted.
        result = self.engine.evaluate("deviceStateUnderTest.validSnapshot("
                                      + "Object.assign(JSON.parse(" + json.dumps(json.dumps(FULL))
                                      + "), {wifiList: undefined}), true)")
        self.assertFalse(result.isError(), result.toString())
        self.assertFalse(result.toBool())

    def test_full_snapshots_reject_unknown_and_invalid_optional_fields(self):
        self.initialize()
        for fields in ({"unknown": True}, {"sinks": None}, {"mic": None}, {"wifiList": None}):
            with self.subTest(fields=fields):
                self.assertFalse(call(self.state, "validSnapshot", {**FULL, **fields}, True))
        call(self.state, "refresh", True)
        self.complete({**FULL, "wifiList": None})
        self.assertTrue(self.state.property("stale"))
        self.assertEqual(value(self.state, "value"), FULL)

    def test_microphone_gain_is_optional_validated_and_replaced_by_device_removal(self):
        self.initialize()
        available = {"available": True, "muted": True, "value": 45}
        self.assertTrue(self.call_json("validPartial", {"mic": available}))
        for bad in (-1, "45", None, True):
            self.assertFalse(self.call_json("validPartial", {"mic": {**available, "value": bad}}))
        self.assertFalse(self.call_json("validPartial", {"mic": {"available": False, "muted": False, "value": 45}}))
        self.assertTrue(self.call_json("validPartial", {"mic": {"available": True, "muted": False}}))
        token = call(self.state, "beginMutation", self.owners[0])
        call(self.state, "finishMutation", token, {"ok": True, "value": {"mic": available}})
        self.assertEqual(value(self.state, "value")["mic"], available)
        call(self.state, "refresh", True)
        unavailable = {"available": False, "muted": False}
        self.complete({**FULL, "mic": unavailable})
        self.assertEqual(value(self.state, "value")["mic"], unavailable)

    def test_blocked_wifi_reply_updates_state_and_releases_the_mutation_lease(self):
        self.initialize()
        token = call(self.state, "beginMutation", self.owners[0])
        wifi = {"enabled": False, "name": "", "blocked": True}
        call(self.state, "finishMutation", token, {
            "ok": False, "error": "wifi-blocked", "message": "무선 차단", "value": {"wifi": wifi}
        })
        QTest.qWait(10)
        self.assertEqual(value(self.state, "value"), {**FULL, "wifi": wifi})
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(self.state.property("stale"))
        self.assertEqual(self.state.property("message"), "무선 차단")
        self.assertGreater(call(self.state, "beginMutation", self.owners[1]), token)

    def test_failure_keeps_controls_and_a_later_read_recovers(self):
        self.initialize()
        call(self.state, "refresh", True)
        self.complete(None, code=1, raw="helper failed")
        self.assertEqual(value(self.state, "value"), FULL)
        self.assertTrue(self.state.property("stale"))
        self.assertTrue(self.state.property("message"))
        call(self.state, "refresh", True)
        recovered = copy.deepcopy(FULL)
        recovered["brightness"] = 60
        self.complete(recovered)
        self.assertEqual(value(self.state, "value"), recovered)
        self.assertFalse(self.state.property("stale"))
        self.assertEqual(self.state.property("message"), "")

    def test_mutations_are_serialized_and_stale_tokens_are_ignored(self):
        self.initialize()
        token = call(self.state, "beginMutation", self.owners[0])
        self.assertEqual(call(self.state, "beginMutation", self.owners[1]), 0)
        call(self.state, "finishMutation", token + 100, {"ok": True, "value": FULL})
        self.assertEqual(self.state.property("mutationToken"), token)
        call(self.state, "finishMutation", token, {"ok": True, "value": FULL})
        next_token = call(self.state, "beginMutation", self.owners[1])
        self.assertGreater(next_token, token)
        call(self.state, "finishMutation", token, None)
        self.assertEqual(self.state.property("mutationToken"), next_token)

    def test_disconnected_owner_releases_its_write_and_queues_full_recovery(self):
        self.initialize()
        call(self.state, "watch", self.owners[0], True)
        token = call(self.state, "beginMutation", self.owners[0])
        call(self.state, "forget", self.owners[0])
        self.assertFalse(self.state.property("mutationBusy"))
        self.assertFalse(self.state.property("detailed"))
        self.assertTrue(self.state.property("pendingFull"))
        self.assertTrue(self.state.property("stale"))
        self.complete(FULL)  # Already-running read belongs to the previous generation.
        self.assertEqual(value(self.reader, "command")[-1], "status")
        self.complete(FULL)
        self.assertFalse(self.state.property("stale"))
        self.assertEqual(value(self.state, "value"), FULL)
        call(self.state, "finishMutation", token, None)
        self.assertFalse(self.state.property("mutationBusy"))

    def test_failed_mutation_retains_snapshot_until_full_refresh_succeeds(self):
        self.initialize()
        token = call(self.state, "beginMutation", self.owners[0])
        call(self.state, "finishMutation", token, {"ok": False})
        QTest.qWait(10)
        self.assertEqual(value(self.state, "value"), FULL)
        self.assertTrue(self.state.property("stale"))
        self.assertEqual(value(self.reader, "command")[-1], "status")
        self.complete(FULL)
        self.assertFalse(self.state.property("stale"))

    def test_invalid_full_payloads_preserve_previous_snapshot(self):
        self.initialize()
        invalid = [None, [], {}, {**FULL, "wifi": {"enabled": True}},
                   {**FULL, "brightness": -1}, {**FULL, "brightness": 101},
                   {**FULL, "sound": {"value": "38", "muted": False}},
                   {**FULL, "dnd": {"enabled": "yes"}}]
        for payload in invalid:
            with self.subTest(payload=payload):
                call(self.state, "refresh", True)
                self.complete(payload)
                self.assertEqual(value(self.state, "value"), FULL)
                self.assertTrue(self.state.property("stale"))

    def test_partial_read_cannot_corrupt_full_only_fields(self):
        self.initialize()
        call(self.state, "refresh", False)
        self.complete({"wifi": {"enabled": False, "name": ""}, "dnd": {"enabled": True},
                       "sound": "corrupted", "brightness": -5, "bluetooth": "corrupted"})
        snapshot = value(self.state, "value")
        self.assertEqual(snapshot["sound"], FULL["sound"])
        self.assertEqual(snapshot["brightness"], FULL["brightness"])
        self.assertEqual(snapshot["bluetooth"], FULL["bluetooth"])

    def test_invalid_partial_payload_preserves_previous_snapshot(self):
        self.initialize()
        for payload in ({"wifi": None}, {"wifi": "bad", "dnd": None},
                        {"wifi": None, "dnd": {"enabled": 1}}):
            with self.subTest(payload=payload):
                call(self.state, "refresh", False)
                self.complete(payload)
                self.assertEqual(value(self.state, "value"), FULL)
                self.assertTrue(self.state.property("stale"))

    def test_abnormal_exit_is_not_accepted_as_fresh_state(self):
        self.initialize()
        call(self.state, "refresh", True)
        changed = copy.deepcopy(FULL)
        changed["brightness"] = 5
        self.complete(changed, code=0, status=1)
        self.assertEqual(value(self.state, "value"), FULL)
        self.assertTrue(self.state.property("stale"))


if __name__ == "__main__":
    unittest.main()
