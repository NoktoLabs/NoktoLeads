"""
checks/performance.py — turn PageSpeed numbers into verdicts, plus a couple of
HTML-only checks that work even when PSI is down.

LESSON: thresholds come from Google's published Core Web Vitals, not our opinion.
Citing the source ("Google considers LCP over 4s poor") makes the report credible.
"""

from urllib.parse import urlsplit

from app.checks.base import PageContext, check, result
from app.models import Category, Status

PASS, WARN, FAIL, INFO = Status.PASS, Status.WARN, Status.FAIL, Status.INFO
PERF = Category.PERFORMANCE


def _grade(value: float, good: float, poor: float):
    """Google's 3-band model: <= good is PASS, > poor is FAIL, in between WARN."""
    if value <= good:
        return PASS
    return FAIL if value > poor else WARN


def _mobile(ctx: PageContext):
    # We judge on MOBILE numbers: it's the harsher test and what most users experience.
    return ctx.pagespeed.get("mobile")


@check("perf.lcp", PERF, "Main content load time (LCP)", weight=3)
def lcp(ctx: PageContext):
    ps = _mobile(ctx)
    if not ps or ps.lcp_ms is None:
        return result(INFO, "LCP unavailable (PageSpeed data missing).")
    s = ps.lcp_ms / 1000
    status = _grade(ps.lcp_ms, 2500, 4000)
    if status == PASS:
        return result(PASS, f"Main content appears in {s:.1f}s on mobile (Google 'good' is ≤ 2.5s).", value=ps.lcp_ms)
    return result(status, f"Main content takes {s:.1f}s to appear on a mobile connection (Google 'good' is ≤ 2.5s).",
                  "Compress and resize the hero image (WebP), preload it, and cut render-blocking scripts.",
                  ps.lcp_ms)


@check("perf.cls", PERF, "Layout stability (CLS)", weight=2)
def cls(ctx: PageContext):
    ps = _mobile(ctx)
    if not ps or ps.cls is None:
        return result(INFO, "CLS unavailable (PageSpeed data missing).")
    status = _grade(ps.cls, 0.1, 0.25)
    if status == PASS:
        return result(PASS, f"Layout is stable (CLS {ps.cls:.2f}).", value=ps.cls)
    return result(status, f"Content jumps around while loading (CLS {ps.cls:.2f}; good is ≤ 0.1).",
                  "Set width/height on images and reserve space for banners, fonts and embeds.", ps.cls)


@check("perf.tbt", PERF, "Responsiveness (TBT)", weight=2)
def tbt(ctx: PageContext):
    ps = _mobile(ctx)
    if not ps or ps.tbt_ms is None:
        return result(INFO, "TBT unavailable (PageSpeed data missing).")
    status = _grade(ps.tbt_ms, 200, 600)
    if status == PASS:
        return result(PASS, f"Page responds quickly (TBT {ps.tbt_ms:.0f}ms).", value=ps.tbt_ms)
    return result(status, f"Page freezes for {ps.tbt_ms:.0f}ms while loading scripts (good is ≤ 200ms).",
                  "Remove unused plugins/scripts and defer third-party widgets.", ps.tbt_ms)


@check("perf.page_weight", PERF, "Page size", weight=1)
def page_weight(ctx: PageContext):
    ps = _mobile(ctx)
    if not ps or ps.total_bytes is None:
        return result(INFO, "Page size unavailable.")
    mb = ps.total_bytes / 1_000_000
    # Lighthouse flags > ~5MB as "enormous network payloads"; 2-3MB is the healthy zone.
    status = PASS if mb <= 2.5 else WARN if mb <= 5 else FAIL
    if status == PASS:
        return result(PASS, f"Page weighs {mb:.1f} MB.", value=ps.total_bytes)
    return result(status, f"Page weighs {mb:.1f} MB — slow and costly on mobile data.",
                  "Compress images, lazy-load below-the-fold media, and drop unused fonts/scripts.",
                  ps.total_bytes)


@check("perf.image_formats", PERF, "Modern image formats", weight=1)
def image_formats(ctx: PageContext):
    # Works from HTML alone — no PSI needed.
    srcs = [(img.get("src") or img.get("data-src") or "") for img in ctx.soup.find_all("img")]
    paths = [urlsplit(s).path.lower() for s in srcs if s and not s.startswith("data:")]
    if not paths:
        return result(INFO, "No images to evaluate.")
    # EVAL FIX (found on aquapzone.in): a single logo.png made this FAIL. Logos/icons are
    # tiny and often need PNG transparency — not where the weight is. Ignore them, and
    # don't FAIL a page over one or two images.
    icon_words = ("logo", "icon", "favicon", "sprite")
    legacy = [p for p in paths if p.endswith((".jpg", ".jpeg", ".png", ".gif", ".bmp"))
              and not any(w in p.rsplit("/", 1)[-1] for w in icon_words)]
    modern = [p for p in paths if p.endswith((".webp", ".avif", ".svg"))]
    value = {"legacy": len(legacy), "modern": len(modern), "total": len(paths)}
    if not legacy:
        return result(PASS, "Content images use modern formats (logos/icons excluded).", value=value)
    share = len(legacy) / len(paths)
    status = FAIL if share >= 0.6 and len(legacy) >= 3 else WARN
    return result(status, f"{len(legacy)} of {len(paths)} images are JPG/PNG/GIF.",
                  "Convert to WebP/AVIF — typically 25-50% smaller with the same quality.", value)
