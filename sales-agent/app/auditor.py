"""
auditor.py — read a lead's audit from the Website Auditor's API.

LESSON: Talk to other services over their API, not their database.
The auditor already exposes GET /audits/{id}/summary. Calling that (instead of
opening its SQLite file) means the auditor can change its tables, move servers
or switch to Postgres without breaking the agent. The two apps only share a contract.

Audit ids that start with "demo-" are read from tests/fixtures/ instead, so the
terminal chat and the evals work without the auditor running.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from app.config import settings


class AuditNotFound(Exception):
    pass


def _compact(summary: dict) -> dict:
    """Keep what a sales chat needs: score, grade, the worst problems with their fixes."""
    score = summary.get("score")
    if isinstance(score, dict):  # the auditor's /summary returns the full score object here
        grade = score.get("grade") or summary.get("grade")
        score = score.get("overall")
    else:
        grade = summary.get("grade")
    problems = [
        {"id": p.get("id"), "status": p.get("status"), "detail": p.get("detail"), "fix": p.get("fix")}
        for p in (summary.get("problems") or [])[:5]
    ]
    return {"url": summary.get("url"), "state": summary.get("state"), "score": score,
            "grade": grade, "problems": problems}


def get_audit_summary(audit_id: str, fixtures_dir: Path | None = None) -> dict:
    if audit_id.startswith("demo-"):
        path = (fixtures_dir or settings.fixtures_dir) / f"{audit_id}.json"
        if not path.exists():
            raise AuditNotFound(audit_id)
        return _compact(json.loads(path.read_text(encoding="utf-8")))

    url = f"{settings.auditor_base_url.rstrip('/')}/audits/{audit_id}/summary"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return _compact(json.loads(resp.read().decode("utf-8")))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise AuditNotFound(audit_id) from e
        raise
