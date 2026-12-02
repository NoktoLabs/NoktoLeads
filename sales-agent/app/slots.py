"""
slots.py — free sales-call slots and bookings.

Week 1: slots come from working hours in .env, bookings live in SQLite.
Day 5+: swap `free_slots` / `book` for Google Calendar (freebusy + events.insert);
the tools in agent/tools.py don't change, because they only call these two functions.

LESSON: Time zones. Leads and Nokto are in India, so every slot is Asia/Kolkata
(UTC+05:30) and shown with its day name ("Thu 4 Dec, 3:00 PM"). Store ISO strings
WITH the offset so a time is never ambiguous later.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.config import settings
from app.store import Store

IST = timezone(timedelta(hours=5, minutes=30))
PER_DAY = 2  # offer at most two times per day, so the lead sees a spread of days


def label(dt: datetime) -> str:
    # strftime's %-d / %-I don't exist on Windows, so build the label by hand.
    hour = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    return f"{dt.strftime('%a')} {dt.day} {dt.strftime('%b')}, {hour}:{dt.minute:02d} {ampm}"


def _all_free(store: Store, days: int, now: datetime) -> list[datetime]:
    taken = store.booked_slots()
    work_days = {int(d) for d in settings.work_days.split(",") if d.strip()}
    step = timedelta(minutes=settings.call_minutes)
    earliest = now + timedelta(hours=2)  # no "in ten minutes" bookings
    out: list[datetime] = []
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for _ in range(days):
        if day.weekday() in work_days:
            t = day.replace(hour=settings.work_start_hour)
            end = day.replace(hour=settings.work_end_hour)
            while t + step <= end:
                if t >= earliest and t.isoformat() not in taken:
                    out.append(t)
                t += step
        day += timedelta(days=1)
    return out


def free_slots(store: Store, limit: int = 6, now: datetime | None = None) -> list[dict]:
    """Up to `limit` free slots over the next working days, two per day (late morning + afternoon)."""
    now = (now or datetime.now(IST)).astimezone(IST)
    by_day: dict[str, list[datetime]] = {}
    for t in _all_free(store, days=14, now=now):
        by_day.setdefault(t.date().isoformat(), []).append(t)
    picks: list[datetime] = []
    for times in by_day.values():
        morning = [t for t in times if t.hour < 13]
        afternoon = [t for t in times if t.hour >= 14]
        for group in (morning, afternoon):
            if group and len(picks) < limit:
                picks.append(group[len(group) // 2])
        if len(picks) >= limit:
            break
    return [{"start": t.isoformat(), "label": label(t)} for t in picks[:limit]]


def book(store: Store, lead_id: int, slot_start: str, now: datetime | None = None) -> dict:
    now = (now or datetime.now(IST)).astimezone(IST)
    try:
        start = datetime.fromisoformat(slot_start)
    except ValueError:
        return {"ok": False, "reason": "slot_start must be one of the ISO times check_slots returned."}
    if start.tzinfo is None:
        start = start.replace(tzinfo=IST)
    start = start.astimezone(IST)
    if start not in set(_all_free(store, days=14, now=now)):
        return {"ok": False, "reason": "That time is not free. Call check_slots again and offer one of those."}
    store.add_booking(lead_id, start.isoformat())
    return {"ok": True, "slot": start.isoformat(), "label": label(start),
            "minutes": settings.call_minutes, "with": "Nokto", "where": "WhatsApp call or Google Meet"}
