"""
checks/trust.py — trust & conversion: can a visitor CONTACT and BELIEVE this business?

This category is Nokto's secret weapon. Generic SEO tools don't check it,
but for a Guntur boutique or a Hyderabad builder, "no WhatsApp button" loses more
money than a slow LCP. These findings make the best sales hooks in the report.
"""

import re

from app.checks.base import PageContext, check, result
from app.models import Category, Status

PASS, WARN, FAIL, INFO = Status.PASS, Status.WARN, Status.FAIL, Status.INFO
TRUST = Category.TRUST

# Indian mobiles (+91 optional, starts 6-9, 10 digits, allows spaces/dashes)
# plus landlines like 040-2345 6789. Deliberately loose: false negatives are worse here.
PHONE_RE = re.compile(r"(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}\b|\b0\d{2,4}[\s-]\d{6,8}\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]{2,}")
SOCIAL_DOMAINS = ("instagram.com", "facebook.com", "linkedin.com", "youtube.com",
                  "x.com", "twitter.com")
COPYRIGHT_RE = re.compile(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(\d{4})", re.I)


@check("trust.https", TRUST, "Secure connection (HTTPS)", weight=3)
def https(ctx: PageContext):
    if ctx.snapshot.final_url.startswith("https://"):
        return result(PASS, "Site loads over HTTPS.")
    return result(FAIL, "Site is not on HTTPS — Chrome shows 'Not secure' next to the address.",
                  "Install a free SSL certificate (Let's Encrypt / Cloudflare) and redirect http to https.")


# EVAL FIX (found on aquapzone.in): checks used to read ONLY the homepage. A gateway
# homepage ("Enter Water World / Enter Solar World") then "had no phone" even though the
# inner pages do. We now search the homepage + rendered inner pages (ctx.pages), and keep
# the nuance: for phone/WhatsApp, being one click away is still worse than being on the
# homepage, because that's where people decide to call.

def _where(label: str) -> str:
    return "" if label == "homepage" else f" (on {label})"


@check("trust.phone", TRUST, "Phone number visible", weight=2)
def phone(ctx: PageContext):
    label, tel = ctx.find_in_pages(lambda t, hrefs: next((h for h in hrefs if h.lower().startswith("tel:")), None))
    if label == "homepage":
        return result(PASS, "Click-to-call phone link on the homepage.", value=tel)
    text_label, m = ctx.find_in_pages(lambda t, hrefs: PHONE_RE.search(t))
    if text_label == "homepage":
        return result(WARN, f"Phone number shown ({m.group(0)}) but not clickable.",
                      "Wrap it in a tel: link so mobile visitors can call in one tap.", m.group(0))
    if label or text_label:
        found = tel or m.group(0)
        return result(WARN, f"Phone number only on an inner page{_where(label or text_label)}, not the homepage.",
                      "Put a tap-to-call number in the header or footer of every page.", found)
    return result(FAIL, f"No phone number found on {ctx.pages_checked}.",
                  "Show a phone number in the header and footer, as a tap-to-call link.")


@check("trust.whatsapp", TRUST, "WhatsApp contact", weight=2)
def whatsapp(ctx: PageContext):
    label, wa = ctx.find_in_pages(lambda t, hrefs: next((h for h in hrefs if "wa.me" in h or "whatsapp.com" in h), None))
    if label == "homepage":
        return result(PASS, "WhatsApp chat link on the homepage.", value=wa)
    if label:
        return result(WARN, f"WhatsApp link only on an inner page{_where(label)}.",
                      "Add a floating WhatsApp button on every page, including the homepage.", wa)
    return result(FAIL, f"No WhatsApp link on {ctx.pages_checked}. In India, most customers prefer WhatsApp over forms.",
                  "Add a floating WhatsApp button (https://wa.me/91XXXXXXXXXX) with a pre-filled message.")


def _email_hit(text: str, hrefs: list[str]):
    mailto = next((h for h in hrefs if h.lower().startswith("mailto:")), None)
    if mailto:
        return mailto
    m = EMAIL_RE.search(text)
    if m and not m.group(0).lower().endswith((".png", ".jpg", ".webp")):
        return m.group(0)
    return None


@check("trust.email", TRUST, "Email visible", weight=1)
def email(ctx: PageContext):
    label, hit = ctx.find_in_pages(_email_hit)
    if hit:
        return result(PASS, f"Email found{_where(label)}: {hit.removeprefix('mailto:')}.", value=hit)
    return result(WARN, f"No email address on {ctx.pages_checked}.", "Add a business email (ideally @yourdomain).")


MAPS_HINTS = ("maps.app.goo.gl", "google.com/maps", "goo.gl/maps", "maps.google")
ADDRESS_WORDS = re.compile(r"\b(road|street|nagar|colony|hyderabad|guntur|vijayawada|plot|floor|"
                           r"andhra pradesh|telangana)\b", re.I)


@check("trust.location", TRUST, "Address / map", weight=1)
def location(ctx: PageContext):
    htmls = [ctx.snapshot.html] + [p.html for p in ctx.snapshot.extra_pages]
    has_embed = any("<iframe" in h and any(m in h for m in MAPS_HINTS) for h in htmls)
    label, link = ctx.find_in_pages(lambda t, hrefs: next((h for h in hrefs if any(m in h for m in MAPS_HINTS)), None))
    if has_embed or link:
        return result(PASS, f"Google Maps location linked or embedded{_where(label) if link else ''}.")
    label, _ = ctx.find_in_pages(lambda t, hrefs: re.search(r"\b\d{6}\b", t) and ADDRESS_WORDS.search(t))
    if label:
        return result(WARN, f"Address text found{_where(label)} but no map.",
                      "Embed Google Maps or link to your Google Business Profile.")
    return result(FAIL, f"No address or map on {ctx.pages_checked}.",
                  "Show your address with a Google Maps link — it builds trust and helps local SEO.")


@check("trust.social", TRUST, "Social media links", weight=1)
def social(ctx: PageContext):
    found = sorted({d.split(".")[0] for _, _, hrefs in ctx.pages for h in hrefs for d in SOCIAL_DOMAINS if d in h})
    if found:
        return result(PASS, f"Links to {', '.join(found)}.", value=found)
    return result(WARN, f"No social media links on {ctx.pages_checked}.",
                  "Link your Instagram / Facebook — visitors check them to see you're active.")


_OUT_OF_5 = re.compile(r"\b[3-5](\.\d)?\s*(/\s*5|out of 5)\b", re.I)
_RATING_WORDS = re.compile(r"\b(rated|ratings?|reviews?|stars?|google)\b|★", re.I)


def _rating(text: str):
    """'4.8/5' counts on its own. '4 / 5' or '4 out of 5' only counts with a rating word
    within 40 characters, so '3 / 5 tasks done' or 'Step 3 / 5' is not social proof."""
    for m in _OUT_OF_5.finditer(text):
        if m.group(1):  # a decimal score like 4.8/5 is a rating
            return m
        around = text[max(0, m.start() - 40): m.end() + 40]
        if _RATING_WORDS.search(around):
            return m
    return None


@check("trust.testimonials", TRUST, "Reviews / testimonials", weight=2)
def testimonials(ctx: PageContext):
    # EVAL FIX (found on nokto.in): the old pattern matched the bare word "review", so
    # "We review your current site" counted as social proof. A bare verb/noun is not
    # evidence. We now need a strong signal: an explicit section phrase, a star/score
    # rating, or Review/AggregateRating structured data.
    # EVAL FIX (found on noktoprep.nokto.in): "3 / 5" was a progress counter, not a
    # rating. A bare "N / 5" now only counts with a decimal ("4.8/5") or a rating word
    # (rated, rating, review, stars, Google) next to it. See _rating().
    label, strong = ctx.find_in_pages(lambda t, h: re.search(
        r"\btestimonials?\b|what (our )?(clients|customers|people) (say|said)|"
        r"(customer|client|google) reviews\b|client stories|kind words|"
        r"★{3,}|\b[3-5](\.\d)?\s*stars?\b|\brated [3-5](\.\d)?\b",
        t, re.I,
    ) or _rating(t))
    if strong:
        return result(PASS, f"Social proof detected{_where(label)} ('{strong.group(0)}').", value=strong.group(0))
    if '"aggregaterating"' in ctx.snapshot.html.lower() or '"@type":"review"' in ctx.snapshot.html.lower().replace(" ", ""):
        return result(PASS, "Review / rating structured data found.")
    if re.search(r"\bcase stud(y|ies)\b", ctx.text, re.I):
        return result(WARN, "Case studies shown, but no client quotes or ratings.",
                      "Add 2-3 short quotes with the client's name and business under each case study.")
    return result(WARN, "No reviews or testimonials found.",
                  "Add 3-5 real customer reviews (or embed your Google reviews) near the top.")


@check("trust.copyright_year", TRUST, "Site looks maintained", weight=1)
def copyright_year(ctx: PageContext):
    years = [int(y) for _, text, _ in ctx.pages for y in COPYRIGHT_RE.findall(text)]
    if not years:
        return result(INFO, "No copyright year found.")
    year, current = max(years), ctx.now.year
    if year >= current - 1:
        return result(PASS, f"Copyright year {year} — looks maintained.", value=year)
    return result(WARN, f"Footer says © {year}. Visitors read that as 'this business may be closed'.",
                  "Update the footer year (or make it automatic).", year)
