"""
LLM abstraction — Anthropic API or Ollama, interchangeable.

Usage:
    client = get_llm_client()
    result = client.extract(text, ResponseModel)
"""
from __future__ import annotations

import os
from typing import Any, Type, TypeVar

import instructor
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

LLM_PROVIDER   = os.getenv("LLM_PROVIDER", "anthropic").lower()   # "anthropic" | "ollama"
ANTHROPIC_KEY  = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("LLM_MODEL", "claude-haiku-4-5-20251001")
OLLAMA_URL     = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL   = os.getenv("LLM_MODEL", "llama3.2")


class _AnthropicClient:
    def __init__(self) -> None:
        from anthropic import Anthropic
        self._client = instructor.from_anthropic(Anthropic(api_key=ANTHROPIC_KEY))
        self._model  = ANTHROPIC_MODEL

    def extract(self, text: str, response_model: Type[T], system: str = "") -> T:
        kwargs: dict[str, Any] = {
            "model":          self._model,
            "max_tokens":     4096,
            "response_model": response_model,
            "messages":       [{"role": "user", "content": text}],
        }
        if system:
            kwargs["system"] = system
        return self._client.messages.create(**kwargs)

    def complete(self, messages: list[dict], max_tokens: int = 1024) -> str:
        """Plain text completion (no structured output)."""
        from anthropic import Anthropic
        resp = Anthropic(api_key=ANTHROPIC_KEY).messages.create(
            model=self._model,
            max_tokens=max_tokens,
            messages=messages,  # type: ignore[arg-type]
        )
        return next(
            (block.text for block in resp.content if hasattr(block, "text")), ""  # type: ignore[union-attr]
        )


class _OllamaClient:
    def __init__(self) -> None:
        from openai import OpenAI
        raw = OpenAI(base_url=f"{OLLAMA_URL}/v1", api_key="ollama")
        self._client = instructor.from_openai(raw)
        self._model  = OLLAMA_MODEL

    def extract(self, text: str, response_model: Type[T], system: str = "") -> T:
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": text})
        return self._client.chat.completions.create(
            model=self._model,
            response_model=response_model,
            messages=messages,
        )

    def complete(self, messages: list[dict], max_tokens: int = 1024) -> str:
        from openai import OpenAI
        resp = OpenAI(base_url=f"{OLLAMA_URL}/v1", api_key="ollama").chat.completions.create(
            model=self._model,
            max_tokens=max_tokens,
            messages=messages,
        )
        return resp.choices[0].message.content or ""


_instance: _AnthropicClient | _OllamaClient | None = None


def get_llm_client() -> _AnthropicClient | _OllamaClient:
    global _instance
    if _instance is None:
        if LLM_PROVIDER == "ollama":
            _instance = _OllamaClient()
        else:
            _instance = _AnthropicClient()
    return _instance
