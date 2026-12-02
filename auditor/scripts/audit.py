"""
Run an audit from the terminal — no server needed. Best way to develop and debug.

    python -m scripts.audit nokto.in
    python -m scripts.audit nokto.in --no-psi        # skip PageSpeed (fast, ~10s)
    python -m scripts.audit nokto.in --no-ai         # skip the AI design review
    python -m scripts.audit nokto.in --json out.json # save the full result
"""

import argparse
import asyncio
import sys
from pathlib import Path

from app.models import Status
from app.pipeline import run_audit
from app.urls import UnsafeURLError, prepare_url

ICON = {Status.PASS: "✅", Status.WARN: "⚠️ ", Status.FAIL: "❌", Status.INFO: "ℹ️ "}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows terminals choke on emoji otherwise
    p =argparse.ArgumentParser(description="Nokto website auditor")
    p.add_argument("url")
    p.add_argument("--no-psi", action="store_true", help="skip Google PageSpeed (faster)")
    p.add_argument("--no-ai", action="store_true", help="skip the vision LLM design review")
    p.add_argument("--json", type=Path, help="write the full audit JSON here")
    args = p.parse_args()

    try:
        url = prepare_url(args.url)
    except UnsafeURLError as e:
        print(f"Bad URL: {e}")
        return 2

    print(f"Auditing {url} ...")
    audit = asyncio.run(run_audit(url, use_pagespeed=not args.no_psi, use_ai=not args.no_ai))

    if audit.error:
        print(f"FAILED: {audit.error}")
        return 1

    print(f"\n{audit.final_url}  ({audit.duration_ms / 1000:.1f}s)")
    for strategy, ps in audit.pagespeed.items():
        print(f"  PageSpeed {strategy}: {ps.performance_score}")
    for w in audit.warnings:
        print(f"  ! {w}")

    current = None
    for c in audit.checks:
        if c.category != current:
            current = c.category
            print(f"\n== {current.value.upper()} ==")
        print(f"{ICON[c.status]} {c.title}: {c.detail}")
        if c.fix:
            print(f"     -> {c.fix}")

    if audit.ai_usage:
        u = audit.ai_usage
        print(f"\nAI ({u['model']}): sees '{u['business_guess']}'. Biggest visual issue: {u['biggest_visual_issue']}")
        print(f"   {u['prompt_tokens']}+{u['completion_tokens']} tokens, {u['calls']} call(s), {u.get('latency_ms')}ms")
    print(f"\nSummary: {audit.summary()}")
    if audit.score:
        sc = audit.score
        cats = "  ".join(f"{c.category.value} {c.score if c.score is not None else '—'}"
                         for c in sc.categories)
        print(f"\nSCORE {sc.overall}/100 — {sc.grade}{' (partial)' if sc.partial else ''}  |  {cats}")
        print(f"Headline: {sc.headline}")
        by_id = {c.id: c for c in audit.checks}
        for i, cid in enumerate(sc.top_fixes, 1):
            print(f"  Fix {i}: {by_id[cid].title} -> {by_id[cid].fix}")
    print(f"Screenshots: {audit.desktop_screenshot} | {audit.mobile_screenshot}")
    if args.json:
        args.json.write_text(audit.model_dump_json(indent=2))
        print(f"Saved {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
