"""
fetch.py — open the site in a real browser and collect raw evidence.

LESSON 1: Why a real browser (Playwright) instead of requests.get()?
  Modern sites (React, Next.js, Wix, Framer) send an almost-empty HTML shell and
  build the page with JavaScript. requests.get() sees the empty shell.
  Playwright runs Chromium, executes the JS, and gives us the HTML a human sees,
  plus screenshots, console errors, and layout facts (does it scroll sideways on mobile?).

LESSON 2: async.
  Fetching is I/O-bound: 95% of the time we're WAITING on the network.
  With async/await, one Python process can wait on many things at once
  (the page, robots.txt, sitemap.xml, 20 links) instead of one after another.
  asyncio.gather(...) = "start all of these, wake me when they're all done".

LESSON 3: Separate COLLECTING from JUDGING.
  This file never decides "good" or "bad". It only records facts into a PageSnapshot.
  checks/ does the judging. That split means we can re-run checks on a saved
  snapshot without hitting the network — essential for fast tests and evals.
"""

from __future__ import annotations

import asyncio
import html
import re
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit

from playwright.async_api import APIRequestContext, Browser, async_playwright

from app.config import settings
from app.models import ExtraPage, LinkCheck, PageSnapshot, Step

DESKTOP = {"width": 1440, "height": 900}
# iPhone-12-ish. We set is_mobile + has_touch so sites serve their mobile layout.
MOBILE = {"width": 390, "height": 844}
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
# Be honest about who we are. Some sites block unknown bots; a clear UA helps debugging.
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 NoktoAuditor/0.1"
)


class FetchError(RuntimeError):
    """The page could not be loaded at all (DNS failure, timeout, connection refused)."""


StepCallback = Callable[[Step], None]


def _noop(_step: Step) -> None:
    pass


async def fetch_page(url: str, audit_id: str, on_step: StepCallback | None = None) -> PageSnapshot:
    """`on_step` is called as each milestone finishes, so the UI can tick steps live
    (desktop and mobile run in parallel, so steps can finish in any order)."""
    settings.screenshot_dir.mkdir(parents=True, exist_ok=True)
    shots = settings.screenshot_dir
    emit = on_step or _noop
    shots_taken: set[str] = set()

    def shot_done(kind: str) -> None:
        shots_taken.add(kind)
        if len(shots_taken) == 2:
            emit(Step.SCREENSHOTS)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            # Desktop pass and mobile pass run IN PARALLEL — two tabs, one browser.
            desktop, mobile = await asyncio.gather(
                _desktop_pass(browser, url, shots / f"{audit_id}_desktop.png", emit, shot_done),
                _mobile_pass(browser, url, shots / f"{audit_id}_mobile.png", emit, shot_done),
            )
        finally:
            await browser.close()

    final_url, status_code, page_html, load_ms, console_errors, desktop_path, extras = desktop
    mobile_path, h_scroll = mobile

    return PageSnapshot(
        requested_url=url,
        final_url=final_url,
        status_code=status_code,
        html=page_html,
        load_ms=load_ms,
        desktop_screenshot=str(desktop_path),
        mobile_screenshot=str(mobile_path) if mobile_path else None,
        mobile_horizontal_scroll=h_scroll,
        console_errors=console_errors,
        **extras,
    )


async def _desktop_pass(browser: Browser, url: str, shot_path: Path,
                        emit: StepCallback = _noop, shot_done: Callable[[str], None] = _noop):
    context = await browser.new_context(viewport=DESKTOP, user_agent=DESKTOP_UA)
    page = await context.new_page()

    js_errors: list[str] = []
    broken_resources: list[str] = []

    # Event listeners — callbacks Playwright fires as the page runs.
    # GOTCHA (found by testing!): an uncaught exception like `foo is not defined`
    # fires "pageerror", NOT "console". And a 404 image shows up in the console as
    # "Failed to load resource", which is a broken asset, not a JS bug. So we listen
    # to three separate events and keep the two kinds of problem apart.
    page.on("pageerror", lambda err: js_errors.append(str(err)[:300]))
    page.on(
        "console",
        lambda msg: js_errors.append(msg.text[:300])
        if msg.type == "error" and not msg.text.startswith("Failed to load resource")
        else None,
    )
    page.on(
        "response",
        lambda r: broken_resources.append(f"{r.status} {r.url}")
        if r.status >= 400 and r.url != url and not r.url.endswith("favicon.ico")
        else None,
    )

    start = time.perf_counter()
    try:
        # "load" = all resources fetched. We don't wait for "networkidle":
        # sites with chat widgets / analytics never go idle and would time out.
        response = await page.goto(url, wait_until="load", timeout=settings.nav_timeout_ms)
    except Exception as e:  # playwright raises its own TimeoutError / Error types
        await context.close()
        raise FetchError(f"Could not load {url}: {e}") from e
    load_ms = int((time.perf_counter() - start) * 1000)
    emit(Step.OPEN)

    # Give lazy JS (sliders, popups, late-rendered content) a moment.
    await page.wait_for_timeout(1500)

    final_url = page.url
    page_html = await page.content()  # the RENDERED DOM, not the raw server response
    await page.screenshot(path=str(shot_path), full_page=False)  # above-the-fold only
    shot_done("desktop")

    # Collect same-site links from the rendered page for the broken-link check.
    hrefs: list[str] = await page.eval_on_selector_all(
        "a[href]", "els => els.map(e => e.getAttribute('href'))"
    )

    # context.request shares cookies with the page and is NOT blocked by CORS.
    extras = await _collect_site_files(context.request, final_url, hrefs)
    emit(Step.GOOGLE)

    extras["broken_resources"] = broken_resources[:20]
    home_js_errors = js_errors[:20]  # snapshot now: the listeners keep firing on inner pages

    # EVAL FIX (found on aquapzone.in): the homepage was a "choose Water / Solar" gateway
    # with no contact details, so trust checks failed even though the inner pages have them.
    # A real visitor clicks through, so we also render the 1-2 pages most likely to hold
    # contact info. Note: we reuse the SAME tab after the homepage screenshot is taken.
    extra_pages = []
    for extra_url in _pick_extra_pages(final_url, hrefs, extras["sitemap_urls"]):
        try:
            r = await page.goto(extra_url, wait_until="load", timeout=settings.nav_timeout_ms)
            await page.wait_for_timeout(800)
            extra_pages.append(ExtraPage(url=page.url, status_code=r.status if r else None,
                                         html=await page.content()))
        except Exception:
            continue  # an inner page failing must not fail the audit
    extras["extra_pages"] = extra_pages

    await context.close()
    return (
        final_url,
        response.status if response else None,
        page_html,
        load_ms,
        home_js_errors,
        shot_path,
        extras,
    )


async def _mobile_pass(browser: Browser, url: str, shot_path: Path,
                       emit: StepCallback = _noop, shot_done: Callable[[str], None] = _noop):
    context = await browser.new_context(
        viewport=MOBILE, user_agent=MOBILE_UA, is_mobile=True, has_touch=True,
        device_scale_factor=2,
    )
    page = await context.new_page()
    try:
        await page.goto(url, wait_until="load", timeout=settings.nav_timeout_ms)
        await page.wait_for_timeout(1500)
        await page.screenshot(path=str(shot_path), full_page=False)
        shot_done("mobile")
        # Classic broken-mobile symptom: content wider than the screen -> sideways scrolling.
        # GOTCHA (found by testing!): in mobile emulation window.innerWidth GROWS to fit
        # overflowing content (1408 on a 390 screen), so comparing against it never fails.
        # documentElement.clientWidth stays at the real layout width. +2px for rounding.
        h_scroll = await page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2"
        )
        emit(Step.PHONE)
        return shot_path, bool(h_scroll)
    except Exception:
        # Mobile pass failing shouldn't kill the whole audit; checks will mark it unknown.
        return None, None
    finally:
        await context.close()


async def _collect_site_files(req: APIRequestContext, base_url: str, hrefs: list[str]) -> dict:
    """robots.txt, sitemap.xml, and a sample of internal links — all fetched concurrently."""
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(base_url))

    links = _internal_links(base_url, hrefs)[: settings.max_links_to_check]

    robots, sitemap, *link_results = await asyncio.gather(
        _get(req, f"{origin}/robots.txt", want_body=True),
        _get(req, f"{origin}/sitemap.xml", want_body=True),
        *[_get(req, link, head=True) for link in links],
    )

    # If sitemap.xml 404s, robots.txt may point to the real one (e.g. /sitemap_index.xml).
    sitemap_status, sitemap_body = sitemap
    robots_status, robots_body = robots
    if sitemap_status != 200 and robots_status == 200 and robots_body:
        for line in robots_body.splitlines():
            if line.lower().startswith("sitemap:"):
                alt = line.split(":", 1)[1].strip()
                sitemap_status, sitemap_body = await _get(req, alt, want_body=True)
                break

    # A sitemap INDEX lists other sitemaps, not pages: follow the first one.
    sitemap_urls = _sitemap_locs(sitemap_body)
    if sitemap_body and "<sitemapindex" in sitemap_body and sitemap_urls:
        sitemap_urls = _sitemap_locs((await _get(req, sitemap_urls[0], want_body=True))[1])

    return {
        "robots_txt_status": robots_status,
        "robots_txt": robots_body[:5000] if robots_body else None,
        "sitemap_status": sitemap_status,
        "sitemap_urls": sitemap_urls[:200],
        "checked_links": [
            LinkCheck(url=link, status_code=res[0]) for link, res in zip(links, link_results)
        ],
    }


LOC_RE = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.I | re.S)
# Pages most likely to hold phone / address / WhatsApp, best first.
CONTACT_HINTS = ("contact", "reach", "get-in-touch", "enquir", "about", "location")


def _sitemap_locs(body: str | None) -> list[str]:
    return [html.unescape(u) for u in LOC_RE.findall(body or "")]


def _bare_host(url: str) -> str:
    """'www.aquapzone.in' and 'aquapzone.in' are the same site."""
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _pick_extra_pages(home_url: str, hrefs: list[str], sitemap_urls: list[str]) -> list[str]:
    home = home_url.rstrip("/")
    candidates = [u for u in _internal_links(home_url, hrefs) + [
        u for u in sitemap_urls if _bare_host(u) == _bare_host(home_url)
    ] if u.rstrip("/") != home]
    candidates = list(dict.fromkeys(candidates))  # de-duplicate, keep order

    picked = [u for hint in CONTACT_HINTS for u in candidates if hint in u.lower()]
    picked = list(dict.fromkeys(picked))
    if not picked:
        # Gateway pages (aquapzone.in): no contact page found, so sample the first section pages.
        picked = candidates
    return picked[: settings.max_extra_pages]


def _internal_links(base_url: str, hrefs: list[str]) -> list[str]:
    """Absolute, de-duplicated, same-site http(s) links, without #fragments."""
    host = _bare_host(base_url)
    seen: dict[str, None] = {}  # dict keeps insertion order = stable results
    for href in hrefs:
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(base_url, href).split("#")[0]
        parts = urlsplit(absolute)
        if parts.scheme in ("http", "https") and _bare_host(absolute) == host:
            seen[absolute] = None
    return list(seen)


async def _get(req: APIRequestContext, url: str, head: bool = False, want_body: bool = False):
    """Returns (status_code | None, body | None). Never raises — failures become None."""
    try:
        method = req.head if head else req.get
        r = await method(url, timeout=10_000, max_redirects=5)
        status = r.status
        # Some servers reject HEAD (405) but serve GET fine; retry before calling it broken.
        if head and status in (403, 405):
            r = await req.get(url, timeout=10_000, max_redirects=5)
            status = r.status
        body = (await r.text()) if want_body and status == 200 else None
        return status, body
    except Exception:
        return None, None
