"""
pipeline.py — the conductor. Runs every stage in the right order and handles failure.

    URL ─┬─> fetch_page (Playwright) ─> judge_screenshots (vision LLM) ─┐
         └─> fetch_both (PageSpeed)  ───────────────────────────────────┴─> checks ─> score ─> Audit
               (the two branches run AT THE SAME TIME)

LESSON 1: Concurrency is the cheapest speed-up.
  Playwright takes ~10s, PSI ~30s, the AI review ~10s. The AI review needs the
  screenshots, so it runs right after the browser, WHILE PageSpeed is still going.
  Total ≈ max(10 + 10, 30) = 30s instead of 50s.

LESSON 2: Graceful degradation.
  PSI times out? AI key missing? We still have 30+ rule checks: return those, mark
  the affected category "no data", and record a warning. Only if the PAGE ITSELF
  won't load do we fail the audit. A partial report beats an error message.

LESSON 3: Report progress as you go.
  `on_update` is called every time a step finishes, so the API can save the audit
  and the frontend can tick its checklist live instead of showing a dumb spinner.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Callable

from app.ai.judge import UXJudgement, design_placeholders, judge_screenshots, judgement_to_checks
from app.checks import PageContext, run_all_checks
from app.config import settings
from app.fetch import FetchError, fetch_page
from app.models import Audit, AuditState, DesignSummary, PageSnapshot, Step
from app.pagespeed import fetch_both
from app.scoring import score_audit

BROWSER_STEPS = (Step.OPEN, Step.SCREENSHOTS, Step.GOOGLE, Step.PHONE)


def new_audit_id() -> str:
    return uuid.uuid4().hex[:12]


async def run_audit(
    url: str,
    audit_id: str | None = None,
    use_pagespeed: bool = True,
    use_ai: bool = True,
    on_update: Callable[[Audit], None] | None = None,
) -> Audit:
    audit = Audit(id=audit_id or new_audit_id(), url=url, state=AuditState.RUNNING)
    start = time.perf_counter()

    def mark(step: Step) -> None:
        if step in audit.progress:
            return
        audit.progress.append(step)
        if on_update:
            try:
                on_update(audit)
            except Exception:  # a failed progress save must never kill the audit
                pass

    async def browser_then_ai() -> tuple[PageSnapshot, UXJudgement | None, str | None]:
        snapshot = await fetch_page(url, audit.id, on_step=mark)
        for step in BROWSER_STEPS:  # e.g. mobile pass failed: still move the UI on
            mark(step)
        judgement, problem = None, None
        if not use_ai:
            problem = "AI design review skipped"
        elif not settings.llm_api_key:
            problem = "AI design review skipped: set LLM_API_KEY in .env"
        elif not snapshot.desktop_screenshot:
            problem = "AI design review skipped: no desktop screenshot"
        else:
            # The judge is grounded with facts our rules measured. Those rules only need the
            # browser snapshot, so we run them here (without PageSpeed) instead of waiting for PSI.
            facts = run_all_checks(PageContext(snapshot=snapshot, pagespeed={}))
            title = next((c.value for c in facts if c.id == "seo.title"), None)
            try:
                judgement, usage = await judge_screenshots(
                    snapshot.desktop_screenshot, snapshot.mobile_screenshot, facts,
                    title if isinstance(title, str) else None)
                audit.ai_usage = usage
            except Exception as e:
                problem = f"AI design review failed: {type(e).__name__}: {e}"
        mark(Step.AI)
        return snapshot, judgement, problem

    async def pagespeed():
        try:
            return await fetch_both(url) if use_pagespeed else {}
        finally:
            mark(Step.PAGESPEED)

    browser_result, psi_result = await asyncio.gather(
        browser_then_ai(), pagespeed(),
        return_exceptions=True,  # don't let one failure cancel the other
    )

    # --- the page itself must load, otherwise there's nothing to audit ---
    if isinstance(browser_result, BaseException):
        audit.state = AuditState.FAILED
        audit.error = str(browser_result) if isinstance(browser_result, FetchError) else (
            f"Unexpected error while loading the page: "
            f"{type(browser_result).__name__}: {browser_result}"
        )
        return _finish(audit, start)
    snapshot, judgement, ai_problem = browser_result

    # --- PageSpeed is optional: keep what worked, warn about what didn't ---
    if isinstance(psi_result, BaseException):
        audit.warnings.append(f"PageSpeed unavailable: {str(psi_result) or type(psi_result).__name__}")
    else:
        for strategy, res in psi_result.items():
            if isinstance(res, BaseException):
                audit.warnings.append(f"PageSpeed {strategy} failed: {str(res) or type(res).__name__}")
            else:
                audit.pagespeed[strategy] = res
    if ai_problem:
        audit.warnings.append(ai_problem)

    ctx = PageContext(snapshot=snapshot, pagespeed=audit.pagespeed)
    audit.checks = run_all_checks(ctx)
    if judgement:
        audit.checks += judgement_to_checks(judgement)
        issue = judgement.biggest_visual_issue.strip()
        audit.judgement = DesignSummary(
            business_summary=judgement.business_guess,
            biggest_visual_issue="No major visual issue" if issue.lower() in ("", "none") else issue,
            model=settings.llm_model)
    else:
        audit.checks += design_placeholders("skipped" if ai_problem and "skipped" in ai_problem else "failed")
    audit.score = score_audit(audit.checks)
    audit.final_url = snapshot.final_url
    audit.desktop_screenshot = snapshot.desktop_screenshot
    audit.mobile_screenshot = snapshot.mobile_screenshot
    audit.state = AuditState.DONE
    mark(Step.SCORE)
    return _finish(audit, start)


def _finish(audit: Audit, start: float) -> Audit:
    audit.finished_at = datetime.now(timezone.utc)
    audit.duration_ms = int((time.perf_counter() - start) * 1000)
    return audit
