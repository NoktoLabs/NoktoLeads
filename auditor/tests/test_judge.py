"""
LESSON: Test LLM code WITHOUT calling the LLM.
The judge takes a `post` function. Tests pass a fake that returns canned replies,
so we can check every path — clean answer, messy answer, host that rejects
json_schema, model that never complies — offline, free, and deterministic.
"""

import asyncio
import json
import tempfile

import pytest
from PIL import Image

from app.ai.judge import JudgeError, judge_screenshots, judgement_to_checks
from app.models import Category, Status
from app.scoring import score_audit

GOOD = {
    "business_guess": "Water purifier sales and service in Guntur",
    "offer_clarity": {"score": 4, "reason": "Headline says what they sell.", "evidence": "Hero: 'RO purifiers'"},
    "cta_clarity": {"score": 2, "reason": "No button above the fold.", "evidence": "Only a logo and image"},
    "trust_feel": {"score": 3, "reason": "Real photos but no reviews.", "evidence": "Team photo"},
    "design_freshness": {"score": 3, "reason": "Clean but generic template.", "evidence": "Stock layout"},
    "mobile_experience": {"score": 5, "reason": "Large text, easy to tap.", "evidence": "Mobile hero"},
    "biggest_visual_issue": "No visible way to contact them without scrolling.",
}


def screenshot() -> str:
    f = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    Image.new("RGB", (1440, 900), "white").save(f.name)
    return f.name


def reply(text: str, tokens=(1000, 200)) -> dict:
    return {"choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}}


class FakeModel:
    """Returns queued replies in order and records every payload it received."""
    def __init__(self, *replies):
        self.replies, self.payloads = list(replies), []

    async def __call__(self, payload):
        self.payloads.append(json.loads(json.dumps(payload)))  # deep copy
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def run(fake):
    return asyncio.run(judge_screenshots(screenshot(), screenshot(), [], "Test", post=fake))


def test_clean_reply():
    fake = FakeModel(reply(json.dumps(GOOD)))
    j, usage = run(fake)
    assert j.cta_clarity.score == 2
    assert usage["calls"] == 1 and usage["prompt_tokens"] == 1000
    sent = fake.payloads[0]
    assert sent["temperature"] == 0
    assert sent["response_format"]["type"] == "json_schema"
    images = [c for c in sent["messages"][1]["content"] if c["type"] == "image_url"]
    assert len(images) == 2 and images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_markdown_fenced_reply_is_extracted():
    fake = FakeModel(reply("Sure! ```json\n" + json.dumps(GOOD) + "\n```"))
    j, usage = run(fake)
    assert j.offer_clarity.score == 4 and usage["calls"] == 1


def test_invalid_then_repaired():
    bad = dict(GOOD, cta_clarity={"score": 9, "reason": "x", "evidence": "y"})  # score out of 1-5
    fake = FakeModel(reply(json.dumps(bad)), reply(json.dumps(GOOD)))
    j, usage = run(fake)
    assert usage["calls"] == 2 and usage["prompt_tokens"] == 2000
    repair_msg = fake.payloads[1]["messages"][-1]["content"]
    assert "invalid" in repair_msg  # the model was shown its error


def test_host_without_json_schema_falls_back():
    fake = FakeModel(JudgeError("unsupported response_format", status=400), reply(json.dumps(GOOD)))
    run(fake)
    assert fake.payloads[1]["response_format"] == {"type": "json_object"}


def test_never_valid_raises():
    fake = FakeModel(reply("I cannot help"), reply("still no json"))
    with pytest.raises(JudgeError):
        run(fake)


def test_auth_error_is_not_retried():
    fake = FakeModel(JudgeError("LLM HTTP 401: bad key", status=401))
    with pytest.raises(JudgeError):
        run(fake)
    assert len(fake.payloads) == 1


def test_judgement_becomes_scored_design_checks():
    from app.ai.judge import UXJudgement
    checks = judgement_to_checks(UXJudgement.model_validate(GOOD))
    v = {c.id: c.status for c in checks}
    assert v == {
        "design.offer_clarity": Status.PASS,      # 4
        "design.cta_clarity": Status.FAIL,        # 2
        "design.trust_feel": Status.WARN,         # 3
        "design.mobile_experience": Status.PASS,  # 5
        "design.freshness": Status.WARN,          # 3
    }
    assert all(c.category == Category.DESIGN for c in checks)
    # weights 3,3,2,2,1 -> (3 + 0 + 1 + 2 + 0.5) / 11 = 59
    design = next(c for c in score_audit(checks).categories if c.category == Category.DESIGN)
    assert design.score == 59


def test_no_judgement_gives_info_rows_and_partial_score():
    from app.ai.judge import design_placeholders
    rows = design_placeholders("skipped")
    assert len(rows) == 5 and all(c.status == Status.INFO for c in rows)
    assert all("skipped" in c.detail for c in rows)
    sc = score_audit(rows)
    assert Category.DESIGN in sc.missing
