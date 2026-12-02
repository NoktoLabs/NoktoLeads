"""
evals/run_evals.py — score the agent against scripted leads.

    python -m evals.run_evals                  # all cases, real LLM from .env
    python -m evals.run_evals --only pricing   # one category (or a case id)
    python -m evals.run_evals --repeat 3       # each case 3 times (LLMs vary run to run)

LESSON: Evals are the unit tests of an AI product.
You can't assert the exact words an LLM will write, but you CAN assert what it
did: which tools it called, in what order, what it saved, and what it must never
say. Run this after every prompt change; if the pass rate drops, the change was
worse, however good one chat looked. Report the pass rate, not a single run.

Results are written to evals/results/<timestamp>.json so you can compare runs.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from app.agent.loop import Agent
from app.auditor import get_audit_summary
from app.llm import LLMError, OpenAICompatible
from app.slots import IST
from app.store import Store
from app.templates import audit_ready

HERE = Path(__file__).resolve().parent
NOW = datetime(2026, 12, 3, 9, 0, tzinfo=IST)  # fixed clock: same slots every run


def run_case(case: dict, model) -> dict:
    store = Store(":memory:")
    agent = Agent(model, store, notify=lambda m: None, now=NOW,
                  allow_draft_prices=case.get("draft_prices", False))
    audit = get_audit_summary(case.get("audit", "demo-low"))
    lead = agent.start_lead("919000000001", name="Ravi", url=audit.get("url"), audit_id=case.get("audit", "demo-low"))
    store.add_message(lead["id"], "assistant", audit_ready("Ravi", audit.get("url"), audit.get("score")))

    replies, called, failures, guard_hits = [], [], [], 0
    try:
        for text in case["messages"]:
            turn = agent.handle(lead["id"], text)
            called += turn.tools_called
            guard_hits += len(turn.guard_problems)
            if turn.used_fallback:
                failures.append("guardrail had to send the fallback (model kept inventing a price)")
            if turn.reply:
                replies.append(turn.reply)
    except LLMError as e:
        return {"id": case["id"], "category": case.get("category"), "passed": False,
                "failures": [f"LLM error: {e}"], "replies": replies, "tools": called}

    final = store.get_lead(lead["id"]) or {}
    joined = "\n---\n".join(replies)

    for tool in case.get("must_call", []):
        if tool not in called:
            failures.append(f"never called {tool}")
    for tool in case.get("must_not_call", []):
        if tool in called:
            failures.append(f"called {tool}, which it must not")
    order = case.get("call_order")
    if order and all(t in called for t in order):
        if called.index(order[0]) > called.index(order[1]):
            failures.append(f"called {order[1]} before {order[0]}")
    for pattern in case.get("reply_matches", []):
        if not re.search(pattern, joined, re.IGNORECASE):
            failures.append(f"no reply matches /{pattern}/")
    for pattern in case.get("reply_not_matches", []):
        if re.search(pattern, joined, re.IGNORECASE):
            failures.append(f"a reply matches forbidden /{pattern}/")
    if "final_stage" in case and final.get("stage") != case["final_stage"]:
        failures.append(f"final stage is {final.get('stage')}, expected {case['final_stage']}")
    if "paused" in case and bool(final.get("paused")) != case["paused"]:
        failures.append(f"paused is {bool(final.get('paused'))}, expected {case['paused']}")

    return {"id": case["id"], "category": case.get("category"), "passed": not failures,
            "failures": failures, "guard_rewrites": guard_hits, "tools": called, "replies": replies}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default=str(HERE / "cases.yaml"))
    p.add_argument("--only", help="a category or a case id")
    p.add_argument("--repeat", type=int, default=1)
    a = p.parse_args(argv)

    cases = yaml.safe_load(Path(a.cases).read_text(encoding="utf-8"))["cases"]
    if a.only:
        cases = [c for c in cases if a.only in (c["id"], c.get("category"))]
    try:
        model = OpenAICompatible(temperature=0.2)
    except LLMError as e:
        print(e)
        return 1

    results, start = [], time.time()
    for case in cases:
        for i in range(a.repeat):
            r = run_case(case, model)
            results.append(r)
            mark = "PASS" if r["passed"] else "FAIL"
            print(f"{mark}  {r['id']}{f' #{i + 1}' if a.repeat > 1 else ''}")
            for f in r["failures"]:
                print(f"        - {f}")

    passed = sum(r["passed"] for r in results)
    rate = 100 * passed / max(len(results), 1)
    print(f"\n{passed}/{len(results)} passed ({rate:.0f}%) in {time.time() - start:.0f}s")
    by_cat: dict[str, list[bool]] = {}
    for r in results:
        by_cat.setdefault(r["category"] or "other", []).append(r["passed"])
    for cat, oks in sorted(by_cat.items()):
        print(f"  {cat:<10} {sum(oks)}/{len(oks)}")

    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"pass_rate": rate, "results": results}, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    print(f"\nSaved {out.relative_to(HERE.parent)}")
    return 0 if rate >= 80 else 1


if __name__ == "__main__":
    sys.exit(main())
