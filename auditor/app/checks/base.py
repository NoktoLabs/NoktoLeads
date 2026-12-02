"""
checks/base.py — the plug-in system every check uses.

LESSON: The Registry pattern.
Instead of one giant function with 30 if-statements, each check is a small
function decorated with @check(...). The decorator adds it to a global list.
run_all_checks() just loops over that list.

Why it matters:
  - Adding a check = writing ONE function. Nothing else changes.
  - Each check is testable on its own.
  - One check crashing (weird HTML) can't take down the audit — we catch per check.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from typing import Callable
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from app.models import Category, CheckResult, PageSnapshot, PageSpeedResult, Status


@dataclass
class PageContext:
    """Everything a check is allowed to look at. Parsed ONCE, shared by all checks."""

    snapshot: PageSnapshot
    pagespeed: dict[str, PageSpeedResult] = field(default_factory=dict)
    now: datetime = field(default_factory=datetime.now)

    @cached_property  # parse the HTML the first time a check asks, then reuse
    def soup(self) -> BeautifulSoup:
        return BeautifulSoup(self.snapshot.html, "lxml")

    @cached_property
    def text(self) -> str:
        """Visible-ish page text (scripts/styles removed), single-spaced."""
        soup = BeautifulSoup(self.snapshot.html, "lxml")  # fresh copy: decompose() mutates
        for tag in soup(["script", "style", "noscript", "template"]):
            tag.decompose()
        return " ".join(soup.get_text(" ").split())

    @cached_property
    def all_hrefs(self) -> list[str]:
        return [a.get("href", "").strip() for a in self.soup.find_all("a", href=True)]

    @cached_property
    def pages(self) -> list[tuple[str, str, list[str]]]:
        """(label, visible text, hrefs) for the homepage FIRST, then each inner page.
        Trust checks search all of them, so a contact page counts — but they can still
        tell whether something is on the homepage or buried one click away."""
        out = [("homepage", self.text, self.all_hrefs)]
        for extra in self.snapshot.extra_pages:
            soup = BeautifulSoup(extra.html, "lxml")
            hrefs = [a.get("href", "").strip() for a in soup.find_all("a", href=True)]
            for tag in soup(["script", "style", "noscript", "template"]):
                tag.decompose()
            label = urlsplit(extra.url).path or "/"
            out.append((label, " ".join(soup.get_text(" ").split()), hrefs))
        return out

    def find_in_pages(self, test: Callable[[str, list[str]], object]):
        """Run test(text, hrefs) on each page; return (page_label, match) for the first hit."""
        for label, text, hrefs in self.pages:
            hit = test(text, hrefs)
            if hit:
                return label, hit
        return None, None

    @property
    def pages_checked(self) -> str:
        n = len(self.pages)
        return "the homepage" if n == 1 else f"the homepage and {n - 1} inner page(s)"

    def meta(self, name: str) -> str | None:
        """<meta name=...> or <meta property=...> content, or None."""
        tag = self.soup.find("meta", attrs={"name": name}) or self.soup.find(
            "meta", attrs={"property": name}
        )
        content = tag.get("content") if tag else None
        return content.strip() if content else None


CheckFn = Callable[[PageContext], CheckResult]


@dataclass(frozen=True)
class CheckSpec:
    id: str
    category: Category
    title: str
    weight: int
    fn: CheckFn


REGISTRY: list[CheckSpec] = []


def check(id: str, category: Category, title: str, weight: int = 1):
    """Decorator. The decorated function returns (status, detail, fix, value)
    and we wrap it into a full CheckResult, so check bodies stay short."""

    def decorator(fn):
        def wrapped(ctx: PageContext) -> CheckResult:
            status, detail, fix, value = fn(ctx)
            return CheckResult(
                id=id, category=category, title=title, weight=weight,
                status=status, detail=detail, fix=fix, value=value,
            )

        REGISTRY.append(CheckSpec(id, category, title, weight, wrapped))
        return wrapped

    return decorator


def result(status: Status, detail: str, fix: str | None = None, value=None):
    """Tiny helper so check bodies read like English: return result(FAIL, '...', '...')."""
    return status, detail, fix, value


def run_all_checks(ctx: PageContext) -> list[CheckResult]:
    out: list[CheckResult] = []
    for spec in REGISTRY:
        try:
            out.append(spec.fn(ctx))
        except Exception as e:  # a buggy check must never kill the audit
            out.append(
                CheckResult(
                    id=spec.id, category=spec.category, title=spec.title, weight=spec.weight,
                    status=Status.INFO, detail=f"Check could not run: {type(e).__name__}: {e}",
                )
            )
    return out
