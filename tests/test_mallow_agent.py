"""Offline contract regression tests: no Qt, network, keys or system writes."""
import io
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mallow_agent.core import Runtime, Rejected, MAX_PENDING, RULES, MATERIALS, validate_patch
from mallow_agent.protocol import handle, serve, MAX_FRAME
from mallow_agent.providers import ProviderReply, ToolCall


class FakeProvider:
    def __init__(self, reply):
        self.reply = reply

    def respond(self, prompt, tools, context):
        # Deliberately modify copies supplied to a provider.
        tools[0]["name"] = "shell.exec"
        context["theme"]["material"] = "evil"
        return self.reply


class Tests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.runtime = Runtime(clock=lambda: self.now)

    def request(self, op, **fields):
        return handle(json.dumps({"version": 1, "id": "test", "op": op,
                                  **fields}).encode(), self.runtime)

    def propose(self):
        reply = self.request("chat", prompt="라벤더 테마")
        self.assertTrue(reply["ok"])
        return reply["result"]["proposal"]

    def test_preview_apply_undo(self):
        before = self.runtime.snapshot()
        proposal = self.propose()
        self.assertEqual(self.runtime.snapshot(), before)
        self.assertEqual(proposal["diff"]["material"], {"before": "milk", "after": "pearl"})
        applied = self.request("approval.accept", proposalId=proposal["id"], revision=0)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["result"]["theme"]["material"], "pearl")
        self.assertFalse(self.request("approval.accept", proposalId=proposal["id"], revision=1)["ok"])
        self.assertFalse(self.request("theme.undo", revision=0)["ok"])
        undo = self.request("theme.undo", revision=1)
        self.assertEqual(undo["result"]["theme"], before["theme"])
        self.assertEqual(undo["result"]["revision"], 2)

    def test_stale_concurrent_proposals(self):
        a, b = self.propose(), self.propose()
        self.assertTrue(self.request("approval.accept", proposalId=a["id"], revision=0)["ok"])
        self.assertFalse(self.request("approval.accept", proposalId=b["id"], revision=0)["ok"])
        self.assertFalse(self.request("approval.accept", proposalId=b["id"], revision=1)["ok"])

    def test_expiry_and_reject(self):
        a = self.propose()
        self.now = 120
        self.assertFalse(self.request("approval.accept", proposalId=a["id"], revision=0)["ok"])
        b = self.propose()
        self.assertTrue(self.request("approval.reject", proposalId=b["id"])["ok"])
        self.assertFalse(self.request("approval.accept", proposalId=b["id"], revision=0)["ok"])

    def test_pending_bound(self):
        for _ in range(MAX_PENDING):
            self.propose()
        self.assertEqual(self.request("chat", prompt="라벤더")["error"]["code"],
                         "too-many-proposals")
        self.now = 121
        self.propose()

    def test_strict_patch(self):
        current = self.runtime.snapshot()["theme"]
        for patch in ({"memo": "secret"}, {"reducedMotion": False}, {"material": "bogus"},
                      {"glossStrength": True}, {"surfaceRoundness": 41},
                      {"customTint": "#FFFFFF"}, {"customAccent": "#ffffff\n"},
                      {"opacityPercent": 81}, {"opacityPercent": 97}, {}, {"__proto__": {}}):
            with self.subTest(patch=patch), self.assertRaises(Rejected):
                validate_patch(patch, current)
        self.assertEqual(validate_patch({"colorMode": "custom", "customTint": "#abcdef"},
                                        current)["customTint"], "#ABCDEF")

    def test_matches_live_schema(self):
        # Fail when the QML schema changes without the AI boundary being reviewed.
        root = Path(__file__).resolve().parents[1]
        schema = (root / "companion-shell" / "SettingsSchema.js").read_text(encoding="utf-8")
        raw_materials = re.search(r"var materialIds = (\[[^\]]+\]);", schema).group(1)
        self.assertEqual(list(MATERIALS), json.loads(raw_materials))
        raw_modes = re.search(r"var colorModes = (\[[^\]]+\]);", schema).group(1)
        self.assertEqual(RULES["colorMode"]["enum"], json.loads(raw_modes))
        for key in ("opacityPercent", "glossStrength"):
            match = re.search(r"bounded\(data\." + key + r", \d+, (\d+), (\d+)\)", schema)
            self.assertEqual((RULES[key]["minimum"], RULES[key]["maximum"]),
                             tuple(map(int, match.groups())))
        match = re.search(r"bounded\(data\.surfaceRoundness, \d+, (\d+), (\d+)\)", schema)
        self.assertEqual((RULES["surfaceRoundness"]["minimum"],
                          RULES["surfaceRoundness"]["maximum"]), tuple(map(int, match.groups())))

    def test_unicode_and_output_bound(self):
        self.assertFalse(self.request("chat", prompt="\ud800")["ok"])
        runtime = Runtime(providers={"mock": FakeProvider(ProviderReply("\ud800"))})
        result = handle(b'{"version":1,"id":"x","op":"chat","prompt":"x"}', runtime)
        self.assertEqual(result["error"]["code"], "invalid-provider-reply")
        text = "🍡" * 8192
        runtime = Runtime(providers={"mock": FakeProvider(ProviderReply(text))})
        sink = io.BytesIO()
        serve(io.BytesIO(b'{"version":1,"id":"x","op":"chat","prompt":"x"}\n'), sink, runtime)
        self.assertLessEqual(len(sink.getvalue()), MAX_FRAME)
        self.assertEqual(json.loads(sink.getvalue())["result"]["text"], text)

    def test_model_cannot_approve_or_run_commands(self):
        for call in (ToolCall("approval.accept", {}), ToolCall("shell.exec", {"cmd": "id"}),
                     ToolCall("theme.apply", {}), ToolCall("theme.preview", {"memo": "x"})):
            runtime = Runtime(providers={"mock": FakeProvider(ProviderReply("x", call))})
            with self.assertRaises(Rejected):
                runtime.chat("x")
            self.assertEqual(runtime.snapshot(), self.runtime.snapshot())

    def test_provider_can_only_see_copies(self):
        runtime = Runtime(providers={"mock": FakeProvider(ProviderReply(
            "x", ToolCall("theme.get", {})))})
        result = runtime.chat("x")
        self.assertEqual(result["snapshot"]["theme"]["material"], "milk")
        self.assertEqual(runtime.hello()["tools"][0]["name"], "theme.get")

    def test_provider_error_and_unknown(self):
        class Failing:
            def respond(self, *args):
                raise RuntimeError("private credential")
        runtime = Runtime(providers={"mock": Failing()})
        result = handle(b'{"version":1,"id":"x","op":"chat","prompt":"x"}', runtime)
        self.assertEqual(result["error"]["code"], "provider-failed")
        self.assertNotIn("credential", str(result))
        self.assertFalse(self.request("chat", prompt="x", provider="unknown")["ok"])
        self.assertFalse(self.request("chat", prompt="x" * 4097)["ok"])

    def test_protocol_strict(self):
        for data in (b'{}', b'[]', b'{"id":"x","id":"y"}',
                     b'{"version":true,"id":"x","op":"hello"}',
                     b'{"version":1,"id":"x","op":"hello","extra":1}',
                     b'{"version":1,"id":"x","op":"hello","x":NaN}',
                     b'{"version":1,"id":"x","op":"shell.exec"}',
                     b'\xff', b'[' * 2000 + b']' * 2000):
            with self.subTest(data=data[:100]):
                self.assertFalse(handle(data, self.runtime)["ok"])
        self.assertFalse(self.request("approval.accept", proposalId=[], revision=0)["ok"])
        self.assertFalse(self.request("theme.undo", revision=False)["ok"])

    def test_framing_and_recovery(self):
        hello = b'{"version":1,"id":"x","op":"hello"}\n'
        sink = io.BytesIO()
        serve(io.BytesIO(b'bad\n' + hello), sink, self.runtime)
        first, second = map(json.loads, sink.getvalue().splitlines())
        self.assertFalse(first["ok"])
        self.assertTrue(second["ok"])
        for line in (b'x' * MAX_FRAME + b'\n', b'{}'):
            sink = io.BytesIO()
            serve(io.BytesIO(line + (hello if line.endswith(b'\n') else b'')), sink)
            response = json.loads(sink.getvalue())
            self.assertEqual(response["error"]["code"], "invalid-frame")

    def test_cli_smoke(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, "-B", "-m", "mallow_agent"],
                                cwd=root, input=b'{"version":1,"id":"x","op":"hello"}\n',
                                capture_output=True, timeout=5, check=True)
        self.assertEqual(result.stderr, b'')
        self.assertFalse(json.loads(result.stdout)["result"]["systemWrites"])


if __name__ == "__main__":
    unittest.main()
