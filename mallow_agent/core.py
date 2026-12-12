"""Pure in-memory policy, proposals and mock desktop state."""
import copy
import re
import secrets
import time
from dataclasses import dataclass
from typing import Dict

from .providers import MockProvider, ProviderError, ProviderReply, ToolCall

MATERIALS = ("milk", "wallpaper", "translucent", "pudding", "glass", "jelly",
             "marshmallow", "porcelain", "paper", "honey", "sorbet", "knit",
             "sticker", "pearl")
RULES = {
    "material": {"type": "string", "enum": list(MATERIALS)},
    "colorMode": {"type": "string", "enum": ["palette", "accent", "custom"]},
    "customAccent": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
    "customTint": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
    "surfaceRoundness": {"type": "integer", "minimum": 8, "maximum": 40},
    "glossStrength": {"type": "integer", "minimum": 0, "maximum": 100},
    "opacityPercent": {"type": "integer", "minimum": 82, "maximum": 96},
}
DEFAULT = {"material": "milk", "colorMode": "palette", "customAccent": "#A34F70",
           "customTint": "#F5CEDB", "surfaceRoundness": 24, "glossStrength": 60,
           "opacityPercent": 90}
TOOLS = (
    {"name": "theme.get", "description": "Read the virtual appearance.",
     "parameters": {"type": "object", "additionalProperties": False}},
    {"name": "theme.preview", "description": "Propose a virtual appearance patch; no write.",
     "parameters": {"type": "object", "minProperties": 1,
                    "additionalProperties": False, "properties": RULES}},
)
MAX_PENDING = 16
TTL = 120
MAX_UNDO = 20


class Rejected(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def validate_patch(patch, current):
    if type(patch) is not dict or not patch or set(patch) - set(RULES):
        raise Rejected("invalid-patch")
    result = {}
    for key, value in patch.items():
        rule = RULES[key]
        if rule["type"] == "integer":
            if type(value) is not int or not rule["minimum"] <= value <= rule["maximum"]:
                raise Rejected("invalid-patch")
        elif type(value) is not str:
            raise Rejected("invalid-patch")
        elif "enum" in rule and value not in rule["enum"]:
            raise Rejected("invalid-patch")
        elif "pattern" in rule:
            if not re.fullmatch(rule["pattern"], value):
                raise Rejected("invalid-patch")
            value = value.upper()
        result[key] = value
    mode = result.get("colorMode", current["colorMode"])
    if ("customTint" in result and mode != "custom") or (
            "customAccent" in result and mode == "palette"):
        raise Rejected("invalid-color-mode")
    return result


@dataclass(frozen=True)
class Proposal:
    patch: Dict
    revision: int
    expires: float


def approval_clock():
    # Linux elapsed time includes suspend; approval must expire while asleep.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class Runtime:
    """One trusted host session. Model calls never invoke commit or undo."""

    def __init__(self, providers=None, clock=approval_clock):
        self._providers = {"mock": MockProvider()} if providers is None else dict(providers)
        self._clock = clock
        self._theme = dict(DEFAULT)
        self._revision = 0
        self._pending = {}
        self._undo = []

    def hello(self):
        return {"mode": "offline-reference" if set(self._providers) == {"mock"} else "connected-preview", "providers": sorted(self._providers),
                "tools": copy.deepcopy(TOOLS), "systemWrites": False}

    def snapshot(self):
        return {"theme": dict(self._theme), "revision": self._revision}

    def _prune(self):
        now = self._clock()
        self._pending = {key: p for key, p in self._pending.items()
                         if p.expires > now and p.revision == self._revision}

    def _proposal(self, patch):
        patch = validate_patch(patch, self._theme)
        patch = {k: v for k, v in patch.items() if self._theme[k] != v}
        if not patch:
            raise Rejected("no-change")
        self._prune()
        if len(self._pending) >= MAX_PENDING:
            raise Rejected("too-many-proposals")
        token = secrets.token_urlsafe(24)
        self._pending[token] = Proposal(dict(patch), self._revision, self._clock() + TTL)
        return {"id": token, "baseRevision": self._revision, "expiresInSeconds": TTL,
                "diff": {k: {"before": self._theme[k], "after": v} for k, v in patch.items()}}

    def chat(self, prompt, provider="mock"):
        if type(prompt) is not str or not prompt.strip() or len(prompt) > 4096:
            raise Rejected("invalid-prompt")
        try:
            prompt.encode("utf-8")
        except UnicodeError:
            raise Rejected("invalid-prompt") from None
        if type(provider) is not str or provider not in self._providers:
            raise Rejected("provider-unavailable")
        try:
            reply = self._providers[provider].respond(
                prompt, copy.deepcopy(TOOLS), self.snapshot())
        except ProviderError as exc:
            raise Rejected(exc.code) from None
        except Exception:
            raise Rejected("provider-failed") from None
        if (not isinstance(reply, ProviderReply) or type(reply.text) is not str
                or len(reply.text) > 8192):
            raise Rejected("invalid-provider-reply")
        # Reject unpaired surrogates from a provider before mutating proposal state.
        try:
            reply.text.encode("utf-8")
        except UnicodeError:
            raise Rejected("invalid-provider-reply") from None
        result = {"provider": provider, "text": reply.text}
        call = reply.call
        if call is None:
            return result
        if (not isinstance(call, ToolCall) or type(call.name) is not str
                or type(call.arguments) is not dict):
            raise Rejected("invalid-tool-call")
        if call.name == "theme.get":
            if call.arguments:
                raise Rejected("invalid-tool-call")
            result["snapshot"] = self.snapshot()
        elif call.name == "theme.preview":
            result["proposal"] = self._proposal(call.arguments)
        else:
            raise Rejected("tool-denied")
        return result

    def _check_revision(self, revision):
        if type(revision) is not int or revision != self._revision:
            raise Rejected("stale-revision")

    def accept(self, proposal_id, revision):
        if type(proposal_id) is not str:
            raise Rejected("invalid-proposal-id")
        self._check_revision(revision)
        self._prune()
        p = self._pending.pop(proposal_id, None)
        if p is None:
            raise Rejected("proposal-unavailable")
        patch = validate_patch(p.patch, self._theme)
        # Validation may span suspend or the last part of the lease. Retire
        # this proposal without touching revision, undo or other proposals.
        if self._clock() >= p.expires:
            raise Rejected("proposal-unavailable")
        self._undo.append(dict(self._theme))
        self._undo = self._undo[-MAX_UNDO:]
        self._theme.update(patch)
        self._revision += 1
        self._pending.clear()
        return self.snapshot()

    def reject(self, proposal_id):
        if type(proposal_id) is not str:
            raise Rejected("invalid-proposal-id")
        self._prune()
        if self._pending.pop(proposal_id, None) is None:
            raise Rejected("proposal-unavailable")
        return {"rejected": True}

    def undo(self, revision):
        self._check_revision(revision)
        if not self._undo:
            raise Rejected("nothing-to-undo")
        self._theme = self._undo.pop()
        self._revision += 1
        self._pending.clear()
        return self.snapshot()
