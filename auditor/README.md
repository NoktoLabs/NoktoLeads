# Nokto Website Auditor

Give it a URL; it opens the site in a real browser (desktop + mobile), pulls Google PageSpeed data, runs 33 rule checks across **performance, SEO, mobile, trust and tech**, asks a vision LLM (Llama 4 Maverick by default) to review the design from the screenshots (5 more checks), and scores it all 0–100. A mobile-first web page shows the results and unlocks the full report in exchange for a WhatsApp number.

> Status: **Days 1–3 done**: fetch, PageSpeed, 33 rule checks, 0–100 scoring, Llama 4 vision design review, live web UI and the WhatsApp unlock gate, API, tests. Next up: the AI-written report and PDF (Day 4).

## Setup (5 min)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env        # then paste PSI_API_KEY and LLM_API_KEY
```

- **PageSpeed key** (free): Google Cloud Console → enable **PageSpeed Insights API** → Credentials → API key.
- **NOKTO_WHATSAPP**: Nokto's number (e.g. `919876543210`) for the "Talk to Nokto" buttons.

AI design review: create an account at any OpenAI-compatible host serving **Llama 4 Maverick** (DeepInfra is the default; Together and OpenRouter work too), put the key in `LLM_API_KEY`, and pick the matching `LLM_BASE_URL` / `LLM_MODEL` block in `.env.example`. Gemini's free tier also works. Without a key, audits still run and the score is marked *partial*.

## Run

```bash
# 1. The website + API
uvicorn app.main:app
# open http://127.0.0.1:8000        → the audit page (landing → running → results → unlock)
# open http://127.0.0.1:8000/docs   → the API

# 2. Terminal, no server (best while developing)
python -m scripts.audit nokto.in --no-psi --no-ai   # ~10s, browser checks only
python -m scripts.audit nokto.in                    # ~40s, everything incl. score

# 3. Tests (offline, < 1s, no API keys needed)
pytest -q
```

**Windows note:** don't use `uvicorn --reload` on Windows. Playwright needs the Proactor event loop, and reload mode switches it off, which gives `NotImplementedError`. Run without `--reload`, or use WSL.

## API

| Method | Path | What |
|---|---|---|
| POST | `/audits` `{"url": "nokto.in"}` | start an audit → `202 {id, poll_url}` |
| GET | `/audits/{id}` | full audit: `state`, live `progress`, `checks`, `judgement`, `score` |
| GET | `/audits/{id}/summary` | compact: score, grade, problems only |
| GET | `/audits/{id}/screenshots/{desktop\|mobile}` | PNG (available while the audit is still running) |
| POST | `/audits/{id}/unlock` `{"name", "whatsapp", "business_name"}` | saves the lead, unlocks the full report |
| GET | `/meta` | public settings for the frontend |

Leads land in the `leads` table in `data/audits.db`. Sending the report *on WhatsApp* is not wired yet (needs the WhatsApp Business API).

## Layout

```
app/
  models.py       data contracts (Pydantic) — read this first
  config.py       env-var settings
  urls.py         URL normalising + SSRF protection
  fetch.py        Playwright: HTML, screenshots, JS errors, broken files, robots/sitemap/links
  pagespeed.py    Google PSI client + parser
  checks/         one file per category; each check is a small decorated function
  ai/judge.py     vision LLM review of the screenshots -> 5 design checks (schema, validate, repair once)
  scoring.py      0-100 per category + overall, grade, top 3 fixes, headline  (Day 3)
  pipeline.py     browser -> AI review, in parallel with PSI; then checks + score
  store.py        SQLite: audits + leads
  main.py         FastAPI routes + serves web/
web/              the frontend: index.html, styles.css, app.js (no build step)
scripts/audit.py  CLI
tests/            fixture HTML + unit tests (checks, scoring, judge, models, urls)
LEARN.md          the "why" behind every decision — read it
```
