from __future__ import annotations

import asyncio
import io
import re
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from .config import Settings

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BROWSER_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf;q=0.8,*/*;q=0.7",
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8,uk;q=0.7",
}
COOLDOWN_SECONDS = {"auth": 24 * 3600, "credits": 6 * 3600, "rate": 600, "server": 180, "network": 120}
TIME_RANGES = ("day", "week", "month", "year")
HREF_RE = re.compile(r"""href\s*=\s*["']([^"'#]+)""", re.I)


class ProviderError(Exception):
    def __init__(self, provider: str, kind: str, message: str, status: int | None = None) -> None:
        super().__init__(f"{provider}: {kind}: {message}")
        self.provider = provider
        self.kind = kind
        self.message = message
        self.status = status


def classify(provider: str, response: httpx.Response) -> ProviderError:
    body = response.text[:400].replace("\n", " ")
    low = body.lower()
    s = response.status_code
    if s in (401, 403):
        kind = "auth"
    elif s in (402, 432, 433):
        kind = "credits"
    elif s == 429:
        credit_words = ("credit", "quota", "billing", "usage limit", "upgrade", "plan")
        kind = "credits" if any(w in low for w in credit_words) else "rate"
    elif s >= 500:
        kind = "server"
    else:
        kind = "bad_request"
    return ProviderError(provider, kind, body, s)


async def _post_json(
    client: httpx.AsyncClient,
    provider: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float = 60,
) -> Any:
    try:
        r = await client.post(url, headers=headers, json=payload, timeout=timeout)
    except httpx.TimeoutException as e:
        raise ProviderError(provider, "network", f"timeout: {type(e).__name__}") from e
    except httpx.HTTPError as e:
        raise ProviderError(provider, "network", str(e) or type(e).__name__) from e
    if r.status_code >= 400:
        raise classify(provider, r)
    try:
        return r.json()
    except ValueError as e:
        raise ProviderError(provider, "bad_response", r.text[:200], r.status_code) from e


def _result(title: Any, url: Any, snippet: Any, published: Any = None, **extra: Any) -> dict[str, Any]:
    out = {
        "title": str(title or "").strip(),
        "url": str(url or "").strip(),
        "snippet": re.sub(r"\s+", " ", str(snippet or "")).strip()[:700],
    }
    if published:
        out["published"] = str(published)
    out.update({k: v for k, v in extra.items() if v})
    return out


def dedupe(results: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out = []
    for r in results:
        url = r.get("url") or ""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            continue
        key = url.rstrip("/").removeprefix("https://").removeprefix("http://").removeprefix("www.")
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- local search


async def searxng_search(
    client: httpx.AsyncClient,
    s: Settings,
    query: str,
    n: int,
    time_range: str | None = None,
    language: str | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"q": query, "format": "json", "safesearch": 0}
    if time_range in TIME_RANGES:
        params["time_range"] = time_range
    if language:
        params["language"] = language
    results: list[dict[str, Any]] = []
    for page in (1, 2):
        params["pageno"] = page
        try:
            r = await client.get(f"{s.searxng_url}/search", params=params, timeout=25)
        except httpx.HTTPError as e:
            raise ProviderError("searxng", "network", str(e) or type(e).__name__) from e
        if r.status_code != 200:
            raise ProviderError("searxng", "server" if r.status_code >= 500 else "bad_request", r.text[:200], r.status_code)
        data = r.json()
        for item in data.get("results", []):
            results.append(
                _result(
                    item.get("title"),
                    item.get("url"),
                    item.get("content"),
                    item.get("publishedDate"),
                    engines=",".join(item.get("engines") or []),
                )
            )
        if len(dedupe(results, n)) >= n or not data.get("results"):
            break
    return dedupe(results, n)


async def ddgs_search(query: str, n: int, time_range: str | None = None) -> list[dict[str, Any]]:
    def run() -> list[dict[str, Any]]:
        from ddgs import DDGS

        timelimit = {"day": "d", "week": "w", "month": "m", "year": "y"}.get(time_range or "")
        rows = DDGS(timeout=15).text(query, max_results=n, timelimit=timelimit) or []
        return [_result(x.get("title"), x.get("href"), x.get("body")) for x in rows]

    try:
        return dedupe(await asyncio.to_thread(run), n)
    except Exception as e:  # ddgs raises its own exception types
        raise ProviderError("ddgs", "network", f"{type(e).__name__}: {e}"[:300]) from e


# ----------------------------------------------------------------- local fetch


def _crawl4ai_payload(urls: list[str]) -> dict[str, Any]:
    return {
        "urls": urls,
        "crawler_config": {
            "type": "CrawlerRunConfig",
            "params": {
                "cache_mode": "bypass",
                "page_timeout": 45000,
                "excluded_tags": ["nav", "footer", "aside", "form", "script", "style", "noscript"],
                "markdown_generator": {
                    "type": "DefaultMarkdownGenerator",
                    "params": {
                        "content_filter": {
                            "type": "PruningContentFilter",
                            "params": {"threshold": 0.45, "threshold_type": "dynamic"},
                        }
                    },
                },
            },
        },
    }


def _pick_markdown(md: Any) -> str:
    if isinstance(md, str):
        return md
    if not isinstance(md, dict):
        return ""
    raw = md.get("raw_markdown") or ""
    fit = md.get("fit_markdown") or ""
    if fit and (len(fit) >= 1500 or len(fit) >= 0.4 * len(raw)):
        return fit
    return raw


def _status_from_error(message: str) -> int | None:
    m = re.search(r"status(?:_code)?[\s:=]+(\d{3})", message, re.I)
    if m:
        return int(m.group(1))
    if "ERR_HTTP_RESPONSE_CODE_FAILURE" in message:
        return 400
    return None


async def crawl4ai_fetch_many(client: httpx.AsyncClient, s: Settings, urls: list[str]) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {s.crawl4ai_token}"} if s.crawl4ai_token else {}
    try:
        r = await client.post(f"{s.crawl4ai_url}/crawl", headers=headers, json=_crawl4ai_payload(urls), timeout=120)
    except httpx.HTTPError as e:
        raise ProviderError("crawl4ai", "network", str(e) or type(e).__name__) from e
    if r.status_code >= 400:
        err = classify("crawl4ai", r)
        if err.kind in ("auth", "credits"):
            err.kind = "server"  # local service misconfiguration, never a billing issue
        raise err
    data = r.json()
    out = []
    for item in data.get("results", []):
        links = item.get("links") or {}
        internal = [x.get("href") for x in links.get("internal", []) if isinstance(x, dict) and x.get("href")]
        external = [x.get("href") for x in links.get("external", []) if isinstance(x, dict) and x.get("href")]
        error = (item.get("error_message") or "").strip()
        status = item.get("status_code")
        if not item.get("success") and status is None:
            status = _status_from_error(error)
        out.append(
            {
                "url": item.get("url"),
                "final_url": item.get("redirected_url") or item.get("url"),
                "status": status,
                "title": ((item.get("metadata") or {}).get("title") or "").strip(),
                "content": _pick_markdown(item.get("markdown")),
                "links": internal + external,
                "error": error.splitlines()[0][:300] if error else None,
            }
        )
    return out


async def crawl4ai_fetch(client: httpx.AsyncClient, s: Settings, url: str) -> dict[str, Any]:
    rows = await crawl4ai_fetch_many(client, s, [url])
    if not rows:
        raise ProviderError("crawl4ai", "bad_response", "no results")
    return rows[0]


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages):
        try:
            pages.append(f"## Page {i + 1}\n\n" + (page.extract_text() or ""))
        except Exception:
            continue
    return "\n\n".join(pages)


def _html_to_markdown(html: str, url: str) -> tuple[str, str]:
    import trafilatura

    text = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_links=True,
        include_tables=True,
        include_formatting=True,
        favor_recall=True,
    ) or ""
    title = ""
    try:
        meta = trafilatura.extract_metadata(html, default_url=url)
        title = (meta.title if meta else "") or ""
    except Exception:
        pass
    return text, title


async def http_fetch(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    try:
        r = await client.get(url, headers=BROWSER_HEADERS, follow_redirects=True, timeout=30)
    except httpx.HTTPError as e:
        raise ProviderError("http", "network", str(e) or type(e).__name__) from e
    ctype = r.headers.get("content-type", "").lower()
    final_url = str(r.url)
    links: list[str] = []
    title = ""
    if "pdf" in ctype or final_url.lower().split("?")[0].endswith(".pdf"):
        content = await asyncio.to_thread(_pdf_text, r.content)
    elif "html" in ctype or "xml" in ctype or not ctype:
        html = r.text
        content, title = await asyncio.to_thread(_html_to_markdown, html, final_url)
        links = [urljoin(final_url, h) for h in HREF_RE.findall(html)[:2000]]
    elif ctype.startswith("text/") or "json" in ctype:
        content = r.text
    else:
        content = ""
    return {
        "url": url,
        "final_url": final_url,
        "status": r.status_code,
        "title": title,
        "content": content,
        "links": links,
    }


# ---------------------------------------------------------------- paid search


async def parallel_search(client, s: Settings, query, n, time_range=None, language=None):
    payload = {"objective": query, "search_queries": [query[:200]], "advanced_settings": {"max_results": n}}
    data = await _post_json(
        client, "parallel", "https://api.parallel.ai/v1/search", {"x-api-key": s.keys["parallel"]}, payload
    )
    return dedupe(
        [
            _result(x.get("title"), x.get("url"), " ".join(x.get("excerpts") or []), x.get("publish_date"))
            for x in data.get("results", [])
        ],
        n,
    )


async def exa_search(client, s: Settings, query, n, time_range=None, language=None):
    payload: dict[str, Any] = {"query": query, "numResults": n, "type": "auto", "contents": {"highlights": True}}
    data = await _post_json(client, "exa", "https://api.exa.ai/search", {"x-api-key": s.keys["exa"]}, payload)
    return dedupe(
        [
            _result(x.get("title"), x.get("url"), " ".join(x.get("highlights") or []) or x.get("text"), x.get("publishedDate"))
            for x in data.get("results", [])
        ],
        n,
    )


async def tavily_search(client, s: Settings, query, n, time_range=None, language=None):
    payload: dict[str, Any] = {"query": query, "max_results": n, "search_depth": "basic"}
    if time_range in TIME_RANGES:
        payload["time_range"] = time_range
    data = await _post_json(
        client, "tavily", "https://api.tavily.com/search", {"Authorization": f"Bearer {s.keys['tavily']}"}, payload
    )
    return dedupe(
        [_result(x.get("title"), x.get("url"), x.get("content"), x.get("published_date")) for x in data.get("results", [])],
        n,
    )


async def firecrawl_search(client, s: Settings, query, n, time_range=None, language=None):
    payload: dict[str, Any] = {"query": query, "limit": n}
    tbs = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}.get(time_range or "")
    if tbs:
        payload["tbs"] = tbs
    data = await _post_json(
        client,
        "firecrawl",
        "https://api.firecrawl.dev/v2/search",
        {"Authorization": f"Bearer {s.keys['firecrawl']}"},
        payload,
    )
    body = data.get("data") or {}
    rows = body.get("web", []) if isinstance(body, dict) else body
    return dedupe([_result(x.get("title"), x.get("url"), x.get("description")) for x in rows], n)


# ----------------------------------------------------------------- paid fetch


async def firecrawl_fetch(client, s: Settings, url):
    data = await _post_json(
        client,
        "firecrawl",
        "https://api.firecrawl.dev/v2/scrape",
        {"Authorization": f"Bearer {s.keys['firecrawl']}"},
        {"url": url, "formats": ["markdown"], "onlyMainContent": True},
        timeout=120,
    )
    body = data.get("data") or {}
    meta = body.get("metadata") or {}
    return {
        "url": url,
        "final_url": meta.get("sourceURL") or meta.get("url") or url,
        "status": meta.get("statusCode"),
        "title": meta.get("title") or "",
        "content": body.get("markdown") or "",
        "links": body.get("links") or [],
    }


async def parallel_fetch(client, s: Settings, url):
    data = await _post_json(
        client,
        "parallel",
        "https://api.parallel.ai/v1/extract",
        {"x-api-key": s.keys["parallel"]},
        {"urls": [url], "advanced_settings": {"full_content": True}},
        timeout=120,
    )
    results = data.get("results") or []
    if not results:
        errs = data.get("errors") or [{}]
        raise ProviderError("parallel", "fetch_failed", str(errs[0].get("content") or errs[0])[:200], errs[0].get("http_status_code"))
    x = results[0]
    return {
        "url": url,
        "final_url": x.get("url") or url,
        "status": None,
        "title": x.get("title") or "",
        "content": x.get("full_content") or "\n\n".join(x.get("excerpts") or []),
        "links": x.get("links") or [],
    }


async def exa_fetch(client, s: Settings, url):
    data = await _post_json(
        client, "exa", "https://api.exa.ai/contents", {"x-api-key": s.keys["exa"]}, {"urls": [url], "text": True}, timeout=120
    )
    results = data.get("results") or []
    if not results:
        raise ProviderError("exa", "fetch_failed", str(data.get("statuses") or data)[:200])
    x = results[0]
    return {"url": url, "final_url": x.get("url") or url, "status": None, "title": x.get("title") or "", "content": x.get("text") or "", "links": []}


async def tavily_fetch(client, s: Settings, url):
    data = await _post_json(
        client,
        "tavily",
        "https://api.tavily.com/extract",
        {"Authorization": f"Bearer {s.keys['tavily']}"},
        {"urls": [url], "format": "markdown"},
        timeout=120,
    )
    results = data.get("results") or []
    if not results:
        raise ProviderError("tavily", "fetch_failed", str(data.get("failed_results") or data)[:200])
    x = results[0]
    return {"url": url, "final_url": x.get("url") or url, "status": None, "title": "", "content": x.get("raw_content") or "", "links": []}


PAID_SEARCH = {"parallel": parallel_search, "exa": exa_search, "tavily": tavily_search, "firecrawl": firecrawl_search}
PAID_FETCH = {"firecrawl": firecrawl_fetch, "parallel": parallel_fetch, "exa": exa_fetch, "tavily": tavily_fetch}


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()

