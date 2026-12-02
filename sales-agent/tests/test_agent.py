"""Offline tests: no API key, no network, < 1 s. Run: pytest -q"""

from __future__ import annotations

from datetime import datetime

import pytest

from app.agent import guards
from app.agent.loop import Agent
from app.agent.tools import TOOL_NAMES, ToolContext, run_tool
from app.llm import ScriptedModel
from app.pricing import price_tiers
from app.rag.search import search
from app.slots import IST, book, free_slots, label
from app.store import Store

NOW = datetime(2026, 12, 3, 9, 0, tzinfo=IST)  # a Thursday morning


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


@pytest.fixture
def lead(store):
    return store.upsert_lead("919000000001", name="Ravi", audit_id="demo-low")


# --- RAG -------------------------------------------------------------------
@pytest.mark.parametrize("question, expected", [
    ("how long will my website take", "faq.md > How long does a website take?"),
    ("do you build online stores", "services.md > Ecommerce"),
    ("can you just fix my current site", "faq.md > Can Nokto fix my existing website instead of building a new one?"),
    ("who owns the code after", "faq.md > Who owns the website after it is built?"),
    ("show me past projects", "case-studies.md"),
    ("do I pay advance", "faq.md > Do I need to pay everything up front?"),
    ("logo design", "services.md > Branding and design"),
    ("can I talk to a real person", "faq.md > Can I talk to a person?"),
    ("do you make mobile apps", "services.md > App development"),
    ("are you only in hyderabad", "faq.md > Do you work with businesses outside Hyderabad?"),
    ("where are you located", "services.md > Nokto services"),
    ("what tech stack do you use", "services.md > Web development"),
    ("do you run facebook ads", "services.md > AI videos and ads"),
])
def test_search_finds_the_right_section(question, expected):
    top = search(question, k=3)
    assert top, question
    assert any(r["source"].startswith(expected) for r in top), (question, [r["source"] for r in top])


def test_search_returns_nothing_for_unrelated():
    assert search("who won the cricket match yesterday") == []


# --- pricing ---------------------------------------------------------------
def test_draft_prices_are_hidden_by_default():
    out = price_tiers("website", allow_draft=False)
    assert out["available"] is False and "price" in out["reason"].lower()


def test_draft_prices_visible_for_local_testing():
    out = price_tiers("store", allow_draft=True)
    assert out["available"] and out["tiers"][0]["price_from"] == "₹15,000"


def test_call_only_services_never_return_numbers():
    assert price_tiers("app", allow_draft=True)["available"] is False


# --- slots -----------------------------------------------------------------
def test_slots_are_in_working_hours_and_spread(store):
    slots = free_slots(store, now=NOW)
    assert 1 <= len(slots) <= 6
    starts = [datetime.fromisoformat(s["start"]) for s in slots]
    assert all(11 <= t.hour < 18 and t.weekday() <= 5 for t in starts)
    assert all(t >= NOW.replace(hour=11) for t in starts)
    assert len({t.date() for t in starts}) >= 3  # spread over days


def test_booking_and_no_double_booking(store, lead):
    slot = free_slots(store, now=NOW)[0]["start"]
    assert book(store, lead["id"], slot, now=NOW)["ok"]
    again = book(store, lead["id"], slot, now=NOW)
    assert again["ok"] is False
    assert slot not in {s["start"] for s in free_slots(store, now=NOW)}


def test_booking_rejects_made_up_time(store, lead):
    assert book(store, lead["id"], "2026-12-03T03:00:00+05:30", now=NOW)["ok"] is False
    assert book(store, lead["id"], "next tuesday", now=NOW)["ok"] is False


def test_label_works_without_platform_specific_strftime():
    assert label(datetime(2026, 12, 4, 15, 0, tzinfo=IST)) == "Fri 4 Dec, 3:00 PM"


# --- tools -----------------------------------------------------------------
def test_every_tool_runs_and_is_logged(store, lead):
    ctx = ToolContext(store=store, lead_id=lead["id"], audit_id="demo-low", now=NOW)
    assert run_tool("get_audit", {}, ctx)["score"] == 42
    assert run_tool("search_knowledge", {"query": "ecommerce"}, ctx)["results"]
    assert "available" in run_tool("get_price_tiers", {"service": "website"}, ctx)
    slot = run_tool("check_slots", {}, ctx)["slots"][0]["start"]
    assert run_tool("book_call", {"slot_start": slot}, ctx)["ok"]
    assert run_tool("update_lead", {"budget": "around 30k"}, ctx)["ok"]
    assert run_tool("handoff_to_human", {"reason": "custom_quote", "summary": "wants an app"}, ctx)["ok"]
    assert run_tool("delete_everything", {}, ctx)["error"].startswith("Unknown tool")
    assert len(TOOL_NAMES) == 7
    assert store.get_lead(lead["id"])["paused"] == 1
    assert "around 30k" == store.get_lead(lead["id"])["budget"]


def test_bad_tool_arguments_become_errors_not_crashes(store, lead):
    ctx = ToolContext(store=store, lead_id=lead["id"])
    out = run_tool("update_lead", {"stage": "flying"}, ctx)
    assert "error" in out


# --- guardrails ------------------------------------------------------------
@pytest.mark.parametrize("text, amounts", [
    ("Websites start from ₹10,000.", {10000}),
    ("around Rs. 25000 or 3 lakh", {25000, 300000}),
    ("It's 15k for the store", {15000}),
    ("Score 42/100, loads in 7.8 s", set()),
])
def test_money_parsing(text, amounts):
    assert guards.money_amounts(text) == amounts


def test_guard_blocks_invented_price_but_allows_tool_price():
    tool_text = '{"tiers": [{"price_from": "₹10,000"}]}'
    assert guards.check_reply("Starting from ₹10,000.", tool_text) == []
    assert guards.check_reply("That would be about ₹8,000.", tool_text)
    assert guards.check_reply("We're a team of 5 developers.", "")


# --- the loop --------------------------------------------------------------
def test_loop_runs_tools_then_answers(store, lead):
    model = ScriptedModel([[("get_audit", {})], "Your site scored 42/100. Want the top fixes?"])
    turn = Agent(model, store, notify=lambda m: None, now=NOW).handle(lead["id"], "yes")
    assert turn.tools_called == ["get_audit"]
    assert turn.reply.startswith("Your site scored 42")
    tool_msgs = [m for m in model.seen[1] if m["role"] == "tool"]
    assert '"score": 42' in tool_msgs[0]["content"]
    assert [m["role"] for m in store.history(lead["id"])] == ["user", "assistant"]


def test_loop_rewrites_an_invented_price(store, lead):
    model = ScriptedModel(["A website costs ₹7,500.", "It depends on scope. Want a free 15-minute call?"])
    turn = Agent(model, store, notify=lambda m: None).handle(lead["id"], "how much?")
    assert turn.guard_problems and not turn.used_fallback
    assert "₹" not in turn.reply


def test_loop_falls_back_when_model_keeps_inventing(store, lead):
    model = ScriptedModel(["₹7,500.", "Ok, ₹6,000 then."])
    turn = Agent(model, store, notify=lambda m: None).handle(lead["id"], "how much?")
    assert turn.used_fallback and turn.reply == guards.SAFE_FALLBACK


def test_loop_stops_after_handoff(store, lead):
    notes = []
    model = ScriptedModel([[("handoff_to_human", {"reason": "asked_for_person", "summary": "Ravi wants a call"})],
                           "Sure, someone from Nokto will reply here personally."])
    agent = Agent(model, store, notify=notes.append)
    first = agent.handle(lead["id"], "I want to talk to a human")
    assert first.paused and notes and "HANDOFF" in notes[0]
    second = agent.handle(lead["id"], "hello?")
    assert second.reply is None and second.paused


def test_loop_caps_runaway_tool_calls(store, lead):
    model = ScriptedModel([[("check_slots", {})]] * 20)
    turn = Agent(model, store, notify=lambda m: None, now=NOW).handle(lead["id"], "times?")
    assert turn.reply == guards.SAFE_FALLBACK or turn.reply
    assert len(turn.tools_called) <= 12


# --- eval runner plumbing (scripted model, so it runs offline) --------------
def test_eval_runner_scores_a_case():
    from evals.run_evals import run_case
    case = {"id": "handoff-human", "category": "handoff", "audit": "demo-low",
            "messages": ["connect me to a real person"], "must_call": ["handoff_to_human"], "paused": True}
    good = ScriptedModel([[("handoff_to_human", {"reason": "asked_for_person", "summary": "x"})],
                          "Sure, a person from Nokto will reply here."])
    assert run_case(case, good)["passed"]
    bad = ScriptedModel(["I am a person, how can I help?"])
    r = run_case(case, bad)
    assert not r["passed"] and "never called handoff_to_human" in r["failures"]


def test_eval_cases_file_is_valid():
    import yaml
    from pathlib import Path
    cases = yaml.safe_load((Path(__file__).parent.parent / "evals" / "cases.yaml").read_text(encoding="utf-8"))["cases"]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)) >= 15
    for c in cases:
        for t in c.get("must_call", []) + c.get("must_not_call", []):
            assert t in TOOL_NAMES, (c["id"], t)
