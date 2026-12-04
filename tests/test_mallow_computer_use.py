"""Computer-use contract tests: synthetic workspace only, no system control."""
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mallow_agent.computer_use import FixtureDesktop, HISTORY, handle, serve
from mallow_agent.protocol import MAX_FRAME
from mallow_agent.core import Runtime


class Tests(unittest.TestCase):
    def setUp(self):
        self.desktop = FixtureDesktop()
        self.session = self.desktop.hello()["sessionId"]

    def request(self, op, **fields):
        return handle(json.dumps({"version": 1, "id": "test", "op": op,
                                  **fields}).encode(), self.desktop)

    def observe(self, **fields):
        result = self.request("observe", **fields)
        self.assertTrue(result["ok"], result)
        return result["result"]

    def act(self, name, action, rev, **fields):
        return self.request("act", sessionId=self.session, revision=rev,
                            nodeId=self.session + ":" + name, action=action, **fields)

    def open_controls(self):
        result = self.act("controls", "invoke", 0)
        self.assertTrue(result["ok"])
        return result["result"]["observation"]

    def test_capabilities_and_provider_separation(self):
        hello = self.desktop.hello()
        self.assertEqual(hello["mode"], "semantic-fixture")
        for capability in ("realDesktop", "screenCapture", "coordinateInput", "externalIO"):
            self.assertIs(hello["capabilities"][capability], False)
        self.assertNotIn("computer.act", [t["name"] for t in Runtime().hello()["tools"]])
        self.assertNotIn("computer_use", Runtime().hello()["providers"])

    def test_full_task_and_deltas(self):
        base = self.observe()
        self.assertEqual(base["kind"], "full")
        self.assertEqual(len(base["nodes"]), 1)
        delta = self.open_controls()
        self.assertEqual(delta["kind"], "delta")
        self.assertEqual(delta["baseRevision"], 0)
        self.assertEqual(len(delta["nodes"]), 6)
        self.assertTrue(self.act("dnd", "toggle", 1)["ok"])
        self.assertTrue(self.act("brightness", "setValue", 2, value=40)["ok"])
        self.assertTrue(self.act("minutes", "setValue", 3, value=50)["ok"])
        self.assertTrue(self.act("start", "invoke", 4)["ok"])
        current = self.observe()
        by_name = {n["name"]: n for n in current["nodes"]}
        self.assertTrue(by_name["방해 금지"]["checked"])
        self.assertEqual(by_name["밝기"]["value"], 40)
        self.assertEqual(by_name["타이머 분"]["value"], 50)
        self.assertFalse(by_name["타이머 시작"]["enabled"])
        self.assertTrue(by_name["타이머 취소"]["enabled"])
        self.assertEqual(self.observe(sinceRevision=5)["nodes"], [])
        self.assertTrue(self.act("cancel", "invoke", 5)["ok"])
        closed = self.act("controls", "invoke", 6)["result"]["observation"]
        self.assertEqual(len(closed["removed"]), 5)
        self.assertEqual(len(self.observe()["nodes"]), 1)

    def test_stale_replay_and_failed_mutation(self):
        self.open_controls()
        before = self.observe()
        for result in (self.act("dnd", "toggle", 0),
                       self.act("dnd", "invoke", 1),
                       self.act("brightness", "setValue", 1, value=True),
                       self.act("brightness", "setValue", 1, value=101),
                       self.act("brightness", "setValue", 1),
                       self.act("dnd", "toggle", 1, value=None),
                       self.act("hidden", "invoke", 1),
                       self.act("dnd", "toggle", True)):
            self.assertFalse(result["ok"], result)
        self.assertEqual(self.observe(), before)
        self.assertTrue(self.act("dnd", "toggle", 1)["ok"])
        self.assertEqual(self.act("dnd", "toggle", 1)["error"]["code"], "stale-revision")
        self.assertTrue(self.act("brightness", "setValue", 2, value=60)["ok"])
        self.assertEqual(self.observe()["revision"], 3)

    def test_visibility_and_disabled_actions(self):
        self.assertEqual(self.act("dnd", "toggle", 0)["error"]["code"], "node-unavailable")
        self.open_controls()
        self.assertEqual(self.act("cancel", "invoke", 1)["error"]["code"], "node-disabled")
        self.assertTrue(self.act("start", "invoke", 1)["ok"])
        self.assertEqual(self.act("minutes", "setValue", 2, value=5)["error"]["code"], "node-disabled")

    def test_session_scope_and_revocation(self):
        other = FixtureDesktop()
        self.assertNotEqual(other.hello()["sessionId"], self.session)
        node = other.observe()["nodes"][0]["id"]
        result = self.request("act", sessionId=self.session, revision=0, nodeId=node, action="invoke")
        self.assertEqual(result["error"]["code"], "node-unavailable")
        result = self.request("act", sessionId=other.hello()["sessionId"], revision=0,
                              nodeId=self.session + ":controls", action="invoke")
        self.assertEqual(result["error"]["code"], "wrong-session")
        self.assertTrue(self.request("close", sessionId=self.session)["ok"])
        self.assertEqual(self.request("observe")["error"]["code"], "session-closed")
        self.assertEqual(self.act("controls", "invoke", 0)["error"]["code"], "session-closed")

    def test_history_bound(self):
        self.open_controls()
        for revision in range(1, HISTORY + 2):
            self.assertTrue(self.act("dnd", "toggle", revision)["ok"])
        self.assertEqual(self.observe(sinceRevision=0)["kind"], "full")
        self.assertEqual(self.observe(sinceRevision=HISTORY)["kind"], "delta")
        for bad in (None, True, -1, 99999, "1"):
            self.assertFalse(self.request("observe", sinceRevision=bad)["ok"])

    def test_protocol_and_frame_limits(self):
        for line in (b'{"version":1,"id":"x","id":"y","op":"hello"}',
                     b'{"version":true,"id":"x","op":"hello"}',
                     b'{"version":1,"id":"x","op":"observe","scope":"real"}',
                     b'{"version":1,"id":"x","op":"shell.exec"}',
                     b'{"version":1,"id":"x","op":"observe","sinceRevision":NaN}'):
            self.assertFalse(handle(line, self.desktop)["ok"])
        sink = io.BytesIO()
        serve(io.BytesIO(b"x" * MAX_FRAME + b"\n"), sink)
        self.assertEqual(json.loads(sink.getvalue())["error"]["code"], "invalid-frame")

    def test_cli(self):
        result = subprocess.run([sys.executable, "-B", "-m", "mallow_agent.computer_use"],
                                cwd=Path(__file__).resolve().parents[1],
                                input=b'{"version":1,"id":"a","op":"hello"}\n'
                                      b'{"version":1,"id":"b","op":"observe"}\n',
                                capture_output=True, timeout=5, check=True)
        self.assertEqual(result.stderr, b"")
        hello, observation = map(json.loads, result.stdout.splitlines())
        self.assertEqual(hello["result"]["sessionId"], observation["result"]["sessionId"])


if __name__ == "__main__":
    unittest.main()
