/*
 * Nokto Website Audit — frontend. Plain JS, no build step.
 *
 * Flow:  landing ──POST /audits──▶ running (poll GET /audits/{id}) ──▶ results ──▶ unlock gate
 *                                          └──── state=failed ────▶ error
 * The audit id lives in the URL (?audit=abc123), so a refresh or a shared link
 * re-opens the same report.
 *
 * SECURITY: page titles, AI text and check details come from OTHER people's websites.
 * Everything from the API goes through esc() before it touches innerHTML.
 */
(() => {
  "use strict";

  // ---------------------------------------------------------------- constants
  const POLL_MS = 1500;
  const EXPECTED_S = 45;

  const STEPS = [
    ["open", "Opening your website"],
    ["screenshots", "Taking desktop & mobile screenshots"],
    ["google", "Checking Google visibility"],
    ["phone", "Testing on a phone"],
    ["pagespeed", "Asking Google PageSpeed", "Google is timing your site on a mobile connection…"],
    ["ai", "AI reviewing your design", "Looking at your first screen like a designer would…"],
    ["score", "Calculating your score"],
  ];

  const TIPS = [
    "Most customers in India prefer WhatsApp over contact forms.",
    "A “Not secure” warning next to your address makes visitors leave before they read anything.",
    "Google mainly looks at the mobile version of your site when it decides your ranking.",
    "Your first screen should say what you do, where, and how to reach you.",
    "Real photos of your shop and team build more trust than stock images.",
    "A tap-to-call number gets more calls than one people have to copy.",
  ];

  const CAT = {
    trust: { name: "Trust", desc: "HTTPS, contact, WhatsApp, reviews" },
    seo: { name: "SEO", desc: "Can Google find and read you" },
    mobile: { name: "Mobile", desc: "Looks and works on a phone" },
    design: { name: "Design", desc: "AI review of your first screen" },
    tech: { name: "Tech", desc: "Links, errors, basics" },
    performance: { name: "Performance", desc: "Speed on a mobile connection" },
  };
  const MISSING_WHY = {
    performance: "Google PageSpeed didn't answer.",
    design: "The AI design review didn't run.",
  };
  const MISSING_SHORT = { performance: "speed data", design: "AI design review" };

  const GRADE = {
    Excellent: { cls: "excellent", color: "#1E7A46" },
    Good: { cls: "good", color: "#2357A6" },
    "Needs work": { cls: "needs-work", color: "#B45309" },
    Poor: { cls: "poor", color: "#B3261E" },
  };

  const ICON = {
    pass: (s = 22) => `<svg width="${s}" height="${s}" viewBox="0 0 22 22" role="img" aria-label="Pass"><circle cx="11" cy="11" r="11" fill="#1E7A46"/><path d="M6.5 11.5l3 3 6-6.5" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    warn: (s = 22) => `<svg width="${s}" height="${s}" viewBox="0 0 22 22" role="img" aria-label="Warning"><path d="M11 2.2L20.6 19H1.4Z" fill="#B45309" stroke="#B45309" stroke-width="2" stroke-linejoin="round"/><path d="M11 8.2v5" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/><circle cx="11" cy="16.2" r="1.3" fill="#fff"/></svg>`,
    fail: (s = 22) => `<svg width="${s}" height="${s}" viewBox="0 0 22 22" role="img" aria-label="Fail"><circle cx="11" cy="11" r="11" fill="#B3261E"/><path d="M7.5 7.5l7 7M14.5 7.5l-7 7" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/></svg>`,
    info: (s = 22) => `<svg width="${s}" height="${s}" viewBox="0 0 22 22" role="img" aria-label="Info"><circle cx="11" cy="11" r="10" fill="#fff" stroke="#0D1026" stroke-width="2"/><circle cx="11" cy="6.8" r="1.4" fill="#0D1026"/><path d="M11 10v6" stroke="#0D1026" stroke-width="2.2" stroke-linecap="round"/></svg>`,
    spin: () => `<svg class="spin" width="22" height="22" viewBox="0 0 24 24" role="img" aria-label="In progress"><circle cx="12" cy="12" r="9.5" fill="none" stroke="#EBD3DA" stroke-width="3"/><path d="M12 2.5a9.5 9.5 0 019.5 9.5" fill="none" stroke="#8A0E2E" stroke-width="3" stroke-linecap="round"/></svg>`,
    todo: () => `<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="none" stroke="#B9BBC8" stroke-width="2" stroke-dasharray="3 3"/></svg>`,
    lock: (s = 14, c = "#0D1026") => `<svg width="${s}" height="${s}" viewBox="0 0 14 14" fill="none" stroke="${c}" stroke-width="1.8" aria-hidden="true"><rect x="2" y="6" width="10" height="7"/><path d="M4.5 6V4a2.5 2.5 0 015 0v2"/></svg>`,
    wa: (s = 18, c = "#fff") => `<svg width="${s}" height="${s}" viewBox="0 0 20 20" fill="none" stroke="${c}" stroke-width="2" aria-hidden="true"><path d="M3 17l1.2-3.6A7.5 7.5 0 1110 17.5a7.4 7.4 0 01-3.5-.9L3 17z"/></svg>`,
    eye: () => `<svg width="14" height="14" viewBox="0 0 20 20" fill="none" stroke="#8A0E2E" stroke-width="2" aria-hidden="true"><path d="M1.5 10S5 4 10 4s8.5 6 8.5 6-3.5 6-8.5 6-8.5-6-8.5-6z"/><circle cx="10" cy="10" r="2.5"/></svg>`,
    arrow: () => `<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="#fff" stroke-width="2.4" aria-hidden="true"><path d="M3 10h13M11 4.5l5.5 5.5-5.5 5.5"/></svg>`,
    chev: () => `<svg class="chev" width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M4 7l6 6 6-6"/></svg>`,
  };

  // ---------------------------------------------------------------- helpers
  const $ = (sel, root = document) => root.querySelector(sel);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  const host = (url) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url || ""; } };
  const mmss = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  /** "Solid on phones. Weak on trust." -> last full stop in maroon, like the brand. */
  const brandStop = (text) => {
    const t = esc(text);
    return t.endsWith(".") ? `${t.slice(0, -1)}<span class="dot">.</span>` : t;
  };
  const gradeOf = (g) => GRADE[g] || null;
  const chip = (grade, extra = "") => {
    const g = gradeOf(grade);
    return `<span class="chip ${g ? `chip-${g.cls}` : "chip-none"}">${esc(extra)}${esc(grade || "No data")}</span>`;
  };

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    let body = null;
    try { body = await res.json(); } catch { /* empty body */ }
    if (!res.ok) {
      const detail = body && body.detail;
      const msg = Array.isArray(detail) ? detail.map((d) => d.msg.replace(/^Value error, /, "")).join(". ")
        : detail || `Something went wrong (${res.status}).`;
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return body;
  }

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };

  // ---------------------------------------------------------------- state
  const state = {
    meta: { nokto_whatsapp: null },
    audit: null,
    pollTimer: null,
    tickTimer: null,
    tipTimer: null,
    tipIndex: 0,
    startedAt: 0,
  };

  // ---------------------------------------------------------------- views
  const views = ["landing", "running", "results", "error"];
  function show(view) {
    views.forEach((v) => { $(`#view-${v}`).hidden = v !== view; });
    $("#cta").hidden = !(view === "landing" || view === "results");
    $("#header-timer").hidden = view !== "running";
    $("#header-note").hidden = view === "running";
    window.scrollTo(0, 0);
  }

  function stopTimers() {
    clearTimeout(state.pollTimer);
    clearInterval(state.tickTimer);
    clearInterval(state.tipTimer);
  }

  function setAuditInUrl(id) {
    const url = new URL(location.href);
    if (id) url.searchParams.set("audit", id); else url.searchParams.delete("audit");
    history.pushState({ id }, "", url);
  }

  // ---------------------------------------------------------------- WhatsApp links
  function waLink(text) {
    const n = state.meta.nokto_whatsapp;
    return n ? `https://wa.me/${encodeURIComponent(n)}?text=${encodeURIComponent(text)}` : "https://nokto.in";
  }
  function refreshWaLinks() {
    const site = state.audit ? host(state.audit.final_url || state.audit.url) : "";
    const score = state.audit && state.audit.score ? state.audit.score.overall : null;
    const about = site ? ` about my website audit for ${site}${score != null ? ` (score ${score}/100)` : ""}` : "";
    document.querySelectorAll("[data-talk]").forEach((a) => { a.href = waLink(`Hi Nokto, I'd like to talk${about}.`); });
    document.querySelectorAll("[data-call]").forEach((a) => { a.href = waLink(`Hi Nokto, I'd like to book a free 15-min call${about}.`); });
    $("#header-wa").href = waLink("Hi Nokto, I have a question about my website.");
  }

  // ================================================================ 1. LANDING
  function looksLikeUrl(raw) {
    const v = raw.trim();
    if (!v || /\s/.test(v)) return false;
    try {
      const u = new URL(/^[a-z]+:\/\//i.test(v) ? v : `https://${v}`);
      // "localhost" / IPs are allowed through for local testing; the server's SSRF check decides.
      return /^https?:$/.test(u.protocol) &&
        (/\.[a-z]{2,}$/i.test(u.hostname) || u.hostname === "localhost" || /^[\d.]+$/.test(u.hostname));
    } catch { return false; }
  }

  function setUrlError(form, errorEl, message) {
    form.classList.toggle("is-error", !!message);
    errorEl.hidden = !message;
    errorEl.innerHTML = message ? `${ICON.fail(18)}<span>${message}</span>` : "";
    const input = form.querySelector("input");
    if (message) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
  }

  async function startAudit(raw, form, errorEl) {
    if (!looksLikeUrl(raw)) {
      setUrlError(form, errorEl,
        `That doesn't look like a website address. Try something like <span class="mono">yourbusiness.com</span>`);
      form.querySelector("input").focus();
      return;
    }
    setUrlError(form, errorEl, "");
    const btn = form.querySelector("button");
    btn.disabled = true;
    try {
      const created = await api("/audits", { method: "POST", body: JSON.stringify({ url: raw.trim() }) });
      setAuditInUrl(created.id);
      openAudit(created.id, raw.trim());
    } catch (e) {
      setUrlError(form, errorEl, esc(e.message));
    } finally {
      btn.disabled = false;
    }
  }

  // ================================================================ 2. RUNNING
  function renderRunningShell(audit) {
    const url = audit.url;
    $("#view-running").innerHTML = `
      <div class="wrap">
        <div class="run-head">
          <div class="stack" style="gap:14px">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
              <p class="label">02 — Auditing</p><span class="url-chip">${esc(host(url))}</span>
            </div>
            <h1 class="h1">Reading your website<span class="dot">.</span></h1>
            <p class="lead">Usually 30–60 seconds. Keep this tab open — your results appear right here.</p>
          </div>
        </div>
        <div style="padding-top:22px">
          <div class="progress" role="progressbar" aria-label="Audit progress" aria-valuemin="0" aria-valuemax="100">
            <span id="run-bar" style="width:4%"></span>
          </div>
          <div class="progress-meta"><span id="run-step">Starting…</span><span id="run-left">About ${EXPECTED_S}s left</span></div>
        </div>
        <div class="run-grid">
          <ol class="steps card" id="run-steps"></ol>
          <div class="stack" style="gap:28px">
            <div class="shots-live">
              ${laptop(null, "run-desk")}
              ${phone(null, "run-mob")}
            </div>
            <aside class="tip" aria-live="off">
              <div class="tip-copy">
                <p class="label" id="tip-label">While you wait · 1 of ${TIPS.length}</p>
                <p class="tip-text" id="tip-text">${esc(TIPS[0])}</p>
              </div>
              <div class="tip-dots" id="tip-dots">${TIPS.map((_, i) => `<span class="${i === 0 ? "on" : ""}"></span>`).join("")}</div>
            </aside>
          </div>
        </div>
      </div>`;
  }

  function laptop(src, id, caption = "Desktop", overlay = "") {
    return `<figure class="laptop">
      <div class="laptop-bezel"><div class="laptop-screen" id="${id || ""}">
        ${src ? `<img src="${esc(src)}" alt="Desktop screenshot of the website">` : `<div class="shot-wait"></div>`}${overlay}
      </div></div>
      <div class="laptop-base" aria-hidden="true"></div>
      <figcaption class="frame-cap ${src ? "is-done" : ""}" id="${id ? `${id}-cap` : ""}">${src && id ? ICON.pass(14) : ""}${esc(caption)}</figcaption>
    </figure>`;
  }

  function phone(src, id, caption = "Mobile") {
    return `<figure class="phone">
      <div class="phone-bezel"><div class="phone-screen" id="${id || ""}">
        ${src ? `<img src="${esc(src)}" alt="Mobile screenshot of the website">` : `<div class="shot-wait"></div>`}
      </div></div>
      <figcaption class="frame-cap ${src ? "is-done" : ""}" id="${id ? `${id}-cap` : ""}">${src && id ? ICON.pass(14) : ""}${esc(caption)}</figcaption>
    </figure>`;
  }

  function updateRunning(audit) {
    const done = new Set(audit.progress || []);
    const activeKey = (STEPS.find(([k]) => !done.has(k)) || [])[0];
    $("#run-steps").innerHTML = STEPS.map(([key, label, sub]) => {
      if (done.has(key)) return `<li class="step">${ICON.pass()}<span>${esc(label)}</span></li>`;
      if (key === activeKey) {
        return `<li class="step is-active" aria-current="step">${ICON.spin()}<span>${esc(label)}${sub ? `<span class="step-sub">${esc(sub)}</span>` : ""}</span></li>`;
      }
      return `<li class="step is-todo">${ICON.todo()}<span>${esc(label)}</span></li>`;
    }).join("");

    const pct = Math.max(4, Math.round((100 * done.size) / STEPS.length));
    $("#run-bar").style.width = `${pct}%`;
    $("#run-bar").parentElement.setAttribute("aria-valuenow", String(pct));
    const n = Math.min(done.size + 1, STEPS.length);
    $("#run-step").textContent = `Step ${n} of ${STEPS.length}`;

    // Screenshots appear the moment they exist on the server.
    if (done.has("screenshots")) {
      [["desktop", "run-desk", "Desktop captured"], ["mobile", "run-mob", "Mobile captured"]].forEach(([kind, id, cap]) => {
        const box = $(`#${id}`);
        if (box && !box.querySelector("img")) {
          const img = new Image();
          img.alt = `${kind} screenshot of the website`;
          img.onload = () => {
            box.innerHTML = "";
            box.appendChild(img);
            const c = $(`#${id}-cap`);
            c.classList.add("is-done");
            c.innerHTML = `${ICON.pass(14)}${cap}`;
          };
          img.src = `/audits/${encodeURIComponent(audit.id)}/screenshots/${kind}?t=${Date.now()}`;
        }
      });
    }
  }

  function tick() {
    const s = Math.floor((Date.now() - state.startedAt) / 1000);
    $("#header-timer").textContent = mmss(s);
    const left = EXPECTED_S - s;
    const el = $("#run-left");
    if (el) el.textContent = left > 5 ? `About ${left}s left` : "Almost there…";
  }

  function rotateTip() {
    state.tipIndex = (state.tipIndex + 1) % TIPS.length;
    const i = state.tipIndex;
    const t = $("#tip-text");
    if (!t) return;
    t.textContent = TIPS[i];
    $("#tip-label").textContent = `While you wait · ${i + 1} of ${TIPS.length}`;
    [...$("#tip-dots").children].forEach((d, j) => d.classList.toggle("on", j === i));
  }

  async function poll(id) {
    try {
      const audit = await api(`/audits/${encodeURIComponent(id)}`);
      state.audit = audit;
      if (audit.state === "done") return showResults(audit);
      if (audit.state === "failed") return showError(audit);
      updateRunning(audit);
    } catch (e) {
      if (e.status === 404) return showError({ url: "", error: "We couldn't find that audit. It may have expired." });
      // network blip: keep polling
    }
    state.pollTimer = setTimeout(() => poll(id), POLL_MS);
  }

  async function openAudit(id, typedUrl) {
    stopTimers();
    let audit;
    try {
      audit = await api(`/audits/${encodeURIComponent(id)}`);
    } catch (e) {
      audit = { id, url: typedUrl || "", progress: [], state: "queued" };
      if (e.status === 404) return showError({ url: "", error: "We couldn't find that audit." });
    }
    state.audit = audit;
    refreshWaLinks();
    if (audit.state === "done") return showResults(audit);
    if (audit.state === "failed") return showError(audit);

    renderRunningShell(audit);
    show("running");
    state.startedAt = audit.created_at ? Math.min(Date.now(), Date.parse(audit.created_at)) : Date.now();
    state.tipIndex = 0;
    tick();
    updateRunning(audit);
    state.tickTimer = setInterval(tick, 1000);
    state.tipTimer = setInterval(rotateTip, 5000);
    state.pollTimer = setTimeout(() => poll(id), POLL_MS);
  }

  // ================================================================ 3. RESULTS
  function dial(score, grade) {
    const C = 540.35;
    const g = gradeOf(grade);
    const len = score == null ? 0 : (C * score) / 100;
    return `<div class="dial">
      <svg viewBox="0 0 200 200" role="img" aria-label="Overall score ${score ?? "unavailable"} out of 100${grade ? `, ${esc(grade)}` : ""}">
        <circle cx="100" cy="100" r="86" fill="none" stroke="#ECEDF2" stroke-width="16"/>
        <circle cx="100" cy="100" r="86" fill="none" stroke="${g ? g.color : "#C9CBD6"}" stroke-width="16"
          stroke-dasharray="${len.toFixed(1)} ${C}" transform="rotate(-90 100 100)"/>
      </svg>
      <div class="dial-num"><strong>${score ?? "—"}</strong><span>out of 100</span></div>
    </div>`;
  }

  function categoryCard(c) {
    const meta = CAT[c.category];
    const none = c.score == null;
    const g = gradeOf(c.grade);
    return `<div class="cat ${none ? "is-none" : ""}">
      <div class="cat-top"><span class="cat-name">${esc(meta.name)}</span>${chip(c.grade)}<span class="cat-score">${none ? "—" : c.score}</span></div>
      <div class="cat-num"><strong>${none ? "—" : c.score}</strong>${none ? "" : "<span>/100</span>"}</div>
      <div class="bar ${none ? "is-none" : ""}">${none ? "" : `<span style="width:${c.score}%;background:${g.color}"></span>`}</div>
      <span class="cat-desc">${esc(meta.desc)}</span>
      ${none ? `<span class="cat-note">${esc(MISSING_WHY[c.category] || "Not enough data.")} <button class="link-btn" style="padding:0" data-rerun type="button">Run again</button></span>` : ""}
    </div>`;
  }

  function checkRow(c) {
    return `<div class="row">${ICON[c.status]()}<div><strong>${esc(c.title)}</strong><p>${esc(c.detail)}${
      c.fix ? ` <span class="row-fix">→ ${esc(c.fix)}</span>` : ""}</p></div></div>`;
  }

  function fixCard(c, i) {
    const tag = c.category === "design" && c.value ? `Design · AI ${c.value}/5` : CAT[c.category].name;
    return `<li class="fix card">
      <div class="fix-top"><span class="fix-num">${String(i + 1).padStart(2, "0")}</span>
        <span class="fix-tags"><span class="tag">${esc(tag)}</span>${ICON[c.status](24)}</span></div>
      <h3>${esc(c.title)}</h3>
      <p>${esc(c.detail)}</p>
      <div class="fix-do"><span class="label">The fix</span><span>${esc(c.fix)}</span></div>
    </li>`;
  }

  function showResults(audit) {
    stopTimers();
    state.audit = audit;
    refreshWaLinks();
    const sc = audit.score || { categories: [], top_fixes: [], missing: [] };
    const checks = audit.checks || [];
    const byId = Object.fromEntries(checks.map((c) => [c.id, c]));
    const titleCheck = byId["seo.title"];
    const siteTitle = titleCheck && typeof titleCheck.value === "string" ? titleCheck.value : host(audit.final_url || audit.url);
    const siteHost = host(audit.final_url || audit.url);
    const unlocked = audit.unlocked || store.get(`unlocked:${audit.id}`) === "1";
    const id = encodeURIComponent(audit.id);
    const shot = (k) => (audit[`${k}_screenshot`] ? `/audits/${id}/screenshots/${k}` : null);
    const counts = checks.reduce((a, c) => { a[c.status] = (a[c.status] || 0) + 1; return a; }, {});
    const total = checks.length;
    const j = audit.judgement;

    const partial = sc.partial && sc.missing.length
      ? `<span class="badge-partial">${ICON.info(14)}Partial score — ${esc(sc.missing.map((m) => MISSING_SHORT[m] || m).join(" & "))} unavailable</span>` : "";

    // group checks by category, in the score's display order
    const order = sc.categories.length ? sc.categories.map((c) => c.category) : Object.keys(CAT);
    const groups = order.map((cat) => ({
      cat, score: sc.categories.find((c) => c.category === cat), items: checks.filter((c) => c.category === cat),
    })).filter((g) => g.items.length);
    const first = groups[0];
    const lockedCount = groups.slice(1).reduce((n, g) => n + g.items.length, 0);

    const groupHead = (g) => `<span class="group-name">${esc(CAT[g.cat].name)}</span>
      <span class="group-count">${g.items.length} checks · ${g.items.filter((c) => c.status === "fail").length} fail · ${g.items.filter((c) => c.status === "warn").length} warn</span>
      ${chip(g.score && g.score.grade, g.score && g.score.score != null ? `${g.score.score} · ` : "")}`;

    const openGroup = (g, isOpen) => `<details class="group ${isOpen ? "is-open" : ""}" ${isOpen ? "open" : ""}>
      <summary>${groupHead(g)}${ICON.chev()}</summary>
      <div class="rows">${g.items.map(checkRow).join("")}</div>
    </details>`;

    const lockedGroup = (g) => `<div class="group is-locked">
      <div class="group-head">${ICON.lock()}<span class="group-name">${esc(CAT[g.cat].name)}</span><span class="group-count">${g.items.length} checks</span></div>
      <div class="rows" aria-hidden="true" inert>${g.items.slice(0, 2).map(checkRow).join("")}</div>
    </div>`;

    const fixes = sc.top_fixes.map((fid) => byId[fid]).filter(Boolean);

    $("#view-results").innerHTML = `
    <div class="wrap">
      <div class="section" style="padding-top:28px">
        <div class="stack">
          <p class="label">Your audit report</p>
          <div class="site-row">
            <span class="monogram" aria-hidden="true">${esc((siteHost[0] || "?").toUpperCase())}</span>
            <div style="min-width:0"><div class="site-title">${esc(siteTitle)}</div><div class="mono">${esc(siteHost)}</div></div>
          </div>
          <h1 class="h1" style="margin-top:4px">${brandStop(sc.headline || "Here's what we found.")}</h1>
        </div>
      </div>

      <div class="section" style="padding-top:28px">
        <div class="score-grid">
          <div class="score-card card">
            <p class="label">01 — Your score</p>
            ${dial(sc.overall, sc.grade)}
            ${chip(sc.grade).replace("chip ", "chip grade-lg ")}
            ${partial}
            <p>${counts.fail || 0} problems, ${counts.warn || 0} warnings and ${counts.pass || 0} passes across ${total} checks.</p>
          </div>
          <div class="stack" style="gap:6px">
            <p class="label cats-label" style="margin-bottom:6px">By category</p>
            <div class="cats">${sc.categories.filter((c) => c.total).map(categoryCard).join("")}</div>
          </div>
        </div>
      </div>

      <div class="section">
        <div class="section-head"><p class="label">02 — What we saw</p><h2 class="h2">Your first screen, as customers see it<span class="dot">.</span></h2></div>
        <div class="saw">
          <div class="saw-shots">
            ${laptop(shot("desktop"), null, "Desktop · 1440px")}
            ${phone(shot("mobile"), null, "Mobile · 390px")}
          </div>
          ${j ? `<div class="saw-cards">
            <div class="saw-card card"><span class="label">${ICON.eye()}AI sees</span><strong>${esc(j.business_summary)}</strong>
              <span class="muted" style="font-size:14px">What a first-time visitor understands your business to be.</span></div>
            <div class="saw-card card is-issue"><span class="label">${ICON.fail(14)}Biggest visual issue</span><strong>${esc(j.biggest_visual_issue)}</strong></div>
          </div>` : `<div class="saw-cards"><div class="saw-card box"><span class="label">AI design review</span>
              <strong style="font-size:18px">Not available for this audit.</strong>
              <span class="muted" style="font-size:14px">Everything else below was checked normally.</span></div></div>`}
        </div>
      </div>

      <div class="section">
        <div class="section-head"><p class="label">03 — Top ${fixes.length || 3} fixes</p><h2 class="h2">${fixes.length ? "Fix these first" : "Nothing urgent to fix"}<span class="dot">.</span></h2></div>
        ${fixes.length ? `<ol class="fixes">${fixes.map(fixCard).join("")}</ol>`
          : `<div class="box empty-fixes">No failed or warning checks. Your site is in great shape.</div>`}
      </div>

      <div class="section" style="padding-bottom:64px">
        <div class="section-head">
          <p class="label">04 — All ${total} checks</p>
          <h2 class="h2">Every check, in plain English<span class="dot">.</span></h2>
          <div class="legend"><span>${ICON.pass(16)}Pass</span><span>${ICON.warn(16)}Warning</span><span>${ICON.fail(16)}Fail</span><span>${ICON.info(16)}Info</span></div>
        </div>
        ${unlocked || !first
          ? `<div class="groups">${groups.map((g, i) => openGroup(g, i === 0)).join("")}</div>`
          : `<div class="groups">
              ${openGroup(first, true)}
              <div class="locked-wrap">
                ${groups.slice(1).map(lockedGroup).join("")}
                <div class="lock-cta">
                  <p class="label">${lockedCount} more checks locked</p>
                  <strong>Get your full ${total}-point report on WhatsApp<span class="dot">.</span></strong>
                  <p>Every check with a plain-English fix, free.</p>
                  <button class="btn btn-on-dark" type="button" data-unlock>${ICON.wa()}Unlock free on WhatsApp</button>
                </div>
              </div>
            </div>`}
      </div>
    </div>`;

    $("#cta-label").textContent = "05 — Next step";
    $("#cta-sub").hidden = false;
    show("results");
  }

  // ================================================================ 4. UNLOCK GATE
  const dlg = $("#unlock");

  function openUnlock() {
    const a = state.audit;
    if (!a) return;
    $("#unlock-count").textContent = String((a.checks || []).length || 36);
    $("#unlock-host").textContent = host(a.final_url || a.url);
    $("#unlock-form-view").hidden = false;
    $("#unlock-success-view").hidden = true;
    dlg.classList.remove("is-success");
    $("#unlock-error").hidden = true;
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    setTimeout(() => $("#u-name").focus(), 50);
  }

  function fieldError(fieldId, msg) {
    const f = $(fieldId);
    f.classList.toggle("is-error", !!msg);
    const e = f.querySelector(".field-error");
    e.hidden = !msg;
    e.textContent = msg || "";
  }

  async function submitUnlock(ev) {
    ev.preventDefault();
    const name = $("#u-name").value.trim();
    const wa = $("#u-wa").value.replace(/\D/g, "").replace(/^(91|0)(?=\d{10}$)/, "");
    let ok = true;
    fieldError("#f-name", name ? "" : "Enter your name"); ok = ok && !!name;
    const waOk = /^[6-9]\d{9}$/.test(wa);
    fieldError("#f-wa", waOk ? "" : "Enter a 10-digit mobile number"); ok = ok && waOk;
    if (!ok) return;

    const btn = ev.target.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      await api(`/audits/${encodeURIComponent(state.audit.id)}/unlock`, {
        method: "POST",
        body: JSON.stringify({ name, whatsapp: wa, business_name: $("#u-biz").value.trim() || null }),
      });
      store.set(`unlocked:${state.audit.id}`, "1");
      state.audit.unlocked = true;
      $("#success-number").textContent = `+91 ${wa.slice(0, 5)} ${wa.slice(5)}`;
      $("#unlock-form-view").hidden = true;
      $("#unlock-success-view").hidden = false;
      dlg.classList.add("is-success");
      showResults(state.audit);  // re-render with every group open
    } catch (e) {
      const el = $("#unlock-error");
      el.hidden = false;
      el.innerHTML = `${ICON.fail(18)}<span>${esc(e.message)}</span>`;
    } finally {
      btn.disabled = false;
    }
  }

  // ================================================================ 5. ERROR
  function showError(audit) {
    stopTimers();
    const h = host(audit.url) || "that website";
    const typed = (audit.url || "").replace(/^https?:\/\//, "").replace(/\/$/, "");
    $("#view-error").innerHTML = `
      <div class="wrap"><div class="err-grid">
        <div class="stack" style="gap:20px">
          <div style="display:flex;align-items:center;gap:10px">${ICON.fail(24)}<p class="label" style="color:#B3261E">Audit stopped</p></div>
          <h1 class="h1" style="overflow-wrap:anywhere">We couldn't open ${esc(h)}<span class="dot">.</span></h1>
          <p class="lead">Check the address and try again — the site may be down, or the link may have a typo.</p>
          <form class="url-form card is-error" id="retry-form" novalidate>
            <label for="retry-url" class="sr">Your website address</label>
            <div class="url-field">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#0D1026" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9.5"/><path d="M2.5 12h19M12 2.5c2.8 3 2.8 16 0 19M12 2.5c-2.8 3-2.8 16 0 19"/></svg>
              <input id="retry-url" type="text" inputmode="url" autocapitalize="off" spellcheck="false" value="${esc(typed)}" placeholder="yourbusiness.com">
            </div>
            <button class="btn" type="submit">Try again</button>
          </form>
          <p class="form-error" id="retry-error" role="alert" hidden></p>
        </div>
        <div class="stack" style="gap:24px">
          <div class="box" style="padding:22px">
            <p class="label" style="color:#0D1026;margin-bottom:6px">Usually it's one of these</p>
            <ul class="reasons">
              <li><span class="mono">01</span><span><strong>A small typo</strong> — .com vs .in, or a missing letter</span></li>
              <li><span class="mono">02</span><span><strong>The site is down</strong> right now — try opening it in a new tab</span></li>
              <li><span class="mono">03</span><span><strong>It blocks automated visitors</strong> — we can check it by hand</span></li>
            </ul>
          </div>
          <a class="wa-card" data-talk href="${esc(waLink(`Hi Nokto, your audit couldn't open ${h}. Can you check it?`))}" target="_blank" rel="noopener">
            ${ICON.wa(22)}<span style="flex:1"><strong>Still stuck? Send us the link</strong><span>We'll audit it by hand and reply on WhatsApp.</span></span>
          </a>
        </div>
      </div></div>`;
    const form = $("#retry-form");
    form.addEventListener("submit", (e) => { e.preventDefault(); startAudit($("#retry-url").value, form, $("#retry-error")); });
    show("error");
  }

  // ================================================================ wiring
  function goHome() {
    stopTimers();
    state.audit = null;
    setAuditInUrl(null);
    $("#cta-label").textContent = "Next step";
    $("#cta-sub").hidden = true;
    refreshWaLinks();
    show("landing");
  }

  function route() {
    const id = new URLSearchParams(location.search).get("audit");
    if (id) openAudit(id); else goHome();
  }

  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-unlock],[data-close],[data-rerun],[data-home]");
    if (!t) return;
    if (t.matches("[data-unlock]")) openUnlock();
    else if (t.matches("[data-close]")) dlg.close();
    else if (t.matches("[data-home]")) { e.preventDefault(); goHome(); }
    else if (t.matches("[data-rerun]") && state.audit) {
      const target = state.audit.final_url || state.audit.url;
      goHome();
      $("#url").value = host(target);
      startAudit(target, $("#url-form"), $("#url-error"));
    }
  });
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); }); // tap the backdrop
  $("#unlock-form").addEventListener("submit", submitUnlock);
  $("#url-form").addEventListener("submit", (e) => {
    e.preventDefault();
    startAudit($("#url").value, $("#url-form"), $("#url-error"));
  });
  $("#url").addEventListener("input", () => setUrlError($("#url-form"), $("#url-error"), ""));
  window.addEventListener("popstate", route);

  api("/meta").then((m) => { state.meta = m || state.meta; refreshWaLinks(); }).catch(() => {});
  route();
})();
