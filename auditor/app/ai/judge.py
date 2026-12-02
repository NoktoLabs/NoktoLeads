"""
ai/judge.py — a vision LLM looks at the screenshots and judges what rules can't.

LESSON 1: Use the LLM ONLY for judgement.
  Rules already know "is there a WhatsApp link?". They can't know "is it obvious
  what this business sells within 5 seconds?" or "does this look like 2012?".
  So the model gets the screenshots + a few FACTS we measured, and answers 4
  narrow questions on a 1-5 scale. It never decides facts we can measure.

LESSON 2: Structured output — make the model fill in a form, not write an essay.
  We send a JSON Schema (generated from the Pydantic model below) and ask the API
  to force the reply into that shape. Then Pydantic validates it. If the model
  returns junk anyway, we send the validation error back and ask once more.
  This "schema -> validate -> repair once -> fail gracefully" loop is THE core
  pattern of production LLM systems. Learn it cold.

LESSON 3: Provider-agnostic by design.
  Almost every host (DeepInfra, Together, OpenRouter, Gemini, OpenAI...) accepts
  the OpenAI /chat/completions format. We talk only that format, so switching
  model = changing 3 env vars. Meta retired its own Llama API in July 2026 —
  code that hard-wired it would be dead today. This is why.

LESSON 4: Cost control.
  Images are the expensive part. We downscale and JPEG-compress screenshots before
  sending (a 1440px PNG -> ~1000px JPEG is often 5-10x fewer bytes), use
  temperature 0 for consistency, and record token usage on every audit.
"""

from __future__ import annotations

import base64
import io
import json
import time
from typing import Awaitable, Callable, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.config import settings
from app.models import Category, CheckResult, Status


# ---------------------------------------------------------------------------
# The "form" the model must fill in.
# ---------------------------------------------------------------------------

class Rating(BaseModel):
    score: int = Field(ge=1, le=5, description="1 = very poor, 3 = acceptable, 5 = excellent")
    reason: str = Field(max_length=300, description="One or two plain-English sentences a shop owner understands")
    evidence: str = Field(max_length=200, description="What exactly in the screenshot led to this score")


class UXJudgement(BaseModel):
    business_guess: str = Field(max_length=120, description="What this business sells, as understood from the screenshot")
    offer_clarity: Rating = Field(description="Within 5 seconds, is it obvious what they offer and for whom?")
    cta_clarity: Rating = Field(description="Is there a clear, visible next step above the fold (call, WhatsApp, book, buy)?")
    trust_feel: Rating = Field(description="Does it look like a real, credible business (photos, proof, polish)?")
    design_freshness: Rating = Field(description="Does the design look modern and cared-for, or dated / template-like?")
    mobile_experience: Rating = Field(description="From the MOBILE screenshot: readable, tappable, not cramped?")
    biggest_visual_issue: str = Field(max_length=250, description="The single most damaging visual problem, or 'none'")


SYSTEM_PROMPT = """You are a senior conversion-focused web designer auditing small-business \
websites in India for Nokto, a web studio in Hyderabad.

You receive two screenshots of the SAME homepage (image 1 = desktop above the fold, \
image 2 = mobile above the fold) plus facts measured by code.

Rules:
- Judge ONLY what is visible in the screenshots. Never invent elements you cannot see.
- The measured facts are ground truth. Do not contradict them.
- Be honest and specific. A typical small-business site scores 2-3, not 4-5.
  Reserve 5 for genuinely excellent work.
- Write reasons for a non-technical shop owner: short, concrete, no jargon.
- Reply with JSON only, matching the provided schema exactly."""


def _facts(checks: list[CheckResult], title: str | None) -> str:
    """A few measured facts to ground the model, so it doesn't contradict our rules."""
    by_id = {c.id: c for c in checks}
    lines = [f"Page title: {title or '(none)'}"]
    for cid in ("seo.h1", "trust.phone", "trust.whatsapp", "trust.testimonials",
                "mobile.horizontal_scroll", "tech.platform", "trust.copyright_year"):
        if cid in by_id:
            c = by_id[cid]
            lines.append(f"{c.title}: {c.status.value.upper()} — {c.detail}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Images: shrink before sending (tokens = money).
# ---------------------------------------------------------------------------

def _encode_image(path: str, max_width: int = 1000) -> str:
    from PIL import Image  # imported here so the rest of the app doesn't need Pillow

    with Image.open(path) as im:
        im = im.convert("RGB")
        if im.width > max_width:
            im = im.resize((max_width, round(im.height * max_width / im.width)))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=80, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------------------
# The API call. `post` is injectable so tests can fake the model.
# ---------------------------------------------------------------------------

PostFn = Callable[[dict], Awaitable[dict]]


async def _http_post(payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=settings.llm_timeout_s) as client:
        r = await client.post(
            settings.llm_base_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json=payload,
        )
    if r.status_code >= 400:
        raise JudgeError(f"LLM HTTP {r.status_code}: {r.text[:300]}", status=r.status_code)
    return r.json()


class JudgeError(RuntimeError):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


def _schema_format() -> dict:
    return {
        "type": "json_schema",
        "json_schema": {"name": "ux_judgement", "strict": False, "schema": UXJudgement.model_json_schema()},
    }


def _extract_json(text: str) -> str:
    """Models sometimes wrap JSON in ```json fences or add a sentence. Take the {...} block."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in model reply")
    return text[start : end + 1]


async def judge_screenshots(
    desktop_path: str,
    mobile_path: str | None,
    checks: list[CheckResult],
    title: str | None,
    post: PostFn = _http_post,
) -> tuple[UXJudgement, dict]:
    """Returns (judgement, usage). Raises JudgeError if the model can't produce a valid answer."""
    content: list[dict] = [
        {"type": "text", "text": "Measured facts:\n" + _facts(checks, title)
            + "\n\nJSON schema to follow:\n" + json.dumps(UXJudgement.model_json_schema())},
        {"type": "image_url", "image_url": {"url": _encode_image(desktop_path)}},
    ]
    if mobile_path:
        content.append({"type": "image_url", "image_url": {"url": _encode_image(mobile_path, 600)}})

    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]
    payload = {"model": settings.llm_model, "messages": messages, "temperature": 0,
               "max_tokens": 1200, "response_format": _schema_format()}

    usage = {"model": settings.llm_model, "calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    start = time.perf_counter()
    last_error = ""

    for attempt in range(2):  # 1 try + 1 repair
        try:
            data = await post(payload)
        except JudgeError as e:
            # Some hosts reject json_schema; fall back to plain JSON mode once.
            if e.status == 400 and payload["response_format"]["type"] == "json_schema":
                payload["response_format"] = {"type": "json_object"}
                data = await post(payload)
            else:
                raise
        usage["calls"] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            usage[k] += (data.get("usage") or {}).get(k, 0)

        text = data["choices"][0]["message"].get("content") or ""
        try:
            judgement = UXJudgement.model_validate_json(_extract_json(text))
            usage["latency_ms"] = int((time.perf_counter() - start) * 1000)
            return judgement, usage
        except (ValueError, ValidationError) as e:
            last_error = str(e)[:800]
            # REPAIR: show the model its own answer and exactly what was wrong.
            payload["messages"] = messages + [
                {"role": "assistant", "content": text[:4000]},
                {"role": "user", "content": f"That reply was invalid: {last_error}\n"
                                            "Reply again with ONLY the corrected JSON object."},
            ]

    raise JudgeError(f"Model did not return valid JSON after repair: {last_error}")


# ---------------------------------------------------------------------------
# Turn the judgement into normal CheckResults so scoring/report treat it uniformly.
# ---------------------------------------------------------------------------

DESIGN_CHECKS: list[tuple[str, str, str, int]] = [
    # (field, check id, title, weight)
    ("offer_clarity", "design.offer_clarity", "Offer is clear in 5 seconds", 3),
    ("cta_clarity", "design.cta_clarity", "Clear next step above the fold", 3),
    ("trust_feel", "design.trust_feel", "Looks credible", 2),
    ("mobile_experience", "design.mobile_experience", "Mobile looks usable", 2),
    ("design_freshness", "design.freshness", "Design looks modern", 1),
]

FIXES = {
    "design.offer_clarity": "Rewrite the headline to say what you sell, for whom, and where (e.g. 'RO water purifiers installed in Guntur in 24 hours').",
    "design.cta_clarity": "Put one bold button above the fold: 'WhatsApp us' or 'Call now', in a contrasting colour.",
    "design.trust_feel": "Use real photos of your work/team, show reviews and years in business near the top.",
    "design.mobile_experience": "Increase text size and button spacing on mobile; keep the key message and button in the first screen.",
    "design.freshness": "A visual refresh (modern fonts, spacing, real photography) would make the business look current.",
}


def _status(score: int) -> Literal[Status.PASS, Status.WARN, Status.FAIL]:
    return Status.PASS if score >= 4 else Status.WARN if score == 3 else Status.FAIL


def judgement_to_checks(j: UXJudgement) -> list[CheckResult]:
    out = []
    for field, cid, title, weight in DESIGN_CHECKS:
        r: Rating = getattr(j, field)
        status = _status(r.score)
        out.append(CheckResult(
            id=cid, category=Category.DESIGN, title=title, weight=weight, status=status,
            value={"score": r.score, "evidence": r.evidence},
            detail=f"{r.score}/5 — {r.reason}",
            fix=None if status == Status.PASS else FIXES[cid],
        ))
    return out


def design_placeholders(why: str = "") -> list[CheckResult]:
    """No judgement (no key, model down, AI switched off): still return the design rows,
    as INFO, so the check count and the results page stay the same shape. INFO is never
    scored, so the Design category shows "no data" and the score is marked partial."""
    reason = f" ({why})" if why else ""
    return [
        CheckResult(id=cid, category=Category.DESIGN, title=title, weight=weight, status=Status.INFO,
                    detail=f"AI design review unavailable{reason}.")
        for _field, cid, title, weight in DESIGN_CHECKS
    ]
