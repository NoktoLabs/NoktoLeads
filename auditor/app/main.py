"""
main.py — the HTTP API.

LESSON: Long jobs need the "submit, then poll" pattern.
An audit takes 30-60s. If POST /audits waited that long, browsers, proxies and
WhatsApp webhooks would time out. So:
    POST /audits           -> 202 Accepted + an id, returns in milliseconds
    (work happens in the background)
    GET  /audits/{id}      -> state: queued | running | done | failed
The client polls GET until state is done. Same pattern as video rendering,
payments, AI image generation, etc.

BackgroundTasks runs the job in the same process after the response is sent.
Fine for now. When we need many audits at once / survive restarts, we move to a
real queue (RQ/Celery + Redis) — that's a Week-2 upgrade.

Run:  uvicorn app.main:app      then open http://127.0.0.1:8000  (the site)
                                     or   http://127.0.0.1:8000/docs (the API)

LESSON (Day 3): one process serves both the API and the frontend.
The frontend in web/ is plain HTML/CSS/JS — no build step, no Node. FastAPI serves
it as static files, mounted LAST so the API routes above it win. Same origin means
no CORS setup. When traffic grows, put the static files on a CDN; the API is unchanged.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import store
from app.config import settings
from app.models import Audit, AuditCreated, AuditRequest, AuditState, UnlockRequest
from app.pipeline import new_audit_id, run_audit
from app.urls import UnsafeURLError, prepare_url


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init_db()  # runs once at startup
    yield


WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(
    title="Nokto Website Auditor",
    version="0.2.0",
    description="Audits a website for performance, SEO, mobile, trust and tech issues.",
    lifespan=lifespan,
)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/meta")
def meta():
    """Public settings the frontend needs."""
    return {
        "nokto_whatsapp": settings.nokto_whatsapp or None,
        "ai_enabled": bool(settings.llm_api_key),
    }


@app.post("/audits", response_model=AuditCreated, status_code=202)
async def create_audit(body: AuditRequest, background: BackgroundTasks):
    try:
        url = prepare_url(body.url)
    except UnsafeURLError as e:
        # 422 = "I understood your request, but the content is invalid".
        raise HTTPException(status_code=422, detail=str(e))

    audit = Audit(id=new_audit_id(), url=url, state=AuditState.QUEUED)
    store.save(audit)
    background.add_task(_run_and_save, audit.id, url)
    return AuditCreated(id=audit.id, state=audit.state, poll_url=f"/audits/{audit.id}")


async def _run_and_save(audit_id: str, url: str) -> None:
    running = store.get(audit_id)
    if running:
        running.state = AuditState.RUNNING
        store.save(running)
    try:
        # on_update saves after every finished step -> the frontend's live checklist.
        result = await run_audit(url, audit_id=audit_id, on_update=store.save)
    except Exception as e:  # last-resort safety net: never leave an audit stuck in "running"
        result = store.get(audit_id) or Audit(id=audit_id, url=url)
        result.state = AuditState.FAILED
        result.error = f"{type(e).__name__}: {e}"
    store.save(result)


@app.get("/audits/{audit_id}", response_model=Audit)
def get_audit(audit_id: str):
    audit = store.get(audit_id)
    if not audit:
        raise HTTPException(status_code=404, detail="Audit not found")
    return audit


@app.get("/audits/{audit_id}/summary")
def get_summary(audit_id: str):
    """Compact view: counts + only the problems, worst first. Handy while developing."""
    audit = get_audit(audit_id)
    order = {"fail": 0, "warn": 1}
    problems = sorted(
        (c for c in audit.checks if c.status.value in order),
        key=lambda c: (order[c.status.value], -c.weight),
    )
    return {
        "url": audit.final_url or audit.url,
        "state": audit.state,
        "duration_ms": audit.duration_ms,
        "score": audit.score.overall if audit.score else None,
        "grade": audit.score.grade if audit.score else None,
        "counts": audit.summary(),
        "score": audit.score,
        "pagespeed": {k: v.performance_score for k, v in audit.pagespeed.items()},
        "problems": [{"id": c.id, "status": c.status, "detail": c.detail, "fix": c.fix}
                     for c in problems],
        "warnings": audit.warnings,
        "error": audit.error,
    }


@app.get("/audits/{audit_id}/screenshots/{kind}")
def get_screenshot(audit_id: str, kind: str):
    if kind not in ("desktop", "mobile"):
        raise HTTPException(status_code=404, detail="kind must be desktop or mobile")
    audit = get_audit(audit_id)
    path = audit.desktop_screenshot if kind == "desktop" else audit.mobile_screenshot
    # While the audit is still running the path isn't saved yet, but the file may
    # already exist — serve it so the "running" screen can show it immediately.
    path = path or str(settings.screenshot_dir / f"{audit.id}_{kind}.png")
    if not Path(path).exists():
        raise HTTPException(status_code=404, detail="Screenshot not available")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/audits/{audit_id}/unlock")
def unlock(audit_id: str, body: UnlockRequest):
    """The WhatsApp gate. Saves the lead and marks the full report unlocked.
    NOTE: actually SENDING the report on WhatsApp needs the WhatsApp Business API —
    not wired yet. For now the lead lands in the `leads` table and Nokto follows up."""
    audit = get_audit(audit_id)
    if audit.state != AuditState.DONE:
        raise HTTPException(status_code=409, detail="Audit isn't finished yet")
    store.save_lead(audit.id, body.name, body.whatsapp, body.business_name,
                    audit.final_url or audit.url, audit.score.overall if audit.score else None)
    audit.unlocked = True
    store.save(audit)
    return {"ok": True, "whatsapp": body.whatsapp}


@app.get("/audits", response_model=list[Audit])
def list_audits(limit: int = 20):
    return store.recent(min(limit, 100))


# Mounted last: anything that isn't an API route above is served from web/.
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
