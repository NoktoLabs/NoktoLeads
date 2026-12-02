"""
agent/guards.py — checks every reply BEFORE it is sent.

LESSON: Guardrails are code that runs after the model, not words in the prompt.
The model is told never to invent a price. This file makes sure: it pulls every
money amount out of the draft reply and checks each one was returned by a tool
in this conversation. If not, the loop asks the model to rewrite once, and if it
still fails, sends a safe fallback. The lead never sees an invented price.
"""

from __future__ import annotations

import re

_MONEY = re.compile(
    r"(?:(?:₹|rs\.?|inr)\s*(?P<a>\d[\d,]*(?:\.\d+)?)\s*(?P<au>k|lakh|lakhs|lac|l)?\b)"
    r"|(?:\b(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?P<bu>k|lakh|lakhs|lac|thousand)\b(?:\s*(?:rupees|rs|inr))?)"
    r"|(?:\b(?P<c>\d[\d,]*)\s*(?:rupees|inr|/-))",
    re.IGNORECASE,
)
_UNITS = {None: 1, "": 1, "k": 1_000, "thousand": 1_000, "lakh": 100_000, "lakhs": 100_000,
          "lac": 100_000, "l": 100_000}

_TEAM = re.compile(
    r"\b(?:team of \d+|\d+[- ](?:person|people|member|members|developer|developers|designers?)\b|"
    r"(?:small|tiny) team)", re.IGNORECASE)


def money_amounts(text: str) -> set[int]:
    out: set[int] = set()
    for m in _MONEY.finditer(text or ""):
        num = m.group("a") or m.group("b") or m.group("c")
        unit = (m.group("au") or m.group("bu") or "").lower()
        try:
            value = float(num.replace(",", ""))
        except (TypeError, ValueError):
            continue
        out.add(int(round(value * _UNITS.get(unit, 1))))
    return out


def allowed_amounts(tool_text: str) -> set[int]:
    """Amounts a tool returned: '₹25,000' in pricing results, plus raw numbers like 25000."""
    allowed = money_amounts(tool_text)
    allowed |= {int(n.replace(",", "")) for n in re.findall(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{4,}\b", tool_text or "")}
    return allowed


def check_reply(reply: str, tool_text: str) -> list[str]:
    """Return a list of problems; empty = safe to send."""
    problems = []
    invented = money_amounts(reply) - allowed_amounts(tool_text)
    if invented:
        shown = ", ".join(f"₹{a:,}" for a in sorted(invented))
        problems.append(f"The reply states {shown}, which no tool returned. Remove every price that did not "
                        f"come from get_price_tiers; if none is available, offer the call instead.")
    if _TEAM.search(reply or ""):
        problems.append("The reply talks about the size of Nokto's team. Never mention team size; remove it.")
    return problems


SAFE_FALLBACK = ("Good question. The exact price depends on what you need, so I don't want to guess. "
                 "Want me to set up a free 15-minute call with Nokto to go through it?")
