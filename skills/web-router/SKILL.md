---
name: web-router
description: Search the web and read full pages, PDFs or whole sites through the local web_router MCP. Use it when built-in web search is missing, fails, hits a limit or gives nothing useful, and whenever a full page must be read.
---

# web_router

Use the client's built-in web search first for ordinary lookups when it is in your tool list. If it is not there, use web_router for every search. Switch to web_router when the built-in search returns nothing useful, hits a limit, fails or cannot open a page. Use web_router directly to read a full page or PDF as Markdown, to crawl a site or to list its URLs.

The tools live in the `web_router` MCP server. In Codex they are deferred. Find `mcp__web_router__*` in `ALL_TOOLS` and call them inside `exec`, for example `await tools.mcp__web_router__search({ query: "..." })`. In other clients they are named `mcp__web_router__search` and so on.

- `search` takes a query and optionally `max_results`, `time_range` (day, week, month or year) and `language`.
- `fetch` reads one page or PDF as Markdown. Long pages come in chunks. The end of each chunk says which `offset` to pass to read the next one.
- `crawl` reads several pages of one site.
- `map` lists a site's URLs.

The server picks engines itself. Free local engines go first and paid APIs are used only when local results fail its quality checks, so never ask for a specific engine. A warning in the response means the result is weak and nothing better was available.

If results do not answer the question, reformulate the query and search again. If a call returns an error, retry once, then reformulate. Use a browser only after both the built-in search and web_router have failed.

When exact figures from a specific site matter (prices, rates, versions, dates), open that page with web_router `fetch` and check them there. The built-in search may blend in numbers from other sources.

Do not write "the search limit ran out before I could verify X" while the built-in search, web_router or a browser can still be used.
