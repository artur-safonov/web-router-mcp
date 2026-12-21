from web_router.quality import page_verdict, query_tokens, same_site, search_verdict


def _r(title, url="https://example.com/a", snippet=""):
    return {"title": title, "url": url, "snippet": snippet}


def test_query_tokens_drop_stopwords_and_short_words():
    assert query_tokens("how to use the Crawl4AI docker image") == ["crawl4ai", "docker", "image"]


def test_search_empty_is_bad():
    assert search_verdict("anything", [], 8).reason == "no_results"


def test_search_too_few_results():
    v = search_verdict("python release", [_r("Python release notes")], 8)
    assert not v.ok and v.reason.startswith("too_few_results")


def test_search_relevant_results_pass():
    res = [_r("Python 3.13 release notes"), _r("What's new in Python"), _r("Release schedule")]
    assert search_verdict("python release notes", res, 8).ok


def test_search_irrelevant_results_fail():
    res = [_r("Cooking pasta"), _r("Weather today"), _r("Football scores")]
    v = search_verdict("kubernetes ingress controller", res, 8)
    assert not v.ok and v.reason.startswith("low_relevance")


def test_search_relevance_uses_stems_for_cyrillic():
    res = [_r("Тарифы доставки посылок"), _r("Доставка по Украине"), _r("Нова пошта тарифы")]
    assert search_verdict("тарифи доставки посилок", res, 8).ok


def test_page_http_error():
    assert page_verdict("x" * 1000, status=403).reason == "http_403"


def test_page_cloudflare_challenge():
    v = page_verdict("Just a moment... Checking your browser before accessing", status=200)
    assert not v.ok and v.reason.startswith("blocked")


def test_page_block_title():
    v = page_verdict("some text " * 50, status=200, title="Attention Required! | Cloudflare")
    assert not v.ok and v.reason.startswith("blocked:title")


def test_page_too_short():
    assert page_verdict("tiny page", status=200).reason.startswith("too_short")


def test_page_mostly_links():
    links = " ".join(f"[link {i}](https://example.com/{i})" for i in range(40))
    assert page_verdict(links, status=200).reason == "mostly_links"


def test_page_fetcher_error_with_antibot():
    assert page_verdict("", error="Blocked by anti-bot protection").reason == "blocked:fetcher_detected"


def test_page_long_article_ok_even_with_captcha_word():
    text = ("Long article body about captcha design. " * 200)
    assert page_verdict(text, status=200).ok


def test_same_site_ignores_www():
    assert same_site("https://www.example.com/a", "https://example.com/b")
    assert not same_site("https://example.com", "https://example.org")
