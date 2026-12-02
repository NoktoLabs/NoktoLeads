"""
scripts/chat.py — chat with the agent in your terminal, as if you were a lead.

    python -m scripts.chat                         # demo audit, real LLM from .env
    python -m scripts.chat --audit demo-good       # the other demo audit
    python -m scripts.chat --audit <real id>       # an audit from the running auditor
    python -m scripts.chat --fake                  # no API key: a scripted model, to test the plumbing
    python -m scripts.chat --show-tools            # print every tool call and its result

Each run uses a fresh lead in data/chat.db, so you can repeat a scenario. Type /quit to exit,
/lead to see what the agent has saved about you.
"""

from __future__ import annotations

import argparse
import json
import sys

from app.agent.loop import Agent
from app.auditor import AuditNotFound, get_audit_summary
from app.config import settings
from app.llm import LLMError, OpenAICompatible, ScriptedModel
from app.store import Store
from app.templates import audit_ready

DIM, BOLD, RESET = "\033[2m", "\033[1m", "\033[0m"


def fake_model() -> ScriptedModel:
    return ScriptedModel([
        [("get_audit", {})],
        "Your site scored 42/100. The big three: it takes almost 8 s to load on phones, buttons are hard "
        "to tap, and there's no phone or WhatsApp button, so visitors can't reach you. Want to know how we'd fix it?",
        [("search_knowledge", {"query": "fix existing website or rebuild"})],
        "Some of these can be fixed on your current site, others need a rebuild. Nokto decides after a quick "
        "look. What do you mainly want the site to do: get bookings, calls, or show your work?",
        [("update_lead", {"need": "more bookings from the website", "stage": "qualify"}), ("check_slots", {})],
        "Got it. Easiest next step is a free 15-minute call. Does one of these work? (fake mode: type anything)",
    ])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--audit", default="demo-low")
    p.add_argument("--name", default="Ravi")
    p.add_argument("--fake", action="store_true")
    p.add_argument("--show-tools", action="store_true")
    a = p.parse_args(argv)

    db = settings.data_dir / "chat.db"
    if db.exists():
        db.unlink()
    store = Store(db)

    try:
        model = fake_model() if a.fake else OpenAICompatible()
    except LLMError as e:
        print(f"{e}\nTip: copy .env.example to .env and set LLM_API_KEY, or use --fake.")
        return 1

    try:
        audit = get_audit_summary(a.audit)
    except AuditNotFound:
        print(f"No audit '{a.audit}'. Use demo-low, demo-good, or an id from the running auditor.")
        return 1
    except OSError as e:
        print(f"Couldn't reach the auditor at {settings.auditor_base_url} ({e}). Is it running?")
        return 1

    agent = Agent(model, store, notify=lambda m: print(f"{BOLD}  >> to Jay: {m}{RESET}"))
    lead = agent.start_lead("919000000001", name=a.name, url=audit.get("url"), audit_id=a.audit)
    opening = audit_ready(a.name, audit.get("url"), audit.get("score"))
    store.add_message(lead["id"], "assistant", opening)
    print(f"\n{DIM}model: {'scripted (fake)' if a.fake else settings.llm_model}  ·  audit: {a.audit}{RESET}")
    print(f"\n{BOLD}Nokto:{RESET} {opening}\n")

    while True:
        try:
            text = input(f"{BOLD}You:{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text == "/quit":
            break
        if text == "/lead":
            print(json.dumps(store.get_lead(lead["id"]), indent=2, ensure_ascii=False))
            continue
        try:
            turn = agent.handle(lead["id"], text)
        except LLMError as e:
            print(f"{DIM}[LLM error] {e}{RESET}")
            continue
        if a.show_tools:
            for ev in turn.tool_events:
                res = json.dumps(ev["result"], ensure_ascii=False, default=str)
                print(f"{DIM}  · {ev['name']}({json.dumps(ev['arguments'], ensure_ascii=False)}) -> "
                      f"{res[:240]}{'...' if len(res) > 240 else ''}{RESET}")
        for prob in turn.guard_problems:
            print(f"{DIM}  ! guardrail: {prob}{'  (sent fallback)' if turn.used_fallback else '  (rewritten)'}{RESET}")
        if turn.reply:
            print(f"\n{BOLD}Nokto:{RESET} {turn.reply}\n")
        else:
            print(f"{DIM}  (agent paused: a person takes over from here){RESET}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
