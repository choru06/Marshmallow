"""Opt-in Responses API adapter. No SDK, redirects, retries or secret logging."""
import contextlib
import http.client
import json
import re
import signal
import subprocess

from .providers import ProviderError, ProviderReply, ToolCall

HOST = "api.openai.com"
PATH = "/v1/responses"
MAX_BODY = 262144
MAX_OUTPUT = 1024
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
KEY = re.compile(r"[!-~]{1,512}")
NAMES = {"theme.get": "theme_get", "theme.preview": "theme_preview"}
INTERNAL = {value: key for key, value in NAMES.items()}
INSTRUCTIONS = (
    "You are Mallow, a desktop assistant prototype. Respond in the user's language. "
    "The supplied theme is VIRTUAL, not the live desktop. Never claim any setting "
    "was changed. You can answer, read this theme, or propose exactly one appearance "
    "patch using the provided tools. A proposal needs explicit local user approval. "
    "Do not solicit credentials or invent unsupported tools. Do not put secrets or "
    "commands in tool arguments. Do not claim to have accessed files, apps or screens."
)


def load_key():
    """Read an explicitly installed Secret Service item, not an env/config file."""
    try:
        result = subprocess.run(["secret-tool", "lookup", "service", "marshmallow-ai",
                                 "provider", "openai"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=5, check=False)
        if result.returncode != 0 or len(result.stdout) > 1024:
            raise ProviderError("credential-unavailable")
        key = result.stdout.decode("ascii").strip()
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise ProviderError("credential-unavailable") from None
    if not KEY.fullmatch(key):
        raise ProviderError("credential-unavailable")
    return key


def unique_pairs(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate")
        obj[key] = value
    return obj


def reject_constant(_):
    raise ValueError("nonfinite")


def decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ProviderError("invalid-provider-reply") from None


@contextlib.contextmanager
def deadline(seconds):
    # The CLI owns the main thread in a Linux desktop session. Never leave a
    # timer armed after returning. The optional UI also kills a stuck child.
    def expired(_signum, _frame):
        raise ProviderError("provider-timeout")
    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def post(payload, key):
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    conn = http.client.HTTPSConnection(HOST, timeout=15)
    try:
        with deadline(35):
            conn.request("POST", PATH, body, {"Authorization": "Bearer " + key,
                         "Content-Type": "application/json", "Accept": "application/json"})
            with conn.getresponse() as response:
                status = response.status
                if status in (401, 403):
                    raise ProviderError("provider-auth")
                if status == 429:
                    raise ProviderError("provider-rate-limit")
                if status >= 500:
                    raise ProviderError("provider-network")
                if status != 200:
                    raise ProviderError("provider-rejected")
                raw = response.read(MAX_BODY + 1)
                if len(raw) > MAX_BODY:
                    raise ProviderError("invalid-provider-reply")
                return decode(raw)
    except TimeoutError:
        raise ProviderError("provider-timeout") from None
    except (OSError, http.client.HTTPException):
        raise ProviderError("provider-network") from None
    finally:
        conn.close()


def parse_response(value):
    if type(value) is not dict:
        raise ProviderError("invalid-provider-reply")
    if value.get("status") != "completed":
        raise ProviderError("provider-incomplete")
    output = value.get("output")
    if type(output) is not list or len(output) > 32:
        raise ProviderError("invalid-provider-reply")
    texts = []
    call = None
    refused = False
    for item in output:
        if type(item) is not dict:
            raise ProviderError("invalid-provider-reply")
        kind = item.get("type")
        if kind == "reasoning":
            continue
        if kind == "message":
            if item.get("role") != "assistant" or item.get("status") != "completed":
                raise ProviderError("invalid-provider-reply")
            content = item.get("content")
            if type(content) is not list or len(content) > 32:
                raise ProviderError("invalid-provider-reply")
            for part in content:
                if type(part) is not dict:
                    raise ProviderError("invalid-provider-reply")
                if part.get("type") == "output_text":
                    text = part.get("text")
                elif part.get("type") == "refusal":
                    refused = True
                    text = part.get("refusal")
                else:
                    raise ProviderError("invalid-provider-reply")
                if type(text) is not str:
                    raise ProviderError("invalid-provider-reply")
                texts.append(text)
        elif kind == "function_call":
            name, arguments = item.get("name"), item.get("arguments")
            if (call is not None or item.get("status") != "completed"
                    or type(name) is not str or name not in INTERNAL
                    or type(arguments) is not str or len(arguments) > 8192):
                raise ProviderError("invalid-provider-reply")
            args = decode(arguments)
            if type(args) is not dict:
                raise ProviderError("invalid-provider-reply")
            call = ToolCall(INTERNAL[name], args)
        else:
            raise ProviderError("invalid-provider-reply")
    if refused and call is not None:
        raise ProviderError("invalid-provider-reply")
    text = "\n".join(texts)
    if len(text) > 8192 or (not text.strip() and call is None):
        raise ProviderError("invalid-provider-reply")
    if not text.strip():
        # The Responses API may emit only a call. The host presents the actual
        # diff; do not invent a second model response or make another paid call.
        text = "테마 제안이 준비되었습니다." if call.name == "theme.preview" else "현재 가상 테마입니다."
    return ProviderReply(text, call)


class OpenAIProvider:
    def __init__(self, model, key_source=load_key, transport=post):
        if type(model) is not str or not MODEL.fullmatch(model):
            raise ValueError("invalid-model")
        self.model = model
        self._key = key_source
        self._post = transport

    def respond(self, prompt, tools, context):
        functions = []
        for tool in tools:
            if tool["name"] not in NAMES:
                continue
            functions.append({"type": "function", "name": NAMES[tool["name"]],
                              "description": tool["description"],
                              "parameters": tool["parameters"], "strict": False})
        # Only the allowed appearance snapshot is transmitted, never proposal
        # IDs, credentials, history, user files or unrelated system context.
        instructions = INSTRUCTIONS + "\nCurrent virtual theme: " + json.dumps(context["theme"],
                                                                           ensure_ascii=False)
        payload = {"model": self.model, "instructions": instructions, "input": prompt,
                   "tools": functions, "parallel_tool_calls": False,
                   "store": False, "max_output_tokens": MAX_OUTPUT, "stream": False}
        key = self._key()
        if type(key) is not str or not KEY.fullmatch(key):
            raise ProviderError("credential-unavailable")
        return parse_response(self._post(payload, key))
