"""The interface every LLM backend implements, so the agent never depends on one provider."""

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

OnText = Callable[[str], None]


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLM(Protocol):
    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText | None = None,
    ) -> LLMReply:
        """Send the conversation and return one reply, streaming text to on_text."""
        ...
