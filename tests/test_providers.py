from web_router.providers import dedupe


def test_dedupe_drops_hostless_and_duplicate_urls():
    rows = [
        {"url": "http:///go/v1/AeNJFmxopwAX"},
        {"url": "https://www.example.com/a/"},
        {"url": "https://example.com/a"},
        {"url": "javascript:void(0)"},
        {"url": ""},
        {"url": "https://example.org/b"},
    ]
    assert [r["url"] for r in dedupe(rows, 10)] == ["https://www.example.com/a/", "https://example.org/b"]
