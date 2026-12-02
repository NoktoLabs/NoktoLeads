# Nokto Sales Agent

A WhatsApp AI agent that follows up on Website Auditor leads. It explains the lead's audit, answers questions from Nokto's own documents, qualifies them, books a call, and hands tricky leads to a person.

> Status: **Week 1 core done** (Days 1–5 of the plan): knowledge base, RAG search, 7 tools, agent loop with price guardrail, SQLite log, terminal chat, eval runner with 15 starter cases, 35 offline tests. Next up: WhatsApp Cloud API webhook (Day 6).

## Setup (3 min)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env   — then paste LLM_API_KEY
```

The model can be Gemini (free key from Google AI Studio) or Llama 4 Maverick with the same DeepInfra key as the auditor. Pick the matching block in `.env`.

## Run

```bash
# 1. Chat with it as a lead (demo audit, no auditor needed)
python -m scripts.chat --show-tools
python -m scripts.chat --audit demo-good
python -m scripts.chat --audit <real audit id>    # needs the auditor running on :8000

# 2. No API key yet? Test the plumbing with a scripted model
python -m scripts.chat --fake --show-tools

# 3. Evals: real LLM against 15 scripted leads, prints the pass rate
python -m evals.run_evals
python -m evals.run_evals --only pricing --repeat 3

# 4. Tests (offline, < 1 s, no API key)
pytest -q
```

In the chat, `/lead` shows what the agent saved about you and `/quit` exits.

## Before real leads see it

1. **Read and fix `knowledge/`.** The agent repeats these files on WhatsApp. They're drafts written from Nokto's service list; anything wrong there will be said to leads.
2. **Set real prices in `knowledge/pricing.yaml`** and flip each service to `status: confirmed`. Draft prices are hidden: the agent offers a call instead of a number.
3. Keep `ALLOW_DRAFT_PRICES=0` everywhere except your own testing.

## How it works

| Piece | File | What it does |
|---|---|---|
| Agent loop | `app/agent/loop.py` | Model ↔ tools until it answers (max 6 rounds), then guardrails, then save |
| Tools | `app/agent/tools.py` | `get_audit`, `search_knowledge`, `get_price_tiers`, `check_slots`, `book_call`, `update_lead`, `handoff_to_human` |
| Prompt | `app/agent/prompts.py` | Stages, hard rules, WhatsApp style |
| Guardrails | `app/agent/guards.py` | Blocks any ₹ amount no tool returned, and any mention of team size; rewrite once, else safe fallback |
| RAG | `app/rag/search.py` | BM25 over `knowledge/*.md`, one chunk per `##` section |
| Prices | `app/pricing.py` + `knowledge/pricing.yaml` | The only source of numbers |
| Slots | `app/slots.py` | Free 15-min slots in IST from working hours; Google Calendar later |
| Auditor | `app/auditor.py` | Reads `/audits/{id}/summary`; `demo-*` ids come from `tests/fixtures/` |
| Store | `app/store.py` | SQLite: leads, messages, tool calls, bookings, handoffs |
| LLM | `app/llm.py` | OpenAI-compatible client with tool calling, retries; `ScriptedModel` for tests |
| First message | `app/templates.py` | The WhatsApp template to submit to Meta (`audit_ready`) |

## Layout

```
app/
  agent/        loop.py, tools.py, prompts.py, guards.py
  rag/          search.py
  auditor.py  config.py  llm.py  pricing.py  slots.py  store.py  templates.py
knowledge/      services.md, faq.md, case-studies.md, pricing.yaml
evals/          cases.yaml, run_evals.py   (results/ is git-ignored)
scripts/        chat.py
tests/          test_agent.py, fixtures/demo-low.json, demo-good.json
```

Every module starts with a `LESSON:` note on the idea behind it, same as the auditor.

## Not built yet

- WhatsApp Cloud API webhook and sending (Day 6–7)
- Google Calendar instead of local slots (Day 5 swap: only `app/slots.py` changes)
- Handoff alerts to your phone (now printed in the terminal)
- The other 15 eval cases and an LLM judge for tone (Day 8)
