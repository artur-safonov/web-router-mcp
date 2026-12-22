from __future__ import annotations

import time
from pathlib import Path

import pytest

from web_router import providers as pv
from web_router.config import Settings
from web_router.router import Router
from web_router.store import Store

GOOD_RESULTS = [
    {"title": "Crawl4AI docker guide", "url": "https://a.dev/1", "snippet": "crawl4ai docker"},
    {"title": "Crawl4AI self hosting", "url": "https://a.dev/2", "snippet": "docker compose"},
    {"title": "Crawl4AI API", "url": "https://a.dev/3", "snippet": "crawl4ai"},
]
GOOD_PAGE = {"url": "https://a.dev/1", "status": 200, "title": "Guide", "content": "Real documentation text. " * 40, "links": []}


def make_settings(tmp_path: Path, keys: dict[str, str] | None = None) -> Settings:
    return Settings(
        root=tmp_path,
        data_dir=tmp_path,
        compose_file=tmp_path / "docker-compose.yml",
        env_file=tmp_path / ".env",
        searxng_url="http://127.0.0.1:1",
        crawl4ai_url="http://127.0.0.1:2",
        crawl4ai_token="t",
        paid_enabled=True,
        paid_search_order=("parallel", "exa", "tavily", "firecrawl"),
        paid_fetch_order=("firecrawl", "parallel", "exa", "tavily"),
        keys=keys if keys is not None else {"parallel": "k", "exa": "k", "tavily": "k", "firecrawl": "k"},
    )


@pytest.fixture
def calls():
    return []


def recorder(calls, name, result=None, exc=None):
    async def fn(*args, **kwargs):
        calls.append(name)
        if exc:
            raise exc
        return result

    return fn


@pytest.fixture
def router(tmp_path):
    return Router(make_settings(tmp_path), Store(tmp_path))


async def test_search_served_by_searxng_without_paid_calls(router, calls, monkeypatch):
    monkeypatch.setattr(pv, "searxng_search", recorder(calls, "searxng", GOOD_RESULTS))
    monkeypatch.setattr(pv, "ddgs_search", recorder(calls, "ddgs", GOOD_RESULTS))
    for name in pv.PAID_SEARCH:
        monkeypatch.setitem(pv.PAID_SEARCH, name, recorder(calls, name, GOOD_RESULTS))
    out = await router.search("crawl4ai docker", 3)
    assert out["provider"] == "searxng"
    assert calls == ["searxng"]


async def test_search_falls_back_to_ddgs_then_paid(router, calls, monkeypatch):
    monkeypatch.setattr(pv, "searxng_search", recorder(calls, "searxng", []))
    monkeypatch.setattr(pv, "ddgs_search", recorder(calls, "ddgs", []))
    monkeypatch.setitem(pv.PAID_SEARCH, "parallel", recorder(calls, "parallel", GOOD_RESULTS))
    out = await router.search("crawl4ai docker", 3)
    assert out["provider"] == "parallel" and out["paid"] is True
    assert calls == ["searxng", "ddgs", "parallel"]


async def test_search_result_is_cached(router, calls, monkeypatch):
    monkeypatch.setattr(pv, "searxng_search", recorder(calls, "searxng", GOOD_RESULTS))
    await router.search("crawl4ai docker", 3)
    out = await router.search("crawl4ai docker", 3)
    assert out.get("cached") is True
    assert calls == ["searxng"]


async def test_paid_credit_error_sets_cooldown_and_skips_next_time(router, calls, monkeypatch):
    monkeypatch.setattr(pv, "searxng_search", recorder(calls, "searxng", []))
    monkeypatch.setattr(pv, "ddgs_search", recorder(calls, "ddgs", []))
    monkeypatch.setitem(pv.PAID_SEARCH, "parallel", recorder(calls, "parallel", exc=pv.ProviderError("parallel", "credits", "no money", 402)))
    monkeypatch.setitem(pv.PAID_SEARCH, "exa", recorder(calls, "exa", GOOD_RESULTS))
    out = await router.search("crawl4ai docker", 3)
    assert out["provider"] == "exa"
    cd = router.store.cooldown_get("parallel")
    assert cd and cd[0] > time.time() + 3000
    calls.clear()
    out = await router.search("crawl4ai docker other words", 3)
    assert "parallel" not in calls
    assert any(a.get("provider") == "parallel" and "cooldown" in a.get("skipped", "") for a in out["attempts"])


async def test_allow_paid_false_never_calls_paid(router, calls, monkeypatch):
    monkeypatch.setattr(pv, "searxng_search", recorder(calls, "searxng", []))
    monkeypatch.setattr(pv, "ddgs_search", recorder(calls, "ddgs", []))
    for name in pv.PAID_SEARCH:
        monkeypatch.setitem(pv.PAID_SEARCH, name, recorder(calls, name, GOOD_RESULTS))
    out = await router.search("crawl4ai docker", 3, allow_paid=False)
    assert calls == ["searxng", "ddgs"]
    assert out["provider"] is None


async def test_missing_key_is_skipped(tmp_path, calls, monkeypatch):
    r = Router(make_settings(tmp_path, keys={"firecrawl": "k"}), Store(tmp_path))
    monkeypatch.setattr(pv, "searxng_search", recorder(calls, "searxng", []))
    monkeypatch.setattr(pv, "ddgs_search", recorder(calls, "ddgs", []))
    for name in pv.PAID_SEARCH:
        monkeypatch.setitem(pv.PAID_SEARCH, name, recorder(calls, name, GOOD_RESULTS))
    out = await r.search("crawl4ai docker", 3)
    assert out["provider"] == "firecrawl"
    assert calls == ["searxng", "ddgs", "firecrawl"]
    assert [a["provider"] for a in out["attempts"]] == ["searxng", "ddgs", "firecrawl"]


async def test_fetch_served_by_crawl4ai(router, calls, monkeypatch):
    monkeypatch.setattr(pv, "crawl4ai_fetch", recorder(calls, "crawl4ai", GOOD_PAGE))
    monkeypatch.setattr(pv, "http_fetch", recorder(calls, "http", GOOD_PAGE))
    out = await router.fetch("https://a.dev/1", 2000)
    assert out["provider"] == "crawl4ai"
    assert calls == ["crawl4ai"]
    assert out["next_offset"] is None or out["next_offset"] == 2000


async def test_fetch_blocked_page_goes_to_firecrawl(router, calls, monkeypatch):
    blocked = {"url": "https://a.dev/1", "status": 403, "title": "Just a moment...", "content": "Just a moment...", "links": []}
    monkeypatch.setattr(pv, "crawl4ai_fetch", recorder(calls, "crawl4ai", blocked))
    monkeypatch.setattr(pv, "http_fetch", recorder(calls, "http", blocked))
    monkeypatch.setitem(pv.PAID_FETCH, "firecrawl", recorder(calls, "firecrawl", GOOD_PAGE))
    out = await router.fetch("https://a.dev/1", 2000)
    assert out["provider"] == "firecrawl"
    assert calls == ["crawl4ai", "http", "firecrawl"]


async def test_short_page_confirmed_by_two_local_fetchers_stays_local(router, calls, monkeypatch):
    short = {"url": "https://example.com", "status": 200, "title": "Example Domain", "content": "Example Domain. This domain is for examples.", "links": []}
    monkeypatch.setattr(pv, "crawl4ai_fetch", recorder(calls, "crawl4ai", short))
    monkeypatch.setattr(pv, "http_fetch", recorder(calls, "http", short))
    for name in pv.PAID_FETCH:
        monkeypatch.setitem(pv.PAID_FETCH, name, recorder(calls, name, GOOD_PAGE))
    out = await router.fetch("https://example.com", 2000)
    assert out["provider"] in ("crawl4ai", "http")
    assert calls == ["crawl4ai", "http"]


async def test_fetch_offset_pagination(router, calls, monkeypatch):
    monkeypatch.setattr(pv, "crawl4ai_fetch", recorder(calls, "crawl4ai", GOOD_PAGE))
    first = await router.fetch("https://a.dev/1", 500)
    assert first["next_offset"] == 500
    second = await router.fetch("https://a.dev/1", 500, offset=first["next_offset"])
    assert second["offset"] == 500 and second["cached"] is True


async def test_unknown_provider_rejected(router):
    with pytest.raises(ValueError):
        await router.search("x y z", 3, provider="google")
