"""
LESSON: Test the JUDGING without the NETWORK.
Because checks only read a PageSnapshot, we can build one by hand from a fixture
HTML file and assert on every verdict. These run in under a second, offline.
This is also the seed of your eval set (Day 6): fixture in -> expected verdicts out.

Run: pytest -q
"""

import json
from datetime import datetime
from pathlib import Path

import pytest

from app.checks import PageContext, run_all_checks
from app.models import ExtraPage, LinkCheck, PageSnapshot, Status
from app.pagespeed import parse_psi

FIX = Path(__file__).parent / "fixtures"


def snapshot(html_file: str, **overrides) -> PageSnapshot:
    base = dict(
        requested_url="https://example.in/",
        final_url="https://example.in/",
        status_code=200,
        html=(FIX / html_file).read_text(),
        load_ms=1200,
        mobile_horizontal_scroll=False,
        robots_txt_status=200,
        robots_txt="User-agent: *\nAllow: /\nSitemap: https://example.in/sitemap.xml",
        sitemap_status=200,
        checked_links=[LinkCheck(url="https://example.in/about", status_code=200)],
    )
    base.update(overrides)
    return PageSnapshot(**base)


def verdicts(snap: PageSnapshot, pagespeed=None) -> dict[str, Status]:
    ctx = PageContext(snapshot=snap, pagespeed=pagespeed or {}, now=datetime(2026, 10, 26))
    return {c.id: c.status for c in run_all_checks(ctx)}


@pytest.fixture
def psi_mobile():
    return parse_psi(json.loads((FIX / "psi_mobile_sample.json").read_text()), "mobile")


def test_good_site_passes_core_checks():
    v = verdicts(snapshot("good_site.html"))
    for check_id in [
        "seo.title", "seo.meta_description", "seo.h1", "seo.img_alt", "seo.canonical",
        "seo.open_graph", "seo.structured_data", "seo.indexable", "seo.lang",
        "trust.https", "trust.phone", "trust.whatsapp", "trust.email", "trust.location",
        "trust.social", "trust.testimonials", "trust.copyright_year",
        "mobile.viewport", "mobile.horizontal_scroll", "perf.image_formats",
        "tech.broken_links", "tech.http_status",
    ]:
        assert v[check_id] == Status.PASS, f"{check_id} should pass, got {v[check_id]}"


def test_bad_site_flags_real_problems():
    snap = snapshot(
        "bad_site.html",
        final_url="http://example.in/",
        mobile_horizontal_scroll=True,
        sitemap_status=404,
        checked_links=[
            LinkCheck(url="http://example.in/about", status_code=200),
            LinkCheck(url="http://example.in/missing-page", status_code=404),
        ],
        console_errors=["ReferenceError: undefinedFunctionCall is not defined"],
        broken_resources=["404 http://example.in/images/banner.jpg"],
    )
    v = verdicts(snap)
    expected = {
        "seo.title": Status.WARN,             # "Home" is too short
        "seo.meta_description": Status.FAIL,
        "seo.h1": Status.WARN,                # two H1s
        "seo.img_alt": Status.FAIL,           # 2 of 3 missing
        "seo.indexable": Status.FAIL,         # noindex!
        "seo.sitemap": Status.WARN,
        "seo.lang": Status.WARN,
        "trust.https": Status.FAIL,
        "trust.phone": Status.WARN,           # number in text but not tel: link
        "trust.whatsapp": Status.FAIL,
        "trust.copyright_year": Status.WARN,  # © 2019
        "mobile.viewport": Status.FAIL,
        "mobile.horizontal_scroll": Status.INFO,  # not measurable without a viewport tag
        "tech.broken_resources": Status.FAIL,
        "perf.image_formats": Status.WARN,    # 2 content jpg/png (logo.png ignored)
        "tech.broken_links": Status.WARN,
        "tech.console_errors": Status.WARN,
    }
    for check_id, status in expected.items():
        assert v[check_id] == status, f"{check_id}: expected {status}, got {v[check_id]}"


def test_overflow_detected_when_viewport_present():
    html = (FIX / "bad_site.html").read_text().replace(
        "<head>", '<head><meta name="viewport" content="width=device-width, initial-scale=1">')
    v = verdicts(snapshot("good_site.html", html=html, mobile_horizontal_scroll=True))
    assert v["mobile.horizontal_scroll"] == Status.FAIL


@pytest.mark.parametrize("text, expected", [
    # Regression from the nokto.in eval: a verb is not social proof.
    ("We review your current site and tools.", Status.WARN),
    ("Our case studies show the outcome.", Status.WARN),
    ("What our clients say: great work!", Status.PASS),
    ("Rated 4.9 out of 5 by 120 customers", Status.PASS),
    ("★★★★★ Fast delivery", Status.PASS),
    # Regression from the noktoprep.nokto.in eval: a progress counter is not a rating.
    ("Today's tasks 3 / 5 done. Keep your streak!", Status.WARN),
    ("Step 4 out of 5: connect GitHub", Status.WARN),
    ("4.8/5 from our customers", Status.PASS),
    ("Google rating 4 / 5", Status.PASS),
])
def test_testimonials_needs_strong_signal(text, expected):
    html = f"<html><body><p>{text}</p></body></html>"
    v = verdicts(snapshot("good_site.html", html=html))
    assert v["trust.testimonials"] == expected


GATEWAY_HOME = """<html lang="en"><head><meta name="viewport" content="width=device-width">
<title>AquaPzone Enterprises | Water & Solar</title></head><body>
<h1>Pure Water, Engineered.</h1><button onclick="go('/water')">Enter Water World</button>
<h1>Sunlight, Unleashed.</h1><button onclick="go('/solar')">Enter Solar World</button>
<img src="/logo.png" alt="logo"><a href="https://nokto.in">Made by Nokto</a></body></html>"""

CONTACT_PAGE = """<html><body><h1>Contact</h1><a href="tel:+919000000000">Call</a>
<a href="https://wa.me/919000000000">WhatsApp</a><a href="mailto:info@aquapzone.in">Email</a>
<a href="https://maps.app.goo.gl/xyz">Map</a><a href="https://instagram.com/aquapzone">IG</a>
<p>&copy; 2026 AquaPzone</p></body></html>"""


def test_gateway_homepage_uses_inner_pages():
    """Regression from the aquapzone.in eval: contact info lives one click away."""
    snap = snapshot("good_site.html", html=GATEWAY_HOME, checked_links=[],
                    extra_pages=[ExtraPage(url="https://example.in/contact", status_code=200, html=CONTACT_PAGE)])
    v = verdicts(snap)
    assert v["trust.phone"] == Status.WARN        # exists, but not on the homepage
    assert v["trust.whatsapp"] == Status.WARN
    assert v["trust.email"] == Status.PASS
    assert v["trust.location"] == Status.PASS
    assert v["trust.social"] == Status.PASS
    assert v["trust.copyright_year"] == Status.PASS
    assert v["seo.crawlable_links"] == Status.FAIL  # JS buttons, no hrefs
    assert v["perf.image_formats"] == Status.PASS   # only a logo.png


def test_no_contact_anywhere_still_fails():
    snap = snapshot("good_site.html", html=GATEWAY_HOME, extra_pages=[
        ExtraPage(url="https://example.in/water", status_code=200, html="<html><body>Water</body></html>")])
    v = verdicts(snap)
    assert v["trust.phone"] == Status.FAIL
    assert v["trust.whatsapp"] == Status.FAIL


def test_pagespeed_parsing(psi_mobile):
    assert psi_mobile.performance_score == 42
    assert psi_mobile.lcp_ms == pytest.approx(5320.4)
    assert psi_mobile.total_bytes == 6_400_000
    # sorted by savings, and the passing opportunity (score 1) is excluded
    assert [o.id for o in psi_mobile.opportunities] == ["uses-webp-images", "render-blocking-resources"]


def test_performance_checks_use_pagespeed(psi_mobile):
    v = verdicts(snapshot("good_site.html"), {"mobile": psi_mobile})
    assert v["perf.lcp"] == Status.FAIL        # 5.3s > 4s
    assert v["perf.cls"] == Status.WARN        # 0.18 between 0.1 and 0.25
    assert v["perf.tbt"] == Status.FAIL        # 740ms > 600
    assert v["perf.page_weight"] == Status.FAIL
    assert v["mobile.pagespeed_score"] == Status.FAIL


def test_missing_pagespeed_degrades_to_info():
    v = verdicts(snapshot("good_site.html"))
    assert v["perf.lcp"] == Status.INFO
    assert v["mobile.pagespeed_score"] == Status.INFO


def test_every_check_has_unique_id():
    from app.checks import REGISTRY
    ids = [spec.id for spec in REGISTRY]
    assert len(ids) == len(set(ids))
