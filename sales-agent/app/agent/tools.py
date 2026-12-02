"""
agent/tools.py — the seven things the agent is allowed to do.

LESSON: A tool's description is a prompt.
The model decides which tool to call by reading these descriptions, so they say
WHEN to use the tool, not just what it does. Arguments are a JSON schema; keep
them few and typed, and validate them here, because the model can and will send
odd values ("next Tuesday-ish").

Every tool returns plain JSON-able data, and every call is logged in the
`tool_calls` table, which the price guardrail and the evals read.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from app import slots
from app.auditor import AuditNotFound, get_audit_summary
from app.pricing import price_tiers
from app.rag.search import search
from app.store import STAGES, Store


@dataclass
class ToolContext:
    store: Store
    lead_id: int
    audit_id: str | None = None
    notify: Callable[[str], None] = lambda msg: None   # how a handoff reaches Jay (print, WhatsApp, email)
    now: Any = None                                    # fixed clock for tests and evals
    allow_draft_prices: bool | None = None             # None = use the .env setting
    called: list[str] = field(default_factory=list)


def _schema(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


TOOL_SCHEMAS = [
    _schema("get_audit",
            "Get this lead's website audit: score out of 100, grade and the top problems with fixes. "
            "Call it before talking about their website's problems. Never describe an audit without calling this.",
            {"audit_id": {"type": "string", "description": "Leave empty to use the lead's own audit."}}, []),
    _schema("search_knowledge",
            "Search Nokto's own documents (services, FAQ, past work, process). Call it before answering any "
            "question about what Nokto does, how it works, timelines, payment, ownership or past projects. "
            "If nothing relevant comes back, say you'll check with the team instead of guessing.",
            {"query": {"type": "string", "description": "The lead's question in a few words."}}, ["query"]),
    _schema("get_price_tiers",
            "Get Nokto's starting prices for one service. The ONLY allowed source of any price. "
            "If it returns available=false, do not give any number; offer a call instead.",
            {"service": {"type": "string",
                         "description": "One of: website, ecommerce, app, branding, ai video, growth."}},
            ["service"]),
    _schema("check_slots",
            "List free 15-minute call slots with Nokto (India time). Call it before offering times, "
            "and only offer the times it returns.",
            {}, []),
    _schema("book_call",
            "Book a call in one of the slots check_slots returned, after the lead has picked one. "
            "Pass the slot's `start` value exactly.",
            {"slot_start": {"type": "string", "description": "ISO start time from check_slots."}},
            ["slot_start"]),
    _schema("update_lead",
            "Save what you learned about the lead. Call it whenever they tell you their need, budget, "
            "timeline or who decides, and when the conversation moves to a new stage.",
            {"stage": {"type": "string", "enum": list(STAGES)},
             "need": {"type": "string", "description": "What they want built or fixed."},
             "budget": {"type": "string", "description": "Budget range in their words."},
             "timeline": {"type": "string", "description": "When they want it."},
             "decider": {"type": "string", "description": "Who makes the decision."},
             "business_name": {"type": "string"},
             "notes": {"type": "string", "description": "Anything else worth knowing."}}, []),
    _schema("handoff_to_human",
            "Pass this lead to a person at Nokto and stop replying yourself. Use it when the lead asks for "
            "a person, is upset, wants a custom quote or a large project, asks something the documents don't "
            "cover twice in a row, or wants a discount.",
            {"reason": {"type": "string", "enum": ["asked_for_person", "upset", "custom_quote",
                                                   "large_project", "unanswered", "discount", "other"]},
             "summary": {"type": "string", "description": "Two lines for Nokto: who they are and what they want."}},
            ["reason", "summary"]),
]

TOOL_NAMES = [t["function"]["name"] for t in TOOL_SCHEMAS]


def run_tool(name: str, args: dict, ctx: ToolContext) -> Any:
    ctx.called.append(name)
    try:
        result = _dispatch(name, args or {}, ctx)
    except Exception as e:  # a tool error goes back to the model as data, it never crashes the chat
        result = {"error": f"{type(e).__name__}: {e}"}
    ctx.store.log_tool_call(ctx.lead_id, name, args or {}, result)
    return result


def _dispatch(name: str, args: dict, ctx: ToolContext) -> Any:
    if name == "get_audit":
        audit_id = args.get("audit_id") or ctx.audit_id
        if not audit_id:
            return {"error": "This lead has no audit."}
        try:
            return get_audit_summary(audit_id)
        except AuditNotFound:
            return {"error": f"No audit with id {audit_id}."}

    if name == "search_knowledge":
        results = search(str(args.get("query", "")), k=3)
        return {"results": results} if results else {"results": [], "note": "Nothing in Nokto's documents matches."}

    if name == "get_price_tiers":
        return price_tiers(str(args.get("service", "")), allow_draft=ctx.allow_draft_prices)

    if name == "check_slots":
        return {"timezone": "India (IST)", "slots": slots.free_slots(ctx.store, now=ctx.now)}

    if name == "book_call":
        result = slots.book(ctx.store, ctx.lead_id, str(args.get("slot_start", "")), now=ctx.now)
        if result.get("ok"):
            ctx.store.update_lead(ctx.lead_id, stage="booked")
            lead = ctx.store.get_lead(ctx.lead_id) or {}
            ctx.notify(f"Call booked: {lead.get('name') or lead.get('whatsapp')} at {result['label']}")
        return result

    if name == "update_lead":
        lead = ctx.store.update_lead(ctx.lead_id, **{k: v for k, v in args.items() if isinstance(v, str)})
        return {"ok": True, "stage": lead["stage"]}

    if name == "handoff_to_human":
        reason, summary = str(args.get("reason", "other")), str(args.get("summary", ""))
        handoff_id = ctx.store.add_handoff(ctx.lead_id, reason, summary)
        ctx.store.update_lead(ctx.lead_id, stage="handoff")
        ctx.store.set_paused(ctx.lead_id, True)
        lead = ctx.store.get_lead(ctx.lead_id) or {}
        ctx.notify(f"HANDOFF ({reason}) {lead.get('name') or ''} {lead.get('whatsapp')}: {summary}")
        return {"ok": True, "handoff_id": handoff_id,
                "tell_lead": "Someone from Nokto will reply here personally, usually within a few hours."}

    return {"error": f"Unknown tool {name}. Available: {', '.join(TOOL_NAMES)}"}
