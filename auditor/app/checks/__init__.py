"""
Importing the check modules is what registers them (the @check decorator runs on import).
Order here = order checks appear in results.
"""

from app.checks import performance, seo, mobile, trust, tech  # noqa: F401  (imported for side effects)
from app.checks.base import REGISTRY, PageContext, run_all_checks

__all__ = ["REGISTRY", "PageContext", "run_all_checks"]
