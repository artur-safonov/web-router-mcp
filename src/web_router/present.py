"""Compact responses for the default (simple) mode.

The router always produces full diagnostics. In simple mode the server passes every
response through these functions so the agent only sees what it needs to work with.
Page text (fetch and crawl) is returned as plain Markdown. Inside JSON every line break
and quote would be escaped, which is harder to read and costs extra tokens.
WEB_ROUTER_ADVANCED=1 returns the full responses instead.
"""

from __future__ import annotations

from typing import Any

RESULT_FIELDS = ("title", "url", "snippet", "published")
WEAK_SEARCH = "These results failed the relevance check and no better engine was available. Try a reformulated query."
FAILED_SEARCH = "Search failed on every engine. Retry once, then try a reformulated query."
WEAK_PAGE = "The page may be blocked or incomplete and no better fetcher was available."
FAILED_PAGE = "Could not read this page with any fetcher."


def search(out: dict[str, Any]) -> dict[str, Any]:
    res: dict[str, Any] = {
        "results": [{k: r[k] for k in RESULT_FIELDS if r.get(k)} for r in out.get("results") or []],
    }
    if out.get("error"):
        res["error"] = FAILED_SEARCH
    elif out.get("warning"):
        res["warning"] = WEAK_SEARCH
    return res


def fetch(out: dict[str, Any]) -> str:
    url = out.get("final_url") or out.get("url") or ""
    if out.get("error"):
        return f"Error: {FAILED_PAGE}\nURL: {url}"
    content = out.get("content") or ""
    offset = out.get("offset") or 0
    total = out.get("total_chars")
    next_offset = out.get("next_offset")
    head = []
    if out.get("title"):
        head.append(f"Title: {out['title']}")
    head.append(f"URL: {url}")
    if out.get("warning"):
        head.append(f"Warning: {WEAK_PAGE}")
    parts = ["\n".join(head), content]
    if out.get("links"):
        parts.append("Links:\n" + "\n".join(f"- {link}" for link in out["links"]))
    if next_offset is not None:
        end = offset + len(content)
        parts.append(
            f"[Characters {offset}-{end} of {total}. More text remains: call fetch with the same url and offset={next_offset}.]"
        )
    elif offset:
        parts.append(f"[Characters {offset}-{offset + len(content)} of {total}. End of page.]")
    return "\n\n".join(p for p in parts if p)


def crawl(out: dict[str, Any]) -> str:
    pages = out.get("pages") or []
    sections = [f"Crawled {len(pages)} page(s) starting at {out.get('start_url')}"]
    failed = False
    for p in pages:
        content = p.get("content") or ""
        lines = [f"## {p.get('title') or p.get('url')}", f"URL: {p.get('url')}"]
        if not p.get("ok"):
            failed = True
            lines.append("Failed: this page could not be read during the crawl.")
        elif (p.get("total_chars") or 0) > len(content):
            lines.append(f"Truncated: {len(content)} of {p.get('total_chars')} characters. Use fetch for the full page.")
        sections.append("\n".join(lines) + ("\n\n" + content if content else ""))
    if failed:
        sections.append("Pages marked failed can be read one by one with fetch.")
    if out.get("discovered_not_crawled"):
        sections.append("Found but not crawled:\n" + "\n".join(f"- {u}" for u in out["discovered_not_crawled"]))
    return "\n\n---\n\n".join(sections)


def map_site(out: dict[str, Any]) -> dict[str, Any]:
    return {"url": out.get("url"), "total": out.get("total"), "urls": out.get("urls") or []}
