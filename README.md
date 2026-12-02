# NoktoLeads

Nokto's lead engine, in two apps that talk over HTTP:

| App | Folder | What it does |
|---|---|---|
| **Website Auditor** | [`auditor/`](auditor/) | Audits any website (real browser, PageSpeed, 30+ checks, AI design review), scores it 0–100, and unlocks the full report for a WhatsApp number |
| **Sales Agent** | [`sales-agent/`](sales-agent/) | WhatsApp AI agent that follows up on those leads: explains the audit, answers from Nokto's docs (RAG), qualifies, books a call, hands off to a person |

```
Meta ad  ->  auditor (audit + unlock)  ->  sales-agent (WhatsApp follow-up)  ->  booked call
```

Each folder has its own README, `requirements.txt`, `.env.example` and tests. Run them separately:

```bash
cd auditor      && python -m venv .venv && pip install -r requirements.txt && uvicorn app.main:app
cd sales-agent  && python -m venv .venv && pip install -r requirements.txt && python -m scripts.chat
```

The sales agent reads audits from the auditor's API (`AUDITOR_BASE_URL`, default `http://127.0.0.1:8000`).
