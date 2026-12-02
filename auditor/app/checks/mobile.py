"""
checks/mobile.py — does the site work on a phone? (~75%+ of Indian traffic is mobile.)
"""

from app.checks.base import PageContext, check, result
from app.models import Category, Status

PASS, WARN, FAIL, INFO = Status.PASS, Status.WARN, Status.FAIL, Status.INFO
MOBILE = Category.MOBILE


@check("mobile.viewport", MOBILE, "Mobile viewport tag", weight=3)
def viewport(ctx: PageContext):
    v = (ctx.meta("viewport") or "").replace(" ", "").lower()
    if not v:
        return result(FAIL, "No viewport meta tag — phones render the desktop site zoomed out.",
                      "Add <meta name='viewport' content='width=device-width, initial-scale=1'>.")
    if "width=device-width" not in v:
        return result(WARN, f"Viewport tag doesn't use width=device-width ('{v}').",
                      "Use content='width=device-width, initial-scale=1'.", v)
    if "user-scalable=no" in v or "maximum-scale=1" in v:
        return result(WARN, "Viewport blocks pinch-zoom — an accessibility problem.",
                      "Remove user-scalable=no / maximum-scale=1.", v)
    return result(PASS, "Proper responsive viewport tag.", value=v)


@check("mobile.horizontal_scroll", MOBILE, "Fits the phone screen", weight=2)
def horizontal_scroll(ctx: PageContext):
    h = ctx.snapshot.mobile_horizontal_scroll
    # GOTCHA (found by testing!): with NO viewport tag, mobile Chrome zooms the whole page
    # out to fit, so nothing scrolls sideways — the page is just tiny. That's the viewport
    # check's failure, so we don't double-count it here.
    if not ctx.meta("viewport"):
        return result(INFO, "Not measured: without a viewport tag the phone shrinks the whole page "
                            "(see 'Mobile viewport tag').")
    if h is None:
        return result(INFO, "Mobile render could not be measured.")
    if h:
        return result(FAIL, "Page is wider than a phone screen — visitors have to scroll sideways.",
                      "Find the element overflowing (often a wide image, table or fixed-width div) "
                      "and make it max-width: 100%.")
    return result(PASS, "Page fits a 390px phone screen with no sideways scrolling.")


@check("mobile.pagespeed_score", MOBILE, "Mobile speed score", weight=2)
def mobile_score(ctx: PageContext):
    ps = ctx.pagespeed.get("mobile")
    if not ps or ps.performance_score is None:
        return result(INFO, "Mobile PageSpeed data unavailable.")
    s = ps.performance_score
    if s >= 90:
        return result(PASS, f"Mobile performance score {s}/100.", value=s)
    if s >= 50:
        return result(WARN, f"Mobile performance score {s}/100 — needs improvement.",
                      "See the performance section for the biggest wins.", s)
    return result(FAIL, f"Mobile performance score {s}/100 — poor. Most visitors are on phones.",
                  "See the performance section for the biggest wins.", s)
