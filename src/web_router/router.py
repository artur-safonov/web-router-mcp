from __future__ import annotations

import asyncio
import gzip
import re
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urldefrag, urlparse

import httpx

from . import providers as pv
from .config import LOCAL_FETCH, LOCAL_SEARCH, PAID, Settings
from .quality import Verdict, page_verdict, same_site, search_verdict
from .stack import engine_up, ensure_stack, health
from .store import Store

SEARCH_TTL = 6 * 3600
FETCH_TTL = 24 * 3600
HEAL_RETRY_AFTER = 120
ASSET_RE = re.compile(
    r"\.(png|jpe?g|gif|webp|svg|ico|css|js|mjs|map|woff2?|ttf|eot|mp4|webm|mp3|wav|zip|gz|tgz|rar|7z|exe|msi|dmg|iso)(\?|$)",
    re.I,
)
LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)

Fn = Callable[[], Awaitable[Any]]


class Router:
    def __init__(self, s: Settings, store: Store | None = None) -> None:
        self.s = s
        self.store = store or Store(s.data_dir)
        self.client = httpx.AsyncClient(limits=httpx.Limits(max_connections=32, max_keepalive_connections=8))
        self._heal_lock = asyncio.Lock()

    # ------------------------------------------------------------- plumbing

    def _paid_skip_reason(self, name: str, allow_paid: bool) -> str | None:
        if not allow_paid:
            return "paid providers disabled for this call"
        if not self.s.paid_enabled:
            return "paid providers disabled (WEB_ROUTER_PAID_ENABLED=0)"
        if not self.s.has_key(name):
            return "no API key configured"
        cd = self.store.cooldown_get(name)
        if cd:
            return f"cooldown {int(cd[0] - time.time())}s after {cd[1]}"
        return None

    async def _heal(self, service: str) -> bool:
        async with self._heal_lock:
            h = await asyncio.to_thread(health, self.s)
            if h.get(service):
                return True
            last = self.store.kv_get("heal_last_failed")
            if last and time.time() - float(last) < HEAL_RETRY_AFTER:
                return False
            report = await asyncio.to_thread(ensure_stack, self.s, self.s.heal_wait_seconds, f"router:{service}")
            self.store.log_usage({"event": "heal", "service": service, "ok": report.get("ok"), "actions": report.get("actions")})
            if not report.get("ok"):
                self.store.kv_set("heal_last_failed", str(time.time()))
            return bool(report.get("ok"))

    async def _local(self, service: str, fn: Fn) -> Any:
        try:
            return await fn()
        except pv.ProviderError as e:
            if e.kind not in ("network", "server"):
                raise
            if not await self._heal(service):
                raise
            return await fn()

    async def _attempt(
        self, attempts: list[dict[str, Any]], op: str, name: str, fn: Fn, judge: Callable[[Any], Verdict]
    ) -> tuple[Any, Verdict | None]:
        paid = name in PAID
        t0 = time.monotonic()
        try:
            res = await fn()
        except pv.ProviderError as e:
            ms = int((time.monotonic() - t0) * 1000)
            attempts.append({"provider": name, "ok": False, "reason": f"{e.kind}: {e.message[:200]}", "ms": ms})
            if paid and e.kind in pv.COOLDOWN_SECONDS:
                self.store.cooldown_set(name, pv.COOLDOWN_SECONDS[e.kind], f"{e.kind} {e.status or ''}".strip())
            self.store.log_usage({"event": "attempt", "op": op, "provider": name, "paid": paid, "ok": False, "reason": e.kind})
            return None, None
        except Exception as e:  # never let one provider break the chain
            ms = int((time.monotonic() - t0) * 1000)
            attempts.append({"provider": name, "ok": False, "reason": f"error: {type(e).__name__}: {e}"[:250], "ms": ms})
            self.store.log_usage({"event": "attempt", "op": op, "provider": name, "paid": paid, "ok": False, "reason": "exception"})
            return None, None
        ms = int((time.monotonic() - t0) * 1000)
        v = judge(res)
        attempts.append({"provider": name, "ok": v.ok, "reason": v.reason, "ms": ms})
        self.store.log_usage({"event": "attempt", "op": op, "provider": name, "paid": paid, "ok": v.ok, "reason": v.reason})
        return res, v

    @staticmethod
    def _chain(local: tuple[str, ...], paid_order: tuple[str, ...], skip_local: bool, provider: str | None) -> list[str]:
        if provider and provider != "auto":
            if provider not in local and provider not in PAID:
                raise ValueError(f"unknown provider {provider!r}")
            return [provider]
        return ([] if skip_local else list(local)) + list(paid_order)

    # ----------------------------------------------------------------- search

    def _search_fn(self, name: str, query: str, n: int, time_range: str | None, language: str | None) -> Fn:
        if name == "searxng":
            return lambda: self._local(
                "searxng", lambda: pv.searxng_search(self.client, self.s, query, n, time_range, language)
            )
        if name == "ddgs":
            return lambda: pv.ddgs_search(query, n, time_range)
        f = pv.PAID_SEARCH[name]
        return lambda: f(self.client, self.s, query, n, time_range, language)

    async def search(
        self,
        query: str,
        max_results: int = 8,
        time_range: str | None = None,
        language: str | None = None,
        skip_local: bool = False,
        allow_paid: bool = True,
        provider: str = "auto",
    ) -> dict[str, Any]:
        query = (query or "").strip()
        if not query:
            raise ValueError("query is empty")
        n = max(1, min(int(max_results), 20))
        ckey = {"q": query.lower(), "n": n, "t": time_range, "l": language}
        if provider in ("auto", None) and not skip_local:
            cached = self.store.cache_get("search", ckey)
            if cached:
                self.store.log_usage({"event": "served", "op": "search", "provider": "cache"})
                return {**cached, "cached": True}

        attempts: list[dict[str, Any]] = []
        fallback: tuple[str, list[dict[str, Any]], str] | None = None
        for name in self._chain(LOCAL_SEARCH, self.s.paid_search_order, skip_local, provider):
            if name in PAID:
                if provider in ("auto", None) and not self.s.has_key(name):
                    continue
                why = self._paid_skip_reason(name, allow_paid or provider == name)
                if why:
                    attempts.append({"provider": name, "skipped": why})
                    continue
            res, v = await self._attempt(
                attempts, "search", name, self._search_fn(name, query, n, time_range, language),
                lambda r: search_verdict(query, r, n),
            )
            if res is None or v is None:
                continue
            if v.ok:
                out = {"provider": name, "paid": name in PAID, "results": res, "attempts": attempts}
                self.store.cache_put("search", ckey, out, SEARCH_TTL)
                self.store.log_usage({"event": "served", "op": "search", "provider": name})
                return out
            if res and (fallback is None or len(res) > len(fallback[1])):
                fallback = (name, res, v.reason)

        if fallback:
            name, res, reason = fallback
            self.store.log_usage({"event": "served", "op": "search", "provider": name, "degraded": True})
            return {
                "provider": name,
                "paid": name in PAID,
                "results": res,
                "warning": f"results failed the quality check ({reason}); no better provider was available",
                "attempts": attempts,
            }
        return {"provider": None, "results": [], "error": "all providers failed", "attempts": attempts}

    # ------------------------------------------------------------------ fetch

    def _fetch_fn(self, name: str, url: str) -> Fn:
        if name == "crawl4ai":
            return lambda: self._local("crawl4ai", lambda: pv.crawl4ai_fetch(self.client, self.s, url))
        if name == "http":
            return lambda: pv.http_fetch(self.client, url)
        f = pv.PAID_FETCH[name]
        return lambda: f(self.client, self.s, url)

    def _serve_page(self, name: str, res: dict[str, Any], attempts: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
        page = {
            "provider": name,
            "paid": name in PAID,
            "url": res.get("url"),
            "final_url": res.get("final_url"),
            "status": res.get("status"),
            "title": res.get("title") or "",
            "content": res.get("content") or "",
            "links": [x for x in (res.get("links") or []) if isinstance(x, str)][:300],
            "attempts": attempts,
            **extra,
        }
        if "warning" not in extra:
            self.store.cache_put("fetch", {"url": page["url"]}, page, FETCH_TTL)
        self.store.log_usage({"event": "served", "op": "fetch", "provider": name, "degraded": "warning" in extra})
        return page

    async def _fetch_page(self, url: str, skip_local: bool, allow_paid: bool, provider: str) -> dict[str, Any]:
        attempts: list[dict[str, Any]] = []
        candidates: list[tuple[str, dict[str, Any], Verdict]] = []
        for name in self._chain(LOCAL_FETCH, self.s.paid_fetch_order, skip_local, provider):
            if name in PAID:
                if provider in ("auto", None) and not self.s.has_key(name):
                    continue
                why = self._paid_skip_reason(name, allow_paid or provider == name)
                if why:
                    attempts.append({"provider": name, "skipped": why})
                    continue
            res, v = await self._attempt(
                attempts, "fetch", name, self._fetch_fn(name, url),
                lambda r: page_verdict(r.get("content"), r.get("status"), title=r.get("title"), error=r.get("error")),
            )
            if res is None or v is None:
                continue
            if v.ok:
                return self._serve_page(name, res, attempts)
            candidates.append((name, res, v))
            if name == LOCAL_FETCH[-1]:
                short = [(n, r) for n, r, vv in candidates if n in LOCAL_FETCH and vv.reason.startswith("too_short")]
                if len(short) >= 2:
                    best = max(short, key=lambda t: len(t[1].get("content") or ""))
                    return self._serve_page(best[0], best[1], attempts, note="short page confirmed by two local fetchers")
        useful = [c for c in candidates if (c[1].get("content") or "").strip()]
        if useful:
            name, res, v = max(useful, key=lambda c: len(c[1].get("content") or ""))
            return self._serve_page(
                name, res, attempts,
                warning=f"content failed the quality check ({v.reason}); no better provider was available",
            )
        return {"provider": None, "url": url, "content": "", "links": [], "error": "all providers failed", "attempts": attempts}

    async def fetch(
        self,
        url: str,
        max_chars: int = 20000,
        offset: int = 0,
        include_links: bool = False,
        skip_local: bool = False,
        allow_paid: bool = True,
        provider: str = "auto",
    ) -> dict[str, Any]:
        url = (url or "").strip()
        if urlparse(url).scheme not in ("http", "https"):
            raise ValueError("url must start with http:// or https://")
        max_chars = max(500, min(int(max_chars), 200000))
        offset = max(0, int(offset))
        page = None
        if provider in ("auto", None) and not skip_local:
            page = self.store.cache_get("fetch", {"url": url})
            if page:
                page = {**page, "cached": True}
                self.store.log_usage({"event": "served", "op": "fetch", "provider": "cache"})
        if page is None:
            page = await self._fetch_page(url, skip_local, allow_paid, provider)
        content = page.get("content") or ""
        chunk = content[offset : offset + max_chars]
        end = offset + len(chunk)
        out = {k: v for k, v in page.items() if k not in ("content", "links")}
        out.update(
            content=chunk,
            total_chars=len(content),
            offset=offset,
            next_offset=end if end < len(content) else None,
        )
        if include_links:
            out["links"] = (page.get("links") or [])[:150]
        return out

    # ------------------------------------------------------------------ crawl

    @staticmethod
    def _clean_link(link: str) -> str | None:
        link, _ = urldefrag(link.strip())
        if urlparse(link).scheme not in ("http", "https") or ASSET_RE.search(link):
            return None
        return link

    async def _local_batch(self, urls: list[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        try:
            rows = await self._local("crawl4ai", lambda: pv.crawl4ai_fetch_many(self.client, self.s, urls))
        except Exception:
            rows = []
        by_url = {r.get("url"): r for r in rows}
        out = []
        missing = []
        for u in urls:
            r = by_url.get(u)
            if r and page_verdict(r.get("content"), r.get("status"), title=r.get("title"), error=r.get("error")).ok:
                out.append({**r, "provider": "crawl4ai"})
            else:
                missing.append(u)

        async def one(u: str) -> dict[str, Any]:
            try:
                return {**await pv.http_fetch(self.client, u), "provider": "http"}
            except Exception as e:
                prev = by_url.get(u) or {}
                return {"url": u, "status": prev.get("status"), "content": prev.get("content") or "", "links": [], "error": str(e)[:200], "provider": "none"}

        out += await asyncio.gather(*(one(u) for u in missing))
        return out

    async def crawl(
        self,
        url: str,
        max_pages: int = 10,
        max_depth: int = 2,
        same_domain_only: bool = True,
        include_pattern: str | None = None,
        exclude_pattern: str | None = None,
        max_chars_per_page: int = 4000,
    ) -> dict[str, Any]:
        start = self._clean_link(url)
        if not start:
            raise ValueError("url must be an http(s) page")
        max_pages = max(1, min(int(max_pages), 60))
        max_depth = max(0, min(int(max_depth), 5))
        inc = re.compile(include_pattern) if include_pattern else None
        exc = re.compile(exclude_pattern) if exclude_pattern else None
        seen = {start}
        frontier = [start]
        pages: list[dict[str, Any]] = []
        depth = 0
        while frontier and len(pages) < max_pages and depth <= max_depth:
            level = frontier[: max_pages - len(pages)]
            frontier = []
            for i in range(0, len(level), 10):
                rows = await self._local_batch(level[i : i + 10])
                for row in rows:
                    content = row.get("content") or ""
                    v = page_verdict(content, row.get("status"), title=row.get("title"), error=row.get("error"))
                    pages.append(
                        {
                            "url": row.get("url"),
                            "title": row.get("title") or "",
                            "status": row.get("status"),
                            "provider": row.get("provider"),
                            "ok": v.ok,
                            "reason": v.reason,
                            "total_chars": len(content),
                            "content": content[:max_chars_per_page],
                        }
                    )
                    for raw in row.get("links") or []:
                        link = self._clean_link(raw)
                        if not link or link in seen:
                            continue
                        if same_domain_only and not same_site(link, start):
                            continue
                        if inc and not inc.search(link):
                            continue
                        if exc and exc.search(link):
                            continue
                        seen.add(link)
                        frontier.append(link)
            depth += 1
        self.store.log_usage({"event": "served", "op": "crawl", "provider": "local", "pages": len(pages)})
        return {
            "start_url": start,
            "pages_crawled": len(pages),
            "pages": pages,
            "discovered_not_crawled": frontier[:100],
            "note": "crawl uses only local fetchers; call fetch with skip_local=true for a page that failed",
        }

    # -------------------------------------------------------------------- map

    async def map(self, url: str, search: str | None = None, limit: int = 300) -> dict[str, Any]:
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("url must be an http(s) URL")
        base = f"{parsed.scheme}://{parsed.netloc}"
        limit = max(1, min(int(limit), 5000))
        found: set[str] = set()
        sources: list[str] = []
        sitemaps: list[str] = []
        try:
            r = await self.client.get(base + "/robots.txt", headers=pv.BROWSER_HEADERS, timeout=15, follow_redirects=True)
            if r.status_code == 200:
                sitemaps = [ln.split(":", 1)[1].strip() for ln in r.text.splitlines() if ln.lower().startswith("sitemap:")]
        except httpx.HTTPError:
            pass
        if not sitemaps:
            sitemaps = [base + "/sitemap.xml", base + "/sitemap_index.xml"]
        queue = list(dict.fromkeys(sitemaps))
        visited = 0
        while queue and visited < 15 and len(found) < 20000:
            sm = queue.pop(0)
            visited += 1
            try:
                r = await self.client.get(sm, headers=pv.BROWSER_HEADERS, timeout=20, follow_redirects=True)
            except httpx.HTTPError:
                continue
            if r.status_code != 200:
                continue
            body = r.content
            if body[:2] == b"\x1f\x8b":
                try:
                    body = gzip.decompress(body)
                except OSError:
                    continue
            text = body.decode("utf-8", errors="replace")
            locs = LOC_RE.findall(text)
            if locs:
                sources.append(sm)
            for loc in locs:
                if "<sitemapindex" in text[:500].lower() or loc.lower().split("?")[0].endswith((".xml", ".xml.gz")):
                    queue.append(loc)
                else:
                    found.add(loc)
        try:
            page = await self._local_batch([parsed.geturl()])
            for raw in page[0].get("links") or []:
                link = self._clean_link(raw)
                if link and same_site(link, base):
                    found.add(link)
            sources.append("page links")
        except Exception:
            pass
        urls = sorted(found)
        if search:
            needle = search.lower()
            urls = [u for u in urls if needle in u.lower()]
        self.store.log_usage({"event": "served", "op": "map", "provider": "local", "urls": len(urls)})
        return {"url": base, "total": len(urls), "urls": urls[:limit], "sources": sources}

    # ----------------------------------------------------------------- status

    async def status(self, reset_cooldowns: bool = False, heal: bool = False) -> dict[str, Any]:
        if reset_cooldowns:
            self.store.cooldown_clear()
        heal_report = None
        if heal:
            heal_report = await asyncio.to_thread(ensure_stack, self.s, self.s.heal_wait_seconds, "status")
        h = await asyncio.to_thread(health, self.s)
        engine = await asyncio.to_thread(engine_up)
        paid = {}
        for name in PAID:
            cd = self.store.cooldown_get(name)
            paid[name] = {
                "api_key": self.s.has_key(name),
                "cooldown": f"{int(cd[0] - time.time())}s ({cd[1]})" if cd else None,
            }
        out = {
            "local_services_healthy": h,
            "docker_engine": engine,
            "paid_enabled": self.s.paid_enabled,
            "paid": paid,
            "search_chain": list(LOCAL_SEARCH) + list(self.s.paid_search_order),
            "fetch_chain": list(LOCAL_FETCH) + list(self.s.paid_fetch_order),
            "usage_last_24h": self.store.usage_summary(),
        }
        if heal_report:
            out["heal"] = heal_report
        return out

