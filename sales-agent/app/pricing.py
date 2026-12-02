"""
pricing.py — the only place prices come from.

LESSON: Never let an LLM make up a number that costs you money.
Prices live in knowledge/pricing.yaml, which a human edits. The agent can only
read them through the get_price_tiers tool, and the guardrail in agent/guards.py
blocks any ₹ amount in a reply that no tool returned. Two locks, one door.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from app.config import settings

SERVICE_ALIASES = {
    "website": "web_development", "web": "web_development", "site": "web_development",
    "web_development": "web_development", "landing page": "web_development",
    "ecommerce": "ecommerce", "store": "ecommerce", "shop": "ecommerce", "shopify": "ecommerce",
    "online store": "ecommerce",
    "app": "app_development", "mobile app": "app_development", "app_development": "app_development",
    "branding": "branding_design", "logo": "branding_design", "design": "branding_design",
    "branding_design": "branding_design",
    "video": "ai_videos_ads", "ads": "ai_videos_ads", "ai video": "ai_videos_ads",
    "ai_videos_ads": "ai_videos_ads",
    "growth": "growth_consulting", "consulting": "growth_consulting", "marketing": "growth_consulting",
    "growth_consulting": "growth_consulting",
}


def load_pricing(path: Path | None = None) -> dict:
    path = path or settings.knowledge_dir / "pricing.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def price_tiers(service: str, path: Path | None = None, allow_draft: bool | None = None) -> dict:
    allow_draft = settings.allow_draft_prices if allow_draft is None else allow_draft
    data = load_pricing(path)
    key = SERVICE_ALIASES.get(service.strip().lower(), service.strip().lower())
    entry = data["services"].get(key)
    known = ", ".join(data["services"])
    if entry is None:
        return {"service": service, "available": False,
                "reason": f"Unknown service. Known services: {known}. Hand off for anything else."}
    tiers = entry.get("tiers") or []
    if entry.get("status") != "confirmed" and not allow_draft:
        return {"service": entry["label"], "available": False,
                "reason": "No confirmed prices for this service. Do not quote any price; offer a call or hand off."}
    if not tiers:
        return {"service": entry["label"], "available": False,
                "reason": "This service is always quoted after a call. Offer a call; do not give a number."}
    return {
        "service": entry["label"], "available": True, "currency": data.get("currency", "INR"),
        "note": "Starting prices. Final price is in the written proposal after a call.",
        "tiers": [{"name": t["name"], "price_from": f"₹{t['price_from']:,}", "includes": t.get("includes", [])}
                  for t in tiers],
    }
