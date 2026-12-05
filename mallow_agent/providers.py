"""Provider-neutral proposal boundary; adapters never execute a tool."""
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Protocol, Sequence


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: Dict[str, Any]


@dataclass(frozen=True)
class ProviderReply:
    text: str
    call: Optional[ToolCall] = None


class Provider(Protocol):
    def respond(self, prompt: str, tools: Sequence[Mapping[str, Any]],
                context: Mapping[str, Any]) -> ProviderReply:
        """Return text and at most one proposed call, never execute a tool."""
        ...


# The runtime publishes only this fixed vocabulary; no remote error text.
PROVIDER_ERRORS = frozenset(("credential-unavailable", "provider-auth",
    "provider-rate-limit", "provider-timeout", "provider-network",
    "provider-rejected", "provider-incomplete", "invalid-provider-reply"))


class ProviderError(Exception):
    def __init__(self, code):
        self.code = code if type(code) is str and code in PROVIDER_ERRORS else "provider-failed"
        super().__init__(self.code)


class MockProvider:
    """Deterministic fixture; never claims to be an LLM."""

    def respond(self, prompt, tools, context):
        names = {tool["name"] for tool in tools}
        text = prompt.casefold()
        if ("라벤더" in text or "lavender" in text) and "theme.preview" in names:
            return ProviderReply("라벤더 진주 테마 미리보기입니다.", ToolCall(
                "theme.preview", {"colorMode": "custom",
                                  "customAccent": "#A18AC6",
                                  "customTint": "#D8CBEE",
                                  "material": "pearl",
                                  "surfaceRoundness": 28,
                                  "glossStrength": 45}))
        if ("젤리" in text or "jelly" in text) and "theme.preview" in names:
            return ProviderReply("젤리 재질 미리보기입니다.", ToolCall(
                "theme.preview", {"material": "jelly", "glossStrength": 75}))
        if ("현재" in text or "current" in text) and "theme.get" in names:
            return ProviderReply("현재 가상 테마입니다.", ToolCall("theme.get", {}))
        return ProviderReply("오프라인 데모입니다. 라벤더 또는 젤리 테마를 요청해 보세요.")
