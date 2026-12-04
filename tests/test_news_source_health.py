"""Regression tests for the news feed 401/403/404 fixes.

No real network or database writes are involved: ``aiohttp.ClientSession`` and
``_store`` are replaced with local fakes so the test only asserts how sources
are selected and which URLs are fetched.
"""

from __future__ import annotations

import asyncio

import aiohttp

from app.services.brain.news_service import NEWS_SOURCES, NewsIntelligence

_RSS = (
    "<?xml version='1.0' encoding='UTF-8'?><rss version='2.0'><channel>"
    "<item><title>Fixture headline</title>"
    "<link>https://example.invalid/article</link></item>"
    "</channel></rss>"
)


def _source(name: str) -> dict:
    return next(s for s in NEWS_SOURCES if s["name"] == name)


class _Response:
    status = 200

    async def text(self, errors: str = "ignore") -> str:
        return _RSS


class _Request:
    async def __aenter__(self) -> _Response:
        return _Response()

    async def __aexit__(self, *exc) -> bool:
        return False


class _Session:
    instances: list["_Session"] = []

    def __init__(self, *args, **kwargs):
        self.calls: list[tuple[str, dict | None]] = []
        self.__class__.instances.append(self)

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    def get(self, url: str, headers: dict | None = None) -> _Request:
        self.calls.append((url, headers))
        return _Request()


def test_failed_sources_are_disabled_with_a_documented_reason():
    """Reuters (401) and SEBI (404) must stay out of the fetch rotation."""
    for name, status_code in (("Reuters Markets", "401"), ("SEBI", "404")):
        source = _source(name)
        assert source.get("enabled") is False
        assert status_code in source["disabled_reason"]
        assert source["disabled_reason"].strip()


def test_business_standard_is_replaced_by_moneycontrol_latest_news():
    """No source carries a fragile header override; the 403 feed is gone."""
    names = [s["name"] for s in NEWS_SOURCES]
    assert "Business Standard" not in names
    source = _source("Moneycontrol Latest News")
    assert source["url"] == "https://www.moneycontrol.com/rss/latestnews.xml"
    assert source.get("enabled", True) is True
    assert all("headers" not in s for s in NEWS_SOURCES)


def test_ingest_skips_dead_feeds_and_fetches_moneycontrol_latest_news(monkeypatch):
    """Only reachable feeds are fetched, with plain shared session headers."""
    _Session.instances.clear()
    monkeypatch.setattr(aiohttp, "ClientSession", _Session)
    service = NewsIntelligence()
    monkeypatch.setattr(service, "_store", lambda items, user_id: (0, 0, 0))

    report = asyncio.run(
        service.ingest(regions=["india", "global"], per_source=5)
    )

    session = _Session.instances[0]
    urls = [url for url, _ in session.calls]
    assert "https://www.moneycontrol.com/rss/latestnews.xml" in urls
    assert not any("business-standard.com" in url for url in urls)
    assert not any("sebi.gov.in" in url for url in urls)
    assert not any("reuters.com" in url for url in urls)
    assert all(headers is None for _, headers in session.calls)

    assert "Moneycontrol Latest News" in report["sources_ok"]
    assert all(
        error["source"] not in {"Reuters Markets", "SEBI", "Business Standard"}
        for error in report["errors"]
    )
