"""
templates.py — the first message a lead gets.

LESSON: WhatsApp's 24-hour rule.
A business can only send free-form messages within 24 hours of the customer's
last message. To START a conversation (or restart one after 24 hours of silence)
you must send a pre-approved template. This is that template's text, with
{{1}} {{2}} {{3}} as the variables Meta fills in. Submit it in WhatsApp Manager
on Day 1; approval can take a while. Keep it plain and useful, not salesy,
or it gets rejected.

Template name: audit_ready  ·  Category: Utility  ·  Language: English
"""

from __future__ import annotations

AUDIT_READY_TEMPLATE = (
    "Hi {{1}}, your Nokto website audit for {{2}} is ready. It scored {{3}}/100.\n"
    "Reply YES and I'll walk you through the top 3 fixes. Reply STOP to opt out."
)


def audit_ready(name: str | None, site: str | None, score: int | None) -> str:
    return (AUDIT_READY_TEMPLATE
            .replace("{{1}}", name or "there")
            .replace("{{2}}", site or "your website")
            .replace("{{3}}", str(score) if score is not None else "?"))
