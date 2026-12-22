from __future__ import annotations

import importlib

from web_router import present

ROUTER_SEARCH = {
    "provider": "searxng",
    "paid": False,
    "cached": True,
    "results": [{"title": "T", "url": "https://a.dev", "snippet": "s", "engine": "google"}],
    "attempts": [{"provider": "searxng", "ok": True, "reason": "ok", "ms": 900}],
}


def test_simple_search_keeps_only_results():
    out = present.search(ROUTER_SEARCH)
    assert out == {"results": [{"title": "T", "url": "https://a.dev", "snippet": "s"}]}


def test_simple_search_warning_and_error_are_generic():
    weak = present.search({**ROUTER_SEARCH, "warning": "results failed the quality check (low_relevance:0.10)"})
    assert "low_relevance" not in weak["warning"]
    failed = present.search({"provider": None, "results": [], "error": "all providers failed", "attempts": []})
    assert failed["results"] == [] and "error" in failed


def test_simple_fetch_returns_plain_markdown():
    page = {
        "provider": "crawl4ai", "paid": False, "url": "https://a.dev", "final_url": "https://a.dev/x", "status": 200,
        "title": "T", "content": "# Head\n\nLine \"quoted\"", "total_chars": 21, "offset": 0, "next_offset": None,
        "attempts": [], "cached": True,
    }
    assert present.fetch(page) == 'Title: T\nURL: https://a.dev/x\n\n# Head\n\nLine "quoted"'
    failed = present.fetch({"url": "https://a.dev", "error": "all providers failed", "attempts": []})
    assert failed.startswith("Error:") and "all providers failed" not in failed


def test_simple_fetch_tells_how_to_continue():
    page = {"url": "https://a.dev", "title": "", "content": "abcde", "total_chars": 12, "offset": 0, "next_offset": 5,
            "links": ["https://a.dev/1"], "warning": "captcha"}
    out = present.fetch(page)
    assert "Warning:" in out and "captcha" not in out
    assert "- https://a.dev/1" in out
    assert out.endswith("[Characters 0-5 of 12. More text remains: call fetch with the same url and offset=5.]")
    last = present.fetch({**page, "content": "fghijkl", "offset": 5, "next_offset": None, "links": [], "warning": None})
    assert last.endswith("[Characters 5-12 of 12. End of page.]")


def test_simple_crawl_marks_failed_pages():
    out = present.crawl({
        "start_url": "https://a.dev",
        "pages": [
            {"url": "https://a.dev", "title": "A", "content": "x", "total_chars": 1, "ok": True, "reason": "ok", "provider": "crawl4ai", "status": 200},
            {"url": "https://a.dev/b", "title": "", "content": "", "total_chars": 0, "ok": False, "reason": "http_403", "provider": "http", "status": 403},
        ],
        "discovered_not_crawled": [],
    })
    assert "## A\nURL: https://a.dev\n\nx" in out
    assert "URL: https://a.dev/b\nFailed:" in out and "http_403" not in out
    assert "read one by one with fetch" in out


async def _tools(monkeypatch, tmp_path, advanced: str) -> dict:
    monkeypatch.setenv("WEB_ROUTER_ADVANCED", advanced)
    monkeypatch.setenv("WEB_ROUTER_DATA_DIR", str(tmp_path))
    from web_router import server

    server = importlib.reload(server)
    listed = await server.mcp.list_tools()
    assert all(t.outputSchema is None for t in listed), "responses must be sent once, as text only"
    return {t.name: set((t.inputSchema.get("properties") or {}).keys()) for t in listed}


async def test_default_mode_hides_advanced_controls(monkeypatch, tmp_path):
    tools = await _tools(monkeypatch, tmp_path, "0")
    assert set(tools) == {"search", "fetch", "crawl", "map"}
    assert not {"skip_local", "allow_paid", "provider"} & (tools["search"] | tools["fetch"])


async def test_advanced_mode_exposes_controls_and_status(monkeypatch, tmp_path):
    tools = await _tools(monkeypatch, tmp_path, "1")
    assert "status" in tools
    assert {"skip_local", "allow_paid", "provider"} <= tools["search"]

