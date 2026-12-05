"""API contract fixtures only; never read credentials or use a network."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mallow_agent.core import Runtime, Rejected
from mallow_agent.openai_provider import OpenAIProvider, parse_response, load_key, post, MAX_BODY
from mallow_agent.providers import ProviderError, ToolCall


def completed(*items):
    return {"status": "completed", "output": list(items)}


def call(name="theme_preview", arguments='{"material":"pearl"}'):
    return {"type": "function_call", "status": "completed", "name": name, "arguments": arguments}


def message(text):
    return {"type": "message", "status": "completed", "role": "assistant",
            "content": [{"type": "output_text", "text": text}]}


class Tests(unittest.TestCase):
    def test_payload_and_proposal_boundary(self):
        requests = []
        def transport(payload, key):
            requests.append((payload, key))
            return completed(call())
        runtime = Runtime(providers={"openai": OpenAIProvider(
            "test-model", lambda: "test-key", transport)})
        before = runtime.snapshot()
        result = runtime.chat("진주 테마", "openai")
        self.assertEqual(runtime.snapshot(), before)
        payload, key = requests[0]
        self.assertEqual(key, "test-key")
        self.assertNotIn(key, json.dumps(payload))
        self.assertFalse(payload["store"])
        self.assertFalse(payload["parallel_tool_calls"])
        self.assertEqual(payload["max_output_tokens"], 1024)
        self.assertEqual({t["name"] for t in payload["tools"]}, {"theme_get", "theme_preview"})
        self.assertEqual(payload["input"], "진주 테마")
        self.assertEqual(len(requests), 1)
        self.assertEqual(runtime.accept(result["proposal"]["id"], 0)["theme"]["material"], "pearl")

    def test_response_validation(self):
        self.assertEqual(parse_response(completed(message("안녕하세요"))).text, "안녕하세요")
        self.assertEqual(parse_response(completed(call())).call, ToolCall("theme.preview", {"material": "pearl"}))
        for item in ({"status": "incomplete"}, completed(call("shell_exec")),
                     completed(call(), call()), completed(call(arguments='{"material":"milk","material":"pearl"}')),
                     completed(call(arguments='{"a":NaN}')), completed(call(arguments='[]')),
                     completed({"type": "unexpected"}), completed(message("")),
                     completed({"type":"message","status":"completed","role":"assistant",
                                "content":[{"type":"refusal","refusal":"no"}]}, call())):
            with self.subTest(item=item), self.assertRaises(ProviderError):
                parse_response(item)

    def test_model_cannot_mutate_or_read_personal_data(self):
        runtime = Runtime(providers={"openai": OpenAIProvider(
            "test", lambda: "test-key", lambda *args: completed(call(arguments='{"memo":"x"}')))})
        with self.assertRaises(Rejected):
            runtime.chat("x", "openai")
        self.assertEqual(runtime.snapshot()["revision"], 0)

    def test_no_key_no_network(self):
        with patch("mallow_agent.openai_provider.subprocess.run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ProviderError, "credential-unavailable"):
                load_key()
        def fail():
            raise ProviderError("credential-unavailable")
        runtime = Runtime(providers={"openai": OpenAIProvider("test", fail,
            lambda *args: self.fail("must not call network"))})
        with self.assertRaisesRegex(Rejected, "credential-unavailable"):
            runtime.chat("x", "openai")

    def test_no_auto_fallback_and_bad_model(self):
        with self.assertRaises(ValueError):
            OpenAIProvider("https://elsewhere.invalid")
        runtime = Runtime(providers={"openai": OpenAIProvider("test", lambda: "test",
            lambda *args: (_ for _ in ()).throw(ProviderError("provider-rate-limit")))})
        with self.assertRaisesRegex(Rejected, "provider-rate-limit"):
            runtime.chat("x", "openai")

    def test_fixed_endpoint_and_status(self):
        for status, expected in ((200, None), (401, "provider-auth"),
                                 (429, "provider-rate-limit"), (302, "provider-rejected"),
                                 (503, "provider-network")):
            with self.subTest(status=status), patch("mallow_agent.openai_provider.http.client.HTTPSConnection") as connect:
                response = connect.return_value.getresponse.return_value.__enter__.return_value
                response.status = status
                response.read.return_value = b'{"status":"completed","output":[]}'
                if expected:
                    with self.assertRaisesRegex(ProviderError, expected):
                        post({"input":"x"}, "key")
                else:
                    self.assertEqual(post({"input":"x"}, "key")["status"], "completed")
                connect.assert_called_once_with("api.openai.com", timeout=15)
                args = connect.return_value.request.call_args.args
                self.assertEqual(args[:2], ("POST", "/v1/responses"))
                self.assertEqual(args[3]["Authorization"], "Bearer key")
                connect.return_value.close.assert_called_once()
        with patch("mallow_agent.openai_provider.http.client.HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b"x" * (MAX_BODY + 1)
            with self.assertRaisesRegex(ProviderError, "invalid-provider-reply"):
                post({}, "key")


if __name__ == "__main__":
    unittest.main()
