"""Regression from the 2 Dec eval: a PageSpeed failure showed as 'PageSpeed mobile failed: '
with an empty reason. Every failure must say what went wrong."""

import asyncio
import dataclasses

import httpx
import pytest

from app import pagespeed
from app.pagespeed import PageSpeedError, fetch_pagespeed


class BrokenClient:
    def __init__(self, exc):
        self.exc = exc

    async def get(self, *a, **k):
        raise self.exc


class Status429:
    status_code = 429
    text = ""

    def json(self):
        return {}


class RateLimitedClient:
    async def get(self, *a, **k):
        return Status429()


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def instant(_):
        return None
    monkeypatch.setattr(pagespeed.asyncio, "sleep", instant)


def test_network_error_with_empty_message_is_named():
    with pytest.raises(PageSpeedError) as e:
        asyncio.run(fetch_pagespeed("https://example.com", "mobile", BrokenClient(httpx.HTTPError(""))))
    assert "network error" in str(e.value) and "HTTPError" in str(e.value)


def test_rate_limit_without_key_says_how_to_fix(monkeypatch):
    # settings is a frozen dataclass: swap in a copy without a key
    monkeypatch.setattr(pagespeed, "settings", dataclasses.replace(pagespeed.settings, psi_api_key=None))
    with pytest.raises(PageSpeedError) as e:
        asyncio.run(fetch_pagespeed("https://example.com", "desktop", RateLimitedClient()))
    assert "429" in str(e.value) and "PSI_API_KEY" in str(e.value)
