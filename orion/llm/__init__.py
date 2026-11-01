from ..config import LLMConfig
from .base import LLM, LLMReply, OnText, ToolCall
from .ollama_backend import OllamaLLM

__all__ = ["LLM", "LLMReply", "OnText", "ToolCall", "create_llm"]


def create_llm(config: LLMConfig) -> LLM:
    # New backends get added here; the agent loop stays the same.
    return OllamaLLM(config)
