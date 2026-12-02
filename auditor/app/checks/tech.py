"""
checks/tech.py — what is the site built with, and is anything broken?

CMS detection is a SALES signal, not a score: a Wix/old-WordPress site is a
rebuild opportunity; a Shopify store is an upsell for theme/speed work.
"""

from app.checks.base import PageContext, check, result
from app.models import Category, Status

PASS, WARN, FAIL, INFO = Status.PASS, Status.WARN, Status.FAIL, Status.INFO
TECH = Category.TECH

# Fingerprints = strings that only appear in pages built by that platform.
FINGERPRINTS = {
    "WordPress": ["wp-content/", "wp-includes/"],
    "Wix": ["static.wixstatic.com", "wix.com", "_wixCssImports"],
    "Shopify": ["cdn.shopify.com", "Shopify.theme"],
    "Squarespace": ["squarespace.com", "static1.squarespace"],
    "Webflow": ["webflow.com", "data-wf-page"],
    "Framer": ["framerusercontent.com", "framer.com"],
    "Next.js": ["__NEXT_DATA__", "/_next/static/"],
    "GoDaddy Builder": ["img1.wsimg.com"],
    "Blogger": ["blogger.com", "blogspot.com"],
}


@check("tech.platform", TECH, "Website platform", weight=0)
def platform(ctx: PageContext):
    html = ctx.snapshot.html
    found = [name for name, sigs in FINGERPRINTS.items() if any(s in html for s in sigs)]
    gen = ctx.meta("generator")
    if gen and not found:
        found = [gen]
    if not found:
        return result(INFO, "Platform not identified (likely custom-built).", value=None)
    return result(INFO, f"Built with {', '.join(found)}.", value=found)


@check("tech.http_status", TECH, "Homepage responds OK", weight=3)
def http_status(ctx: PageContext):
    s = ctx.snapshot.status_code
    if s and 200 <= s < 300:
        return result(PASS, f"Homepage returned HTTP {s}.", value=s)
    return result(FAIL, f"Homepage returned HTTP {s}.",
                  "The server is returning an error for the homepage — fix this first.", s)


@check("tech.broken_links", TECH, "Broken internal links", weight=2)
def broken_links(ctx: PageContext):
    links = ctx.snapshot.checked_links
    if not links:
        return result(INFO, "No internal links to check.")
    broken = [link.url for link in links if link.status_code is None or link.status_code >= 400]
    if not broken:
        return result(PASS, f"All {len(links)} sampled internal links work.", value={"checked": len(links)})
    status = WARN if len(broken) <= 2 else FAIL
    return result(status, f"{len(broken)} of {len(links)} internal links are broken.",
                  "Fix or remove these links — they lose visitors and hurt SEO.",
                  {"checked": len(links), "broken": broken[:10]})


@check("tech.broken_resources", TECH, "Broken images & files", weight=2)
def broken_resources(ctx: PageContext):
    bad = ctx.snapshot.broken_resources
    if not bad:
        return result(PASS, "All images, scripts and styles loaded.")
    images = [b for b in bad if b.lower().split("?")[0].endswith(
        (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg", ".avif"))]
    what = f"{len(images)} broken image(s)" if images else f"{len(bad)} file(s) failed to load"
    return result(FAIL if images else WARN, f"{what} on the homepage — visitors see empty boxes.",
                  "Re-upload or remove the missing files.", bad[:10])


@check("tech.console_errors", TECH, "JavaScript errors", weight=1)
def console_errors(ctx: PageContext):
    errs = ctx.snapshot.console_errors
    if not errs:
        return result(PASS, "No JavaScript errors in the browser console.")
    return result(WARN, f"{len(errs)} JavaScript error(s) in the console.",
                  "Errors can break forms, sliders or tracking — have a developer check them.",
                  errs[:5])
