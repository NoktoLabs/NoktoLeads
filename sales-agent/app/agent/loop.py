"""
agent/loop.py — one lead message in, one reply out.

LESSON: The agent loop.
    1. Build the messages: system prompt + what we know about the lead + chat history + new message.
    2. Ask the model. If it asks for tools, run them, append the results, ask again.
    3. Stop when it writes a plain answer, or after MAX_TOOL_ROUNDS (a runaway loop costs money).
    4. Check the answer with the guardrails; rewrite once if needed; else send a safe fallback.
    5. Save the user message and the final reply.
Everything a real agent framework does is a version of these five steps.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from app.agent.guards import SAFE_FALLBACK, check_reply
from app.agent.prompts import SYSTEM_PROMPT, lead_context
from app.agent.tools import TOOL_SCHEMAS, ToolContext, run_tool
from app.config import settings
from app.llm import ChatModel
from app.store import Store

PAUSED_REPLY = None  # after a handoff the agent stays silent; a person replies


@dataclass
class TurnResult:
    reply: str | None
    tools_called: list[str] = field(default_factory=list)
    tool_events: list[dict] = field(default_factory=list)   # [{name, arguments, result}]
    guard_problems: list[str] = field(default_factory=list)
    used_fallback: bool = False
    paused: bool = False


class Agent:
    def __init__(self, model: ChatModel, store: Store, notify: Callable[[str], None] = print, now=None,
                 allow_draft_prices: bool | None = None):
        self.model, self.store, self.notify, self.now = model, store, notify, now
        self.allow_draft_prices = allow_draft_prices

    def start_lead(self, whatsapp: str, name: str | None = None, business_name: str | None = None,
                   url: str | None = None, audit_id: str | None = None) -> dict:
        return self.store.upsert_lead(whatsapp, name=name, business_name=business_name, url=url,
                                      audit_id=audit_id)

    def handle(self, lead_id: int, text: str) -> TurnResult:
        lead = self.store.get_lead(lead_id)
        if lead is None:
            raise KeyError(f"no lead {lead_id}")
        self.store.add_message(lead_id, "user", text)
        if lead["paused"]:
            return TurnResult(reply=PAUSED_REPLY, paused=True)

        ctx = ToolContext(store=self.store, lead_id=lead_id, audit_id=lead.get("audit_id"),
                          notify=self.notify, now=self.now, allow_draft_prices=self.allow_draft_prices)
        messages = self._messages(lead_id, lead)
        result = TurnResult(reply=None)

        reply = self._run(messages, ctx, result)
        problems = check_reply(reply or "", self.store.tool_results_text(lead_id))
        if problems:
            result.guard_problems = problems
            messages.append({"role": "assistant", "content": reply})
            messages.append({"role": "user", "content": "[GUARDRAIL - not from the lead] Rewrite your last "
                             "message. Problems: " + " ".join(problems)})
            reply = self._run(messages, ctx, result)
            if check_reply(reply or "", self.store.tool_results_text(lead_id)):
                reply, result.used_fallback = SAFE_FALLBACK, True

        result.reply = reply or SAFE_FALLBACK
        result.tools_called = list(ctx.called)
        result.paused = bool((self.store.get_lead(lead_id) or {}).get("paused"))
        self.store.add_message(lead_id, "assistant", result.reply)
        return result

    def _messages(self, lead_id: int, lead: dict) -> list[dict]:
        # history() already includes the message we just saved
        history = [{"role": m["role"], "content": m["content"]} for m in self.store.history(lead_id)]
        # One system message: some OpenAI-compatible hosts reject or drop a second one.
        system = SYSTEM_PROMPT + "\n\n" + lead_context(lead, lead.get("audit_id"))
        return [{"role": "system", "content": system}, *history]

    def _run(self, messages: list[dict], ctx: ToolContext, result: TurnResult) -> str | None:
        for _ in range(settings.max_tool_rounds):
            msg = self.model.chat(messages, TOOL_SCHEMAS)
            calls = msg.get("tool_calls") or []
            if not calls:
                return (msg.get("content") or "").strip() or None
            messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
            for call in calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = run_tool(name, args if isinstance(args, dict) else {}, ctx)
                result.tool_events.append({"name": name, "arguments": args, "result": out})
                messages.append({"role": "tool", "tool_call_id": call.get("id", name),
                                 "content": json.dumps(out, ensure_ascii=False, default=str)})
        return None  # too many tool rounds -> caller sends the fallback
