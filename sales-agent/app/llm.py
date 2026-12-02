"""
llm.py — one function that talks to any OpenAI-compatible chat API, with tools.

LESSON: Tool calling, in one paragraph.
You send the model the conversation PLUS a list of tools (name, description,
JSON-schema of arguments). Instead of answering, the model may reply
"call get_price_tiers with {service: 'website'}". YOUR code runs that function
and sends the result back as a `tool` message. The model then either calls
another tool or writes the final answer. The model never runs anything itself;
it only asks. That is why we can control exactly what it can touch.

Gemini, Llama 4 on DeepInfra/Together/OpenRouter, OpenAI and Claude-compatible
gateways all speak this same format, so switching model = changing .env.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Protocol

from app.config import settings


class LLMError(Exception):
    pass


class ChatModel(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        """Return the assistant message: {"content": str | None, "tool_calls": [...]}."""


class OpenAICompatible:
    def __init__(self, base_url: str | None = None, model: str | None = None,
                 api_key: str | None = None, timeout_s: float | None = None,
                 temperature: float | None = None):
        self.base_url = (base_url or settings.llm_base_url).rstrip("/")
        self.model = model or settings.llm_model
        self.api_key = api_key if api_key is not None else settings.llm_api_key
        self.timeout_s = timeout_s or settings.llm_timeout_s
        self.temperature = settings.llm_temperature if temperature is None else temperature
        if not self.api_key:
            raise LLMError("LLM_API_KEY is empty. Put your key in .env (or run the chat with --fake).")

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        body: dict[str, Any] = {"model": self.model, "messages": messages,
                                "temperature": self.temperature}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=data, method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"})

        # LESSON: retry only what is worth retrying. 429 (rate limit) and 5xx
        # (their server) often clear in a second; 400/401 are our bug, so fail fast.
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:500]
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise LLMError(f"LLM HTTP {e.code}: {detail}") from e
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise LLMError(f"LLM unreachable: {e}") from e

        try:
            msg = payload["choices"][0]["message"]
        except (KeyError, IndexError) as e:
            raise LLMError(f"Unexpected LLM response: {str(payload)[:300]}") from e
        return {"content": msg.get("content"), "tool_calls": msg.get("tool_calls") or []}


class ScriptedModel:
    """A fake model for tests and `--fake` mode: returns pre-written replies in order.

    Each step is either a string (final answer) or a list of (tool_name, arguments)
    tuples (the model asking for tools). Lets us test the agent loop with no API key.
    """

    def __init__(self, steps: list[Any]):
        self.steps = list(steps)
        self.seen: list[list[dict]] = []

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        self.seen.append([dict(m) for m in messages])
        if not self.steps:
            return {"content": "Sorry, I lost my train of thought. Could you say that again?", "tool_calls": []}
        step = self.steps.pop(0)
        if isinstance(step, str):
            return {"content": step, "tool_calls": []}
        calls = [{"id": f"call_{len(self.seen)}_{i}", "type": "function",
                  "function": {"name": name, "arguments": json.dumps(args)}}
                 for i, (name, args) in enumerate(step)]
        return {"content": None, "tool_calls": calls}
