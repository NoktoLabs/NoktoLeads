"""
checks/seo.py — can Google find, understand, and nicely display this page?

Each check answers one yes/no-ish question a small-business owner would care about,
and its `fix` is written so it can go straight into the client report.
"""

import json
from urllib.parse import urljoin, urlsplit

from app.checks.base import PageContext, check, result
from app.models import Category, Status

PASS, WARN, FAIL, INFO = Status.PASS, Status.WARN, Status.FAIL, Status.INFO
SEO = Category.SEO


@check("seo.title", SEO, "Page title", weight=3)
def title(ctx: PageContext):
    t = ctx.soup.title.get_text(strip=True) if ctx.soup.title else ""
    if not t:
        return result(FAIL, "The page has no <title>. Google shows a random snippet instead.",
                      "Add a title like 'Brand — What you do in City' (30-60 characters).")
    n = len(t)
    # Google truncates around 600px ≈ 60 chars. Under ~15 chars wastes the space.
    if n < 15:
        return result(WARN, f"Title is very short ({n} chars): '{t}'.",
                      "Expand it to include what you do and where, e.g. 'Brand — Service in City'.", t)
    if n > 65:
        return result(WARN, f"Title is {n} chars; Google will cut it off at ~60.",
                      "Shorten it and put the most important words first.", t)
    return result(PASS, f"Good title ({n} chars): '{t}'.", value=t)


@check("seo.meta_description", SEO, "Meta description", weight=2)
def meta_description(ctx: PageContext):
    d = ctx.meta("description")
    if not d:
        return result(FAIL, "No meta description. Google will invent the snippet under your link.",
                      "Write a 120-160 character description with your offer and a reason to click.")
    n = len(d)
    if n < 50:
        return result(WARN, f"Meta description is short ({n} chars).",
                      "Aim for 120-160 characters that sell the click.", d)
    if n > 170:
        return result(WARN, f"Meta description is {n} chars and will be truncated.",
                      "Trim to ~155 characters.", d)
    return result(PASS, f"Meta description present ({n} chars).", value=d)


@check("seo.h1", SEO, "Main heading (H1)", weight=2)
def h1(ctx: PageContext):
    h1s = [h.get_text(" ", strip=True) for h in ctx.soup.find_all("h1")]
    h1s = [h for h in h1s if h]
    if not h1s:
        return result(FAIL, "No H1 heading. Search engines can't tell what the page is about.",
                      "Add one clear H1 that states what the business does.")
    if len(h1s) > 1:
        return result(WARN, f"{len(h1s)} H1 headings found; there should be one.",
                      "Keep one H1 for the main message; make the rest H2/H3.", h1s[:5])
    return result(PASS, f"One H1: '{h1s[0][:80]}'.", value=h1s[0])


@check("seo.img_alt", SEO, "Image alt text", weight=1)
def img_alt(ctx: PageContext):
    imgs = ctx.soup.find_all("img")
    if not imgs:
        return result(INFO, "No <img> tags on the page.")
    # alt="" is VALID for decorative images, so only a missing attribute counts.
    missing = [i for i in imgs if i.get("alt") is None]
    pct = round(100 * (len(imgs) - len(missing)) / len(imgs))
    value = {"images": len(imgs), "missing_alt": len(missing), "coverage_pct": pct}
    if pct >= 90:
        return result(PASS, f"{pct}% of {len(imgs)} images have alt text.", value=value)
    status = WARN if pct >= 50 else FAIL
    return result(status, f"{len(missing)} of {len(imgs)} images have no alt text.",
                  "Describe each image in its alt attribute — helps Google Images and screen readers.",
                  value)


@check("seo.canonical", SEO, "Canonical URL", weight=1)
def canonical(ctx: PageContext):
    link = ctx.soup.find("link", rel=lambda r: r and "canonical" in r)
    href = link.get("href") if link else None
    if not href:
        return result(WARN, "No canonical tag. Duplicate URLs (www / non-www, ?utm=) may split ranking.",
                      "Add <link rel='canonical' href='https://yourdomain/'>.")
    return result(PASS, f"Canonical set to {href}.", value=href)


@check("seo.open_graph", SEO, "Social share preview (Open Graph)", weight=1)
def open_graph(ctx: PageContext):
    # This is what shows when the link is shared on WhatsApp / LinkedIn / Facebook.
    found = {k: ctx.meta(k) for k in ("og:title", "og:description", "og:image")}
    missing = [k for k, v in found.items() if not v]
    if not missing:
        return result(PASS, "Open Graph title, description and image are set.", value=found)
    status = FAIL if "og:image" in missing else WARN
    return result(status, f"Missing {', '.join(missing)} — links shared on WhatsApp look bare.",
                  "Add og:title, og:description and a 1200x630 og:image.", found)


@check("seo.structured_data", SEO, "Structured data (schema.org)", weight=1)
def structured_data(ctx: PageContext):
    types: list[str] = []
    for s in ctx.soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and item.get("@type"):
                t = item["@type"]
                types.extend(t if isinstance(t, list) else [t])
    if not types:
        return result(WARN, "No schema.org structured data.",
                      "Add LocalBusiness JSON-LD (name, address, phone, hours) to unlock rich results on Google.")
    return result(PASS, f"Structured data found: {', '.join(sorted(set(types)))}.", value=types)


@check("seo.indexable", SEO, "Allowed in Google", weight=3)
def indexable(ctx: PageContext):
    robots_meta = (ctx.meta("robots") or "").lower()
    if "noindex" in robots_meta:
        return result(FAIL, "Page has <meta name='robots' content='noindex'> — Google is told to hide it.",
                      "Remove noindex (often left over from a staging site or a WordPress setting).",
                      robots_meta)
    body = (ctx.snapshot.robots_txt or "").lower()
    # Simplified: a bare 'Disallow: /' under 'User-agent: *' blocks everything.
    if "user-agent: *" in body and any(line.strip() == "disallow: /" for line in body.splitlines()):
        return result(FAIL, "robots.txt blocks all crawlers ('Disallow: /').",
                      "Change robots.txt so search engines may crawl the site.")
    return result(PASS, "Page is allowed to be indexed.")


@check("seo.robots_txt", SEO, "robots.txt", weight=1)
def robots_txt(ctx: PageContext):
    s = ctx.snapshot.robots_txt_status
    if s == 200:
        return result(PASS, "robots.txt exists.")
    return result(WARN, f"No robots.txt (status {s}).",
                  "Add a robots.txt that allows crawling and points to your sitemap.", s)


@check("seo.sitemap", SEO, "XML sitemap", weight=1)
def sitemap(ctx: PageContext):
    s = ctx.snapshot.sitemap_status
    if s == 200:
        return result(PASS, "XML sitemap found.")
    return result(WARN, f"No XML sitemap found (status {s}).",
                  "Generate sitemap.xml and submit it in Google Search Console.", s)


@check("seo.lang", SEO, "Language declared", weight=1)
def lang(ctx: PageContext):
    html = ctx.soup.find("html")
    value = html.get("lang") if html else None
    if value:
        return result(PASS, f"<html lang='{value}'>.", value=value)
    return result(WARN, "No lang attribute on <html>.",
                  "Add lang='en' (or 'te', 'hi') so Google and screen readers know the language.")


@check("seo.crawlable_links", SEO, "Links Google can follow", weight=2)
def crawlable_links(ctx: PageContext):
    # EVAL FIX (found on aquapzone.in): the "Enter Water World / Enter Solar World" buttons
    # navigate with JavaScript, not <a href>. Google discovers pages by following hrefs,
    # so from the homepage it can't reach either section.
    home = urlsplit(ctx.snapshot.final_url)
    bare = (home.hostname or "").removeprefix("www.")
    internal = {
        urljoin(ctx.snapshot.final_url, h).split("#")[0].rstrip("/")
        for h in ctx.all_hrefs
        if h and not h.startswith(("#", "mailto:", "tel:", "javascript:"))
        and (urlsplit(urljoin(ctx.snapshot.final_url, h)).hostname or "").removeprefix("www.") == bare
    } - {ctx.snapshot.final_url.rstrip("/")}
    if internal:
        return result(PASS, f"Homepage links to {len(internal)} internal page(s) with real links.",
                      value=len(internal))
    # set of ids: a <button onclick> matches both selectors and must count once
    buttons = len({id(el) for el in ctx.soup.select("button, [onclick], [role=button]")})
    detail = "Homepage has no normal links to other pages on the site"
    if buttons:
        detail += f" — its {buttons} button(s) navigate with JavaScript, which Google doesn't follow"
    return result(FAIL, detail + ".",
                  "Use real <a href='/water'> links for navigation (style them as buttons if needed).",
                  {"internal_links": 0, "buttons": buttons})
