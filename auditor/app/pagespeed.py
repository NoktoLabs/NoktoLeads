"""
pagespeed.py — real performance numbers from Google's PageSpeed Insights API.

LESSON 1: Don't build what you can rent for free.
  Running Lighthouse yourself means shipping Node + Chrome + flags on your server,
  and results vary with YOUR server's CPU. PSI runs Lighthouse on Google's machines
  with a standardised slow-phone + slow-4G profile — the same numbers Google uses.
  One HTTP call, free (25k requests/day with a key).

LESSON 2: Core Web Vitals — learn these, clients and interviewers ask.
  LCP  Largest Contentful Paint  — when the main content appears.  good <= 2.5s
  CLS  Cumulative Layout Shift   — how much stuff jumps around.     good <= 0.1
  INP  Interaction to Next Paint — responsiveness. Lab tests can't click, so
       Lighthouse reports TBT (Total Blocking Time) as the proxy.  good <= 200ms

LESSON 3: Keep parsing PURE.
  fetch_pagespeed() does network I/O; parse_psi() just turns a dict into our model.
  parse_psi has no network, so we can unit-test it with a saved JSON file.
"""

from __future__ import annotations

import asyncio

import httpx

from app.config import settings
from app.models import Opportunity, PageSpeedResult

PSI_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"


class PageSpeedError(RuntimeError):
    pass


async def fetch_pagespeed(url: str, strategy: str, client: httpx.AsyncClient) -> PageSpeedResult:
    params = {"url": url, "strategy": strategy, "category": "performance"}
    if settings.psi_api_key:
        params["key"] = settings.psi_api_key

    # Retry with exponential backoff: PSI sometimes returns 500 or 429 under load.
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            r = await client.get(PSI_ENDPOINT, params=params, timeout=settings.psi_timeout_s)
            if r.status_code == 200:
                return parse_psi(r.json(), strategy)
            # 4xx (except 429) = our fault / site unreachable by Google: retrying won't help.
            if r.status_code < 500 and r.status_code != 429:
                msg = r.json().get("error", {}).get("message", r.text[:200])
                raise PageSpeedError(f"PSI {strategy} {r.status_code}: {msg}")
            last_err = PageSpeedError(f"PSI {strategy} HTTP {r.status_code}")
        except httpx.TimeoutException as e:
            last_err = PageSpeedError(f"PSI {strategy} timed out after {settings.psi_timeout_s}s")
            last_err.__cause__ = e
        except httpx.HTTPError as e:
            # EVAL FIX: connection errors often have an EMPTY message, which showed up as
            # "PageSpeed mobile failed: " with nothing after it. Always name the error.
            last_err = PageSpeedError(f"PSI {strategy} network error: {type(e).__name__} {e}".rstrip())
            last_err.__cause__ = e
        await asyncio.sleep(2 ** attempt)  # 1s, 2s, 4s
    if last_err and "HTTP 429" in str(last_err) and not settings.psi_api_key:
        raise PageSpeedError(f"{last_err} (rate-limited: set PSI_API_KEY in .env for a free 25k/day quota)")
    raise last_err or PageSpeedError("PSI failed")


async def fetch_both(url: str) -> dict[str, PageSpeedResult | Exception]:
    """Mobile + desktop at the same time. Returns exceptions instead of raising,
    so one strategy failing doesn't throw away the other."""
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            fetch_pagespeed(url, "mobile", client),
            fetch_pagespeed(url, "desktop", client),
            return_exceptions=True,
        )
    return {"mobile": results[0], "desktop": results[1]}


def _num(audits: dict, key: str) -> float | None:
    v = audits.get(key, {}).get("numericValue")
    return float(v) if v is not None else None


def parse_psi(data: dict, strategy: str) -> PageSpeedResult:
    lh = data.get("lighthouseResult")
    if not lh:
        raise PageSpeedError("PSI response has no lighthouseResult")

    audits: dict = lh.get("audits", {})
    score = lh.get("categories", {}).get("performance", {}).get("score")

    # "Opportunities" = Lighthouse's own list of fixes, with estimated time saved.
    opportunities = []
    for audit_id, a in audits.items():
        details = a.get("details") or {}
        if details.get("type") == "opportunity" and (a.get("score") or 0) < 0.9:
            opportunities.append(
                Opportunity(
                    id=audit_id,
                    title=a.get("title", audit_id),
                    savings_ms=details.get("overallSavingsMs"),
                )
            )
    opportunities.sort(key=lambda o: o.savings_ms or 0, reverse=True)

    total_bytes = _num(audits, "total-byte-weight")
    return PageSpeedResult(
        strategy=strategy,
        performance_score=round(score * 100) if score is not None else None,
        lcp_ms=_num(audits, "largest-contentful-paint"),
        cls=_num(audits, "cumulative-layout-shift"),
        tbt_ms=_num(audits, "total-blocking-time"),
        fcp_ms=_num(audits, "first-contentful-paint"),
        speed_index_ms=_num(audits, "speed-index"),
        total_bytes=int(total_bytes) if total_bytes is not None else None,
        opportunities=opportunities[:8],
    )
