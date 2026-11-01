"""Talks to the local Ollama server, which runs the model on the GPU."""

from typing import Any

import ollama

from ..config import LLMConfig
from .base import LLMReply, OnText, ToolCall

GAME_KEEP_ALIVE = "1m"


class OllamaLLM:
    def __init__(self, config: LLMConfig):
        self.config = config
        self.client = ollama.Client(host=config.host)
        self.keep_alive = config.keep_alive

    def game_started(self) -> None:
        """Gives the game the GPU: frees the model now, and doesn't let it linger later."""
        self.keep_alive = GAME_KEEP_ALIVE
        try:
            self.client.generate(model=self.config.model, keep_alive=0)
        except (ConnectionError, ollama.ResponseError):
            pass  # nothing was loaded, or Ollama isn't up: no memory to free either way

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText | None = None,
    ) -> LLMReply:
        stream = self.client.chat(
            model=self.config.model,
            messages=messages,
            tools=tools or None,
            stream=True,
            think=self.config.think,
            keep_alive=self.keep_alive,
            options={
                "temperature": self.config.temperature,
                "num_ctx": self.config.context_tokens,
            },
        )
        reply = LLMReply()
        # Text arrives token by token, which is what lets TTS start speaking early later on.
        for chunk in stream:
            text = chunk.message.content or ""
            if text:
                reply.text += text
                if on_text:
                    on_text(text)
            for call in chunk.message.tool_calls or []:
                reply.tool_calls.append(
                    ToolCall(call.function.name, dict(call.function.arguments))
                )
        return reply
