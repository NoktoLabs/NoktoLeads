"""
scoring.py — turn ~35 check results into the numbers a business owner sees.

LESSON 1: Scoring is a product decision written as arithmetic.
  pass = 1 point, warn = half, fail = 0, each multiplied by the check's weight (1-3).
  info = "not measured / just a fact" and counts for nothing either way.
  Category score = points earned / points possible x 100.
  Overall = weighted average of the categories (trust and SEO matter more to a
  local business than tech hygiene). Every weight is a constant below, so the
  "why is my score 71?" conversation has an exact answer.

LESSON 2: Don't fake precision.
  If PageSpeed timed out, performance has 1 of 5 checks measured. Scoring it on that
  one check would be a lie, so a category needs at least half its weight measured,
  otherwise it's "no data" and the overall score is flagged partial.

LESSON 3: Pure functions.
  No I/O here at all. Feed it CheckResults, get an AuditScore. Tested in milliseconds.
"""

from __future__ import annotations

from app.models import AuditScore, Category, CategoryScore, CheckResult, Status

POINTS = {Status.PASS: 1.0, Status.WARN: 0.5, Status.FAIL: 0.0}

# How much each category counts towards the overall score (re-normalised over the
# categories we could actually score).
CATEGORY_WEIGHTS = {
    Category.TRUST: 25,
    Category.SEO: 20,
    Category.MOBILE: 20,
    Category.PERFORMANCE: 15,
    Category.DESIGN: 15,
    Category.TECH: 5,
}

# Display order on the results page.
DISPLAY_ORDER = [Category.TRUST, Category.SEO, Category.MOBILE, Category.DESIGN,
                 Category.TECH, Category.PERFORMANCE]

# Tie-breaker for "top 3 fixes": what costs a local business the most customers.
FIX_PRIORITY = [Category.TRUST, Category.DESIGN, Category.SEO, Category.MOBILE,
                Category.PERFORMANCE, Category.TECH]

MIN_COVERAGE = 0.5  # share of a category's weight that must be measured to score it

# Used in the headline: "Solid on <strong>. Weak on <weak>."
ON_LABEL = {Category.TRUST: "trust", Category.SEO: "Google", Category.MOBILE: "phones",
            Category.DESIGN: "design", Category.TECH: "the basics", Category.PERFORMANCE: "speed"}
NOUN_LABEL = {Category.TRUST: "Trust", Category.SEO: "Google visibility", Category.MOBILE: "Mobile",
              Category.DESIGN: "Design", Category.TECH: "The basics", Category.PERFORMANCE: "Speed"}


def grade(score: int | None) -> str | None:
    if score is None:
        return None
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    if score >= 50:
        return "Needs work"
    return "Poor"


def score_category(category: Category, checks: list[CheckResult]) -> CategoryScore:
    mine = [c for c in checks if c.category == category]
    scored = [c for c in mine if c.weight > 0 and c.status in POINTS]
    possible_weight = sum(c.weight for c in mine if c.weight > 0)
    measured_weight = sum(c.weight for c in scored)

    score = None
    if measured_weight and measured_weight >= MIN_COVERAGE * possible_weight:
        earned = sum(POINTS[c.status] * c.weight for c in scored)
        score = round(100 * earned / measured_weight)

    return CategoryScore(
        category=category,
        score=score,
        grade=grade(score),
        passed=sum(c.status == Status.PASS for c in mine),
        warned=sum(c.status == Status.WARN for c in mine),
        failed=sum(c.status == Status.FAIL for c in mine),
        total=len(mine),
    )


def top_fixes(checks: list[CheckResult], n: int = 3) -> list[str]:
    """Fails before warnings, heavy checks first, and at most one per category
    on the first pass so the top 3 aren't all 'SEO'."""
    candidates = [c for c in checks if c.weight > 0 and c.status in (Status.FAIL, Status.WARN) and c.fix]
    candidates.sort(key=lambda c: (c.status != Status.FAIL, -c.weight, FIX_PRIORITY.index(c.category)))

    picked: list[CheckResult] = []
    seen: set[Category] = set()
    for c in candidates:                      # pass 1: one per category
        if c.category not in seen:
            picked.append(c)
            seen.add(c.category)
        if len(picked) == n:
            break
    for c in candidates:                      # pass 2: fill up if needed
        if len(picked) == n:
            break
        if c not in picked:
            picked.append(c)

    picked.sort(key=lambda c: candidates.index(c))  # keep importance order
    return [c.id for c in picked[:n]]


def headline(categories: list[CategoryScore]) -> str:
    scored = [c for c in categories if c.score is not None]
    if not scored:
        return "Here's what we found."
    best = max(scored, key=lambda c: c.score)   # max/min keep the first on ties,
    worst = min(scored, key=lambda c: c.score)  # i.e. DISPLAY_ORDER decides
    if worst.score >= 90:
        return "Your website is in great shape."
    if best.score < 50:
        return "Your website is losing you customers."
    if worst.score >= 75:
        return "Good site. A few quick wins left."
    if best.score >= 75:
        return f"Solid on {ON_LABEL[best.category]}. Weak on {ON_LABEL[worst.category]}."
    return f"Decent start. {NOUN_LABEL[worst.category]} needs work."


def score_audit(checks: list[CheckResult]) -> AuditScore:
    categories = [score_category(cat, checks) for cat in DISPLAY_ORDER]
    scored = [c for c in categories if c.score is not None]
    missing = [c.category for c in categories if c.score is None and c.total > 0]

    overall = None
    if scored:
        total_weight = sum(CATEGORY_WEIGHTS[c.category] for c in scored)
        overall = round(sum(c.score * CATEGORY_WEIGHTS[c.category] for c in scored) / total_weight)

    return AuditScore(
        overall=overall,
        grade=grade(overall),
        partial=bool(missing),
        missing=missing,
        categories=categories,
        top_fixes=top_fixes(checks),
        headline=headline(categories),
    )
