# LEARN.md: building an AI website auditor (Days 1–3)

Read this alongside the code. Every file also has a `LESSON` block at the top.
The goal is to understand each decision well enough to defend it in an interview, not just to have working code.

---

## 0. The big picture

```
            ┌──────────────── runs in parallel ───────────────┐
URL ─► urls.py ─► fetch.py (Playwright)  ─► PageSnapshot ─┐
   (normalise +    pagespeed.py (Google) ─► PageSpeedResult ┴─► checks/ ─► list[CheckResult] ─► Audit
    SSRF check)                                                (32 rules)                       │
                                                                                     store.py (SQLite)
                                                                                     main.py  (API)
   ── Day 3+ ─► LLM vision judge ─► scoring ─► LLM report writer ─► PDF
```

**The design rule from the plan, now in code:**
- `fetch.py` and `pagespeed.py` **collect facts**. They never judge.
- `checks/` **judges facts** with deterministic rules. No network, no LLM.
- The LLM (Day 3) only does what rules *can't*: "is this CTA clear?", "does this design look dated?", and writing the report.

Why this matters: rules are **free, instant, and identical every run**. LLMs cost money, are slow, and vary between runs. Use each where it's strongest. If you say this in an AI interview, it signals you've built real systems, not just demos.

---

## 1. `models.py`: define the data first

Before writing any logic, we defined what every stage hands to the next:
`PageSnapshot → PageSpeedResult → CheckResult → Audit`.

**Pydantic** gives you four things from one class:
1. **Validation.** Wrong types fail loudly at the boundary.
2. **Serialisation.** `audit.model_dump_json()` gives you the API response and the DB row for free.
3. **Docs.** FastAPI reads these to build `/docs`.
4. **LLM structured output (Day 3).** You give the model a Pydantic schema and it *must* answer in that shape. This is how production AI systems stop LLMs from returning messy text.

**`str, Enum`** (`Status.PASS`) means a typo like `"passs"` crashes immediately instead of silently breaking your scoring.

**`CheckResult.id`** is stable (`"seo.meta_description"`). Evals, scoring weights and the report template all key off it, so never rename an id casually.

---

## 2. `urls.py`: SSRF, the security bug every URL-fetching app has

Your server visits URLs strangers send. Someone sends `http://169.254.169.254/latest/meta-data/`, which is the cloud metadata endpoint holding server credentials on AWS/GCP. Without protection, your auditor would fetch it and *screenshot your secrets back to the attacker*.

Fix: resolve the hostname and refuse if **any** IP it maps to is private, loopback or link-local (`ipaddress.ip_address(ip).is_global`).

**Known gaps (good interview talking points):**
- **Redirects:** a public URL can 302 to a private IP. A full fix intercepts every browser request (`page.route`) and re-checks it.
- **DNS rebinding:** a domain resolves public when you check, then private when the browser fetches. A full fix pins the resolved IP.
We note these instead of solving them now. Knowing where your protection stops is part of security engineering.

**Bug the tests caught:** `normalize_url("javascript:alert(1)")` crashed with a raw `ValueError`. We added `https://` in front, so Python parsed `javascript` as the host and `alert(1)` as the *port*. It's fixed now, and this is why you test with hostile input.

---

## 3. `fetch.py`: why a real browser

`requests.get("https://somesite")` returns the HTML the **server sent**. For React/Next/Wix/Framer sites, that's an empty shell; the content is built by JavaScript. **Playwright runs real Chromium**, so we get the HTML a human sees, plus:
- desktop (1440px) and mobile (390px, touch, iPhone UA) screenshots, which feed the LLM vision step on Day 3
- JavaScript errors
- broken images/files (any response ≥ 400)
- robots.txt, sitemap.xml, and the status of ~20 internal links

**`wait_until="load"`, not `"networkidle"`:** sites with chat widgets or analytics never go network-idle and would always time out.

**`context.request`** makes HTTP calls with the browser's cookies and no CORS limits. We use it for robots, sitemap and links.

### Three bugs we only found by running a real browser

These are the most valuable lessons in this file.

| Symptom | Cause | Fix |
|---|---|---|
| Page had `undefinedFunctionCall()` but we reported 3 *different* "JS errors" | Uncaught exceptions fire Playwright's **`pageerror`** event, not `console`. The 3 errors were `Failed to load resource: 404`, i.e. broken images. | Listen to `pageerror` for JS errors and `response` (status ≥ 400) for broken files, and keep the two separate. |
| A 1400px-wide page "fit the phone screen" | In mobile emulation, `window.innerWidth` **grows to match the content** (1408). Comparing `scrollWidth > innerWidth` can never fail. | Compare against `document.documentElement.clientWidth` (stays 390). |
| A page with no viewport tag "fit the phone screen" | Without a viewport tag, mobile Chrome shrinks the whole page to fit, so nothing scrolls sideways; it's just tiny. | Return INFO and let the viewport check own that failure. Never count one root cause twice. |

**Takeaway:** unit tests on fixtures prove the *logic*. Only end-to-end runs prove the *assumptions about the outside world*. You need both.

---

## 4. `async` and `asyncio.gather`

An audit spends ~95% of its time **waiting** on the network. `async` lets one process wait on many things at once:

```python
desktop, mobile = await asyncio.gather(_desktop_pass(...), _mobile_pass(...))   # 2 tabs at once
robots, sitemap, *links = await asyncio.gather(get(robots), get(sitemap), *[get(l) for l in links])
snapshot, psi = await asyncio.gather(fetch_page(...), fetch_both(...))           # browser + Google at once
```

PSI takes ~30s and the browser ~10s: sequential is 40s, parallel is ~30s.
`return_exceptions=True` means one failure doesn't cancel the others. You get the exception back as a value and decide what to do with it.

---

## 5. `pagespeed.py`: rent, don't build

Google's **PageSpeed Insights API** runs Lighthouse on Google's machines with a standard slow-phone + 4G profile. It's free (25k/day with a key) and gives the same numbers Google uses for ranking.

**Core Web Vitals (memorise these):**

| Metric | Means | Good | Poor |
|---|---|---|---|
| LCP | when the main content appears | ≤ 2.5s | > 4s |
| CLS | how much the layout jumps | ≤ 0.1 | > 0.25 |
| INP | responsiveness to taps (field data) | ≤ 200ms | > 500ms |
| TBT | lab proxy for INP (Lighthouse can't tap) | ≤ 200ms | > 600ms |

**Patterns in this file:**
- **Retry with exponential backoff** (1s, 2s, 4s) on 5xx/429 only. Retrying a 400 is pointless because it'll fail the same way.
- **Pure parser:** `parse_psi(dict)` has no network, so it's tested with a saved JSON file (`tests/fixtures/psi_mobile_sample.json`). Always split I/O from logic.

---

## 6. `checks/`: the Registry pattern

```python
@check("trust.whatsapp", TRUST, "WhatsApp contact", weight=2)
def whatsapp(ctx):
    ...
    return result(FAIL, "No WhatsApp link...", "Add a floating WhatsApp button...")
```

The decorator appends the function to `REGISTRY`, and `run_all_checks` loops over it.
- Adding a check means writing one function. Nothing else changes (open/closed principle).
- Each check is wrapped in `try/except`, so one weird page can't crash the audit.
- `PageContext` parses the HTML **once** (`@cached_property`) and every check shares it.

**Why the `trust/` category is the business moat:** generic SEO tools don't check for WhatsApp, a tap-to-call number, a Google Maps link or a © 2019 footer. For a Guntur boutique, those cost more customers than a slow LCP, and they make the best sales hooks for Nokto.

**`weight` (1–3)** is unused today. Day 3's scoring engine uses it, and `weight=0` (platform detection) means "info only, never scored".

---

## 7. `main.py`: submit, then poll

An audit takes 30–60s, and HTTP clients and WhatsApp webhooks time out long before that. So:

```
POST /audits {"url": "nokto.in"}   → 202 Accepted {"id": "a1b2c3", "poll_url": "/audits/a1b2c3"}   (in ms)
GET  /audits/a1b2c3                → {"state": "running"} ... {"state": "done", "checks": [...]}
```

`BackgroundTasks` runs the job after the response is sent, in the same process. Its limits: a server restart loses in-flight jobs, and there's no concurrency cap. The Week-2 upgrade is a real queue (RQ + Redis) with a worker process, which is a good interview answer to "how would you scale this?"

**Status codes used:** `202` accepted for later, `404` unknown id, `422` the URL is invalid or unsafe.

---

## 8. `store.py`: boring database first

SQLite: one file, no server, built into Python. We store the whole `Audit` as JSON plus a few indexed columns. Every other file goes through `save()` / `get()`, so swapping in Postgres later touches one file.

---

## 9. Tests

`pytest -q` runs 20 tests offline in under a second:
- `good_site.html` should pass 22 core checks.
- `bad_site.html` should flag 18 specific problems with specific severities.
- PSI parsing uses a saved response.
- URL safety covers cloud-metadata IPs, `file://` and `javascript:`.

This is the **seed of your eval set**. On Day 6, you'll do this with 30 real sites and *your own* manual verdicts, then measure how often the tool agrees with you. That number goes on your resume.

---

## 10. Your homework (do these yourself; that's how it sticks)

1. **Run it on 5 real sites**, including nokto.in, aquapzone.in and two Guntur prospects. Write down every verdict you *disagree* with. Those are bugs or bad thresholds, and that list starts your eval set.
2. **Add a check** `seo.favicon`: does the page have `<link rel="icon">`? It's ~10 lines in `checks/seo.py` plus one test assertion.
3. **Add a check** `trust.contact_form`: is there a `<form>` with an email or phone input?
4. **Break something on purpose:** set `PSI_TIMEOUT_S=1` and run the CLI. Watch it degrade gracefully (warnings, INFO checks) instead of crashing. Then explain *why* to yourself using section 4.
5. **Read** `fetch.py` top to bottom and explain each `page.on(...)` listener out loud.

---

## 11. Interview questions this project lets you answer

- *"How do you stop an LLM from hallucinating in a production pipeline?"* → Facts come from deterministic code; the LLM only judges and writes, with structured output; evals measure agreement.
- *"How do you handle a slow third-party API?"* → Timeouts, retry with backoff on 5xx only, parallel calls, graceful degradation.
- *"What's SSRF and how did you mitigate it?"* → Section 2, including the gaps.
- *"How would you scale this to 1,000 audits/hour?"* → Queue plus workers, browser pool, PSI key quota, caching recent audits per URL.
- *"Tell me about a bug you found."* → The `innerWidth` mobile-emulation bug in section 3.

---

## Day 3: what gets built

1. **LLM vision judge.** Send both screenshots and a few facts to a vision model and get back a Pydantic `UXJudgement` (offer clarity, CTA clarity, trust feel, mobile experience and design freshness, each scored 1–5 with a reason).
2. **Scoring engine.** Weighted 0–100 per category from `CheckResult.status × weight`.


---

## 12. Eval-driven fixes (from running it on real sites)

| Site | Tool said | Reality | Fix |
|---|---|---|---|
| nokto.in | Testimonials PASS | Matched the verb "review" | Needs a testimonials phrase, a rating, or review schema |
| aquapzone.in | No phone/WhatsApp/email/map | Homepage is a Water/Solar gateway; contact lives on inner pages | Render up to 2 inner pages (contact/about first, found via links **or sitemap.xml**) and search them too. Phone/WhatsApp only one click away = WARN, not PASS |
| aquapzone.in | Image formats FAIL | The only image was `logo.png` | Ignore logos/icons; FAIL needs at least 3 content images |
| aquapzone.in | *(nothing)* | "Enter Water/Solar World" are JS buttons, not links, so Google can't follow them | New check `seo.crawlable_links` |
| noktoprep.nokto.in | Testimonials PASS ('3 / 5') | It was a progress counter ("3 / 5 routines done"), not a rating | A bare "N / 5" needs a decimal (4.8/5) or a rating word (rated, reviews, stars, Google) within 40 characters |
| nokto.in, noktoprep | "PageSpeed mobile failed: " with no reason | Network errors can have an empty message | Every PageSpeed failure names its cause; a 429 without a key says to set `PSI_API_KEY` |

The pattern: **run → disagree → write a failing test → fix → test passes**. Every fix above has a regression test in `tests/test_checks.py`, so it can't silently come back. That loop *is* evals, and it's what makes an AI or automation system trustworthy.

New concept in `fetch.py`: **sitemap discovery**. When the homepage has no crawlable links, `sitemap.xml` is the only map of the site. We parse its `<loc>` entries, follow one level of sitemap *index*, and treat `www.` and bare domains as the same site.


---

## 13. Day 3a: `scoring.py`, product decisions written as arithmetic

```
check points   = pass 1 · warn 0.5 · fail 0     (info = not measured, ignored)
category score = Σ(points × weight) / Σ(weight of measured checks) × 100
overall        = weighted average of categories: trust 25, SEO 20, mobile 20, performance 15, design 15, tech 5
grade          = 90+ Excellent · 75+ Good · 50+ Needs work · <50 Poor
```

- **Don't fake precision.** If PageSpeed timed out, only 1 of 9 performance weight was measured. A category needs ≥ 50% of its weight measured, otherwise it's "no data" and the overall score is flagged `partial` ("Partial score — speed data unavailable").
- **Top 3 fixes** = fails before warnings, heavier checks first, and **at most one per category** on the first pass. Otherwise one bad category (often SEO) fills all three slots and the report feels repetitive.
- **Headline** ("Solid on phones. Weak on trust.") is picked from the best and worst category. It's deterministic, so it's testable, and it costs nothing.
- Every number is a named constant. When a client asks "why 71?", you can show the exact sum.

Interview angle: *"How do you make a score trustworthy?"* Explicit rules, no penalty for missing data, minimum evidence, and tests that pin the numbers.


---

## 14. Day 3b: the vision LLM judge (`app/ai/judge.py`)

**What it does:** sends the desktop and mobile screenshots plus a few *measured facts* to a vision model and gets back a filled-in form, `UXJudgement`, with five 1–5 ratings (offer clarity, CTA clarity, trust feel, mobile experience, design freshness), each with a reason and the visual evidence for it. Those become 5 normal `design.*` checks, so scoring and the report treat them like any other check.

**The core production-LLM pattern: schema → validate → repair once → fail gracefully**
1. **Schema:** the Pydantic model generates a JSON Schema, sent as `response_format` so the API constrains the reply.
2. **Validate:** `UXJudgement.model_validate_json(...)`. A score of 9 or a missing field fails here, not in your report.
3. **Repair once:** send the model its own bad answer plus the exact validation error, and ask again.
4. **Fail gracefully:** still invalid? Raise, and the pipeline records a warning and returns the audit without a Design score (marked *partial*). An LLM outage never kills an audit.
Extra robustness: strip ```json fences, and if a host rejects `json_schema` (HTTP 400), fall back to plain `json_object` mode.

**Grounding:** the prompt includes facts our rules measured ("WhatsApp: WARN, only on /contact") and says *never contradict them*. The model judges; the code knows.

**Provider-agnostic:** we only speak the OpenAI `/chat/completions` format, which DeepInfra, Together, OpenRouter, Gemini and OpenAI all accept. Meta retired its hosted Llama API on 6 July 2026; code hard-wired to it would be dead. Switching provider here means changing 3 lines in `.env`.

**Cost control:** screenshots are downscaled and JPEG-compressed before sending (about 3x fewer bytes in our test), temperature is 0, and every audit records `ai_usage` (model, tokens, calls, latency). On Day 6 you'll multiply that by price to get **cost per audit**, a number interviewers love.

**Testing LLM code without an LLM:** `judge_screenshots(..., post=fake)` takes the HTTP function as a parameter. `tests/test_judge.py` fakes 6 situations (clean, fenced, invalid-then-repaired, host without json_schema, never valid, bad API key) offline and for free.

**Honest limitation, worth saying in interviews:** the 1–5 ratings are only as good as the model. Day 6's eval job is to rate 30 sites yourself and measure how often the model is within ±1 of you.

**When there's no judgement** (no key, model down, `--no-ai`), `design_placeholders()` still adds the 5 design rows as INFO, so the check count and the results page keep the same shape and the score is marked *partial*.

**Facts in parallel.** The judge needs measured facts, and those rules only need the browser snapshot, so the pipeline runs them right after the browser, while PageSpeed is still loading. The AI review never waits for PSI.

---

## 15. Day 3c: live progress and the frontend

**Progress.** `pipeline.run_audit(on_update=...)` appends a `Step` to `audit.progress` the moment each milestone finishes. `main.py` passes `store.save`, so every step is written to SQLite and the frontend (polling every 1.5s) ticks its checklist for real. `fetch.py` calls `on_step` from inside the browser passes; desktop and mobile run in parallel, so steps can finish in any order. That's why the UI marks steps from a *set*, not a counter.

**Screenshots before the audit finishes.** The screenshot endpoint falls back to the conventional file path (`data/screenshots/{id}_{kind}.png`), so the running screen shows them as soon as they exist.

**Pipeline shape.** The AI review needs the screenshots but not PageSpeed, so it runs right after the browser, while PSI is still going: `max(browser + AI, PSI)` ≈ 30s instead of 50s.

**Frontend.** `web/` is plain HTML/CSS/JS with no build step, served by FastAPI from the same origin, so there's no CORS. It's mobile-first CSS with one breakpoint at 900px; the unlock gate is a native `<dialog>` that's a bottom sheet on phones and a modal on desktop. The audit id lives in the URL (`?audit=abc123`), so refresh or share re-opens the same report.

**XSS.** Page titles, check details and the AI's text all come from *other people's websites*. Someone could put `<script>` in their `<title>`. Everything from the API goes through `esc()` before `innerHTML`. Know this one for interviews.

**The unlock gate.** `POST /audits/{id}/unlock` validates the number (`UnlockRequest` normalises `+91 98765 43210` / `098765-43210` → `919876543210`), stores a row in `leads`, and sets `audit.unlocked`. **Honest limit:** the API returns all checks either way and the blur is only in the browser. That's fine for a lead magnet, but don't call it security. Actually *sending* the report on WhatsApp needs the WhatsApp Business API and is still to do.

---

## 16. Day 3 homework

1. Set `LLM_API_KEY` and run `python -m scripts.audit aquapzone.in`. Do you agree with every design score? Write down the ones you don't. These become eval cases.
2. Run the same site 3 times. How much do the AI scores move? Variance is a real production problem. The judge already uses `temperature=0`; try 0.7 in `app/ai/judge.py` and compare.
3. Change `CATEGORY_WEIGHTS` so trust counts 40. Which test breaks, and why is that a good thing?
4. Put `<title><img src=x onerror=alert(1)></title>` in a local test page and audit it with `ALLOW_PRIVATE_HOSTS=1`. Confirm the results page shows the text literally instead of running it.
5. Open the page on your phone (same Wi-Fi: `uvicorn app.main:app --host 0.0.0.0`, then visit your laptop's IP). Run an audit end to end.

## Interview questions Day 3 adds

- *"How do you get reliable JSON out of an LLM?"* → Send a JSON schema from Pydantic, validate the reply, send the error back and repair once, then degrade gracefully.
- *"How do you test code that calls an LLM?"* → Inject the HTTP function (`post=`), fake it in unit tests, and measure judgement quality separately with evals.
- *"How do you show progress for a 45-second job?"* → Persist milestones as they finish and have the client poll. The next step up is Server-Sent Events.

---

## Next: Day 4

1. **LLM report writer.** Turn checks, scores and the judgement into a client-friendly report (structured output again).
2. **PDF** in the Nokto theme, sent on WhatsApp after unlock.
3. **Queue.** Move audits from `BackgroundTasks` to RQ + Redis before running real ad traffic.
