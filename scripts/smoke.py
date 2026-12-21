from __future__ import annotations

import asyncio
import json
import sys
import time

from web_router.config import load_settings
from web_router.router import Router

SEARCHES = [
    "crawl4ai docker self-hosting token",
    "open source альтернативы firecrawl",
    "python 3.13 release notes free-threaded",
    "нова пошта тарифи доставки посилок",
]
FETCHES = [
    "https://docs.crawl4ai.com/core/self-hosting/",
    "https://react.dev/learn",
    "https://arxiv.org/pdf/1706.03762",
    "https://www.npmjs.com/package/mcp-omnisearch",
    "https://github.com/searxng/searxng",
    "https://example.com",
]


async def main() -> None:
    allow_paid = "--paid" in sys.argv
    r = Router(load_settings())
    for q in SEARCHES:
        t = time.time()
        out = await r.search(q, 8, allow_paid=allow_paid)
        print(json.dumps({"op": "search", "q": q, "provider": out.get("provider"), "n": len(out.get("results", [])),
                          "warning": out.get("warning"), "s": round(time.time() - t, 1),
                          "attempts": [(a.get("provider"), a.get("ok"), a.get("reason") or a.get("skipped")) for a in out["attempts"]] if "attempts" in out else "cached",
                          "top": [x["url"] for x in out.get("results", [])[:3]]}, ensure_ascii=False))
    for u in FETCHES:
        t = time.time()
        out = await r.fetch(u, 3000, allow_paid=allow_paid)
        print(json.dumps({"op": "fetch", "url": u, "provider": out.get("provider"), "chars": out.get("total_chars"),
                          "title": out.get("title", "")[:60], "warning": out.get("warning"), "note": out.get("note"),
                          "s": round(time.time() - t, 1),
                          "attempts": [(a.get("provider"), a.get("ok"), a.get("reason") or a.get("skipped")) for a in out.get("attempts", [])],
                          "head": (out.get("content") or "")[:120].replace("\n", " ")}, ensure_ascii=False))
    t = time.time()
    c = await r.crawl("https://docs.crawl4ai.com/", max_pages=6, max_depth=1)
    print(json.dumps({"op": "crawl", "pages": [(p["url"], p["provider"], p["ok"], p["total_chars"]) for p in c["pages"]], "s": round(time.time() - t, 1)}, ensure_ascii=False))
    m = await r.map("https://docs.crawl4ai.com/", limit=5)
    print(json.dumps({"op": "map", "total": m["total"], "sources": m["sources"], "sample": m["urls"]}, ensure_ascii=False))
    st = await r.status()
    print(json.dumps({"op": "status", **{k: st[k] for k in ("local_services_healthy", "docker_engine", "paid", "usage_last_24h")}}, ensure_ascii=False))


asyncio.run(main())

