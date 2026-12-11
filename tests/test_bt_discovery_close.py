# SPDX-License-Identifier: MIT
"""Discovery ownership against the production QML monitor and fake daemon."""
import json
import unittest

from PySide6.QtCore import QObject
import test_standalone_monitor as fixture


class DiscoveryCloseTests(unittest.TestCase):
    setUp = fixture.MonitorTests.setUp
    tearDown = fixture.MonitorTests.tearDown
    accept = fixture.MonitorTests.accept

    def start(self, owner, verb="discover-start", arg=None):
        self.monitor.setProperty("radioControls", {"bluetoothPairing": True})
        self.assertTrue(fixture.call(self.monitor, "sendBtPairing", verb, arg, owner))
        return json.loads(fixture.prop(self.worker, "writes")[-1])

    def close(self, owner):
        fixture.call(self.monitor, "releaseBtSession", owner)

    def reply(self, request, ok=True):
        self.accept({**request, "ok": ok, "error": "" if ok else "busy"})

    def state(self, discovering=True, pairing=None):
        self.accept({"version": 1, "kind": "bt-pairing", "discovering": discovering,
                     "pairing": pairing, "nearby": [], "result": None})

    def verbs(self):
        return [json.loads(line)["verb"] for line in fixture.prop(self.worker, "writes")]

    def test_immediate_close_waits_for_start_success_once(self):
        owner, other = QObject(), QObject()
        start = self.start(owner)
        self.close(owner)
        self.close(other)
        self.state()
        self.close(owner)
        self.assertEqual(self.verbs(), ["discover-start"])
        self.reply(start)
        self.reply(start)
        self.close(owner)
        self.assertEqual(self.verbs(), ["discover-start", "discover-stop"])

    def test_failed_start_and_daemon_exit_retire_close(self):
        owner = QObject()
        failed = self.start(owner)
        self.close(owner)
        self.reply(failed, False)
        self.assertIsNone(fixture.prop(self.monitor, "btPairingOwner"))
        lost = self.start(owner)
        self.close(owner)
        self.worker.setProperty("running", False)
        fixture.call(self.monitor, "startHelper")
        new = self.start(owner)
        self.reply(lost)
        self.state()
        self.reply(new)
        self.assertEqual(self.verbs(), ["discover-start"] * 3)

    def check_new_request(self, same_owner, succeeds):
        owner = QObject()
        other = owner if same_owner else QObject()
        first = self.start(owner)
        if same_owner:
            self.close(owner)
        second = self.start(other)
        if not same_owner:
            self.close(owner)
        self.state()
        self.reply(first)
        self.assertEqual(self.verbs(), ["discover-start"] * 2)
        self.reply(second, succeeds)
        if succeeds:
            self.close(QObject() if same_owner else owner)
            self.assertEqual(self.verbs(), ["discover-start"] * 2)
            self.close(other)
        self.assertEqual(self.verbs(), ["discover-start", "discover-start", "discover-stop"])

    def test_new_request_on_reopened_screen(self):
        self.check_new_request(True, True)

    def test_other_screen_takes_ownership(self):
        self.check_new_request(False, True)

    def test_failed_takeover_releases_previous_closed_owner(self):
        self.check_new_request(False, False)

    def test_new_pairing_keeps_its_prompt_until_its_owner_closes(self):
        first, second = QObject(), QObject()
        start = self.start(first)
        self.close(first)
        pair = self.start(second, "pair", "AA:BB:CC:00:00:01")
        self.state()
        self.reply(start)
        self.state(False, {"address": pair["address"], "name": "Keyboard", "phase": "confirm", "passkey": "123456"})
        self.reply(pair)
        self.close(first)
        self.assertEqual(self.verbs(), ["discover-start", "pair"])
        self.close(second)
        self.assertEqual(self.verbs(), ["discover-start", "pair", "cancel"])


if __name__ == "__main__":
    unittest.main()
