<div align="center">

# web-router

**Local-first web search and scraping for AI agents, exposed as one MCP server.**

Free self-hosted engines (SearXNG + Crawl4AI) answer first.
Firecrawl, Parallel, Exa and Tavily are called **only** when the local result fails a quality check.

[![tests](https://github.com/artur-safonov/web-router-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/artur-safonov/web-router-mcp/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![MCP](https://img.shields.io/badge/MCP-stdio-8A2BE2.svg)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

</div>

---

## Why

Hosted search APIs for agents are great, and they bill per call. Most agent searches ("python asyncio timeout", "react useEffect cleanup") are answered just as well by a free metasearch engine, and most pages render fine in a local headless browser.

**web-router** gives your agent a single set of tools (`search`, `fetch`, `crawl`, `map`, `status`). Each call walks a chain of providers from free to paid and stops at the first result that passes a quality check. Every response says which provider served it and why the earlier ones were skipped, so you always know what you paid for.

```mermaid
flowchart LR
    A[agent] -->|search| S1[SearXNG<br/>Google CSE · Bing · Brave · Yahoo · Yandex]
    S1 -- fails check --> S2[DuckDuckGo<br/>ddgs]
    S2 -- fails check --> P1[(Parallel → Exa → Tavily → Firecrawl)]
    A -->|fetch| F1[Crawl4AI<br/>headless Chromium]
    F1 -- fails check --> F2[HTTP + trafilatura / pypdf]
    F2 -- fails check --> P2[(Firecrawl → Parallel → Exa → Tavily)]
    classDef free fill:#e8f5e9,stroke:#43a047,color:#1b5e20
    classDef paid fill:#fff3e0,stroke:#fb8c00,color:#e65100
    class S1,S2,F1,F2 free
    class P1,P2 paid
```

## Features

- **One MCP server, five tools.** Your agent never has to choose between providers.
- **Quality gates, not just error handling.** It falls back on empty or irrelevant search results, Cloudflare and CAPTCHA pages, HTTP 4xx/5xx, JavaScript-only shells and link-farm pages, as well as on errors.
- **Cost control.** Results are cached (6 h for searches, 24 h for pages). A provider that answers "out of credits" or "rate limited" is paused automatically. You can disable paid calls per request or globally.
- **Self-healing stack.** Containers restart on failure, autoheal restarts unhealthy ones, a watchdog brings Docker back after reboots, and the server itself repairs the stack when a local call fails.
- **Long pages and PDFs.** `fetch` returns Markdown in chunks (`offset` / `next_offset`) and extracts text from PDFs.
- **Bring only the keys you have.** Every paid provider is optional. With no keys at all it is a fully free local search stack.

## Quick start

**Requirements:** [Docker](https://docs.docker.com/get-docker/) (Desktop or Engine) and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/artur-safonov/web-router-mcp.git
cd web-router-mcp
uv sync
uv run web-router-init            # creates .env with random secrets for SearXNG and Crawl4AI
docker compose -f docker/docker-compose.yml --env-file .env up -d
uv run python scripts/smoke.py    # live check: searches, page fetches, a crawl and a site map (free providers only)
```

Optionally add API keys to `.env` (`FIRECRAWL_API_KEY`, `PARALLEL_API_KEY`, `EXA_API_KEY`, `TAVILY_API_KEY`) and run `uv run python scripts/smoke.py --paid`.

### Connect your agent

Replace `/path/to/web-router-mcp` with your clone path.

<details open>
<summary><b>Codex</b> (<code>~/.codex/config.toml</code>)</summary>

```toml
[mcp_servers.web_router]
command = "uv"
args = ["--directory", "/path/to/web-router-mcp", "run", "web-router"]
startup_timeout_sec = 30
tool_timeout_sec = 300

# optional: make web_router the only way to search
web_search = "disabled"
```
</details>

<details>
<summary><b>Claude Code</b></summary>

```bash
claude mcp add web_router -- uv --directory /path/to/web-router-mcp run web-router
```
</details>

<details>
<summary><b>Claude Desktop, Cursor, Windsurf and other JSON-configured clients</b></summary>

```json
{
  "mcpServers": {
    "web_router": {
      "command": "uv",
      "args": ["--directory", "/path/to/web-router-mcp", "run", "web-router"]
    }
  }
}
```
</details>

### Keep it running after reboots

| OS | What to do |
| --- | --- |
| **Windows** | Enable *Start Docker Desktop when you sign in*, then run `powershell -File scripts/install-autostart.ps1`. It registers a Task Scheduler job that runs the watchdog 45 s after logon and every 5 minutes, with no console window. |
| **Linux** | `sudo systemctl enable docker` (or enable Docker Desktop autostart), then `bash scripts/install-autostart.sh` to install a systemd user timer. |
| **macOS** | Enable Docker Desktop autostart and add a cron entry: `*/5 * * * * cd /path/to/web-router-mcp && .venv/bin/python -m web_router.ensure` |

The containers use `restart: unless-stopped`, so the watchdog only matters when Docker itself was not running or a container was stopped by hand.

## Tools

| Tool | What it does | Useful parameters |
| --- | --- | --- |
| `search` | Web search with title, URL and snippet per result | `max_results`, `time_range` (day/week/month/year), `language`, `skip_local`, `allow_paid`, `provider` |
| `fetch` | Read one page or PDF as Markdown | `max_chars`, `offset`, `include_links`, `skip_local`, `allow_paid`, `provider` |
| `crawl` | Breadth-first crawl of a site, local fetchers only | `max_pages` (≤60), `max_depth`, `same_domain_only`, `include_pattern`, `exclude_pattern` |
| `map` | List a site's URLs from sitemaps and page links | `search`, `limit` |
| `status` | Health of Docker and local services, configured keys, cooldowns, usage in the last 24 h | `heal`, `reset_cooldowns` |

`crawl` and `map` never call paid APIs because paid crawls bill per page. Pages that fail inside a crawl are marked `ok: false`, and the agent can retry them one by one with `fetch`, which does have the paid fallback.

Every `search` and `fetch` response includes the chain that was tried:

```json
{
  "provider": "firecrawl",
  "paid": true,
  "title": "mcp-omnisearch - npm",
  "content": "# mcp-omnisearch ...",
  "total_chars": 8545,
  "next_offset": null,
  "attempts": [
    { "provider": "crawl4ai",  "ok": false, "reason": "http_403", "ms": 2140 },
    { "provider": "http",      "ok": false, "reason": "blocked:just a moment...", "ms": 310 },
    { "provider": "firecrawl", "ok": true,  "reason": "ok", "ms": 2650 }
  ]
}
```

### Suggested agent instructions

Drop this into `AGENTS.md`, `CLAUDE.md` or your system prompt:

```markdown
Use the web_router MCP for all web search and page reading.
If results exist but do not answer the question, reformulate the query and search again
before using skip_local=true. Use crawl/map to read several pages of one site.
If a call fails, call status (heal=true when a local service is down) and retry once.
```

## How the quality checks work

**Search** results fail when there are none, when there are fewer than three, or when less than 30% of them mention any (stemmed) query word. The stemming is crude but works for English, Russian and Ukrainian.

**Pages** fail on:

- HTTP status ≥ 400;
- Cloudflare, CAPTCHA or "verify you are human" markers in a short page, or a block-page title;
- an anti-bot error from the fetcher;
- fewer than 200 characters of text;
- pages that are more than 60% Markdown links.

If both local fetchers return the same short page (for example `example.com`), the page is accepted as genuinely short and no paid call is made. When nothing passes, the best available result is returned with a `warning` so the agent still gets something.

## Paid providers

| Provider | Search | Fetch | Key |
| --- | --- | --- | --- |
| [Firecrawl](https://firecrawl.dev) | `/v2/search` | `/v2/scrape` | `FIRECRAWL_API_KEY` |
| [Parallel](https://parallel.ai) | `/v1/search` | `/v1/extract` | `PARALLEL_API_KEY` |
| [Exa](https://exa.ai) | `/search` | `/contents` | `EXA_API_KEY` |
| [Tavily](https://tavily.com) | `/search` | `/extract` | `TAVILY_API_KEY` |

Errors are classified and the provider is paused so a dead account is not hit on every call:

| Error | Pause |
| --- | --- |
| invalid key (401/403) | 24 h |
| out of credits (402, quota) | 6 h |
| rate limited (429) | 10 min |
| server error (5xx) | 3 min |
| network error | 2 min |

After topping up an account, call `status` with `reset_cooldowns=true`.

## Configuration

All settings live in `.env` (see [`.env.example`](.env.example)).

| Variable | Default | Meaning |
| --- | --- | --- |
| `SEARXNG_SECRET`, `CRAWL4AI_API_TOKEN` | generated by `web-router-init` | secrets for the local containers |
| `FIRECRAWL_API_KEY`, `PARALLEL_API_KEY`, `EXA_API_KEY`, `TAVILY_API_KEY` | empty | a provider without a key is skipped |
| `WEB_ROUTER_PAID_SEARCH_ORDER` | `parallel,exa,tavily,firecrawl` | order of paid search fallbacks |
| `WEB_ROUTER_PAID_FETCH_ORDER` | `firecrawl,parallel,exa,tavily` | order of paid fetch fallbacks |
| `WEB_ROUTER_PAID_ENABLED` | `1` | `0` forbids every paid call |
| `SEARXNG_URL` / `CRAWL4AI_URL` | `http://127.0.0.1:18080` / `http://127.0.0.1:11235` | point to existing instances instead of the bundled ones |
| `WEB_ROUTER_DATA_DIR` | `./data` | cache (SQLite), usage log, watchdog log |
| `WEB_ROUTER_HEAL_WAIT_SECONDS` | `150` | how long a self-heal may wait for Docker |

SearXNG engines are set in [`docker/searxng/settings.yml`](docker/searxng/settings.yml). Five independent engines are enabled so one rate-limited upstream does not empty the results. SearXNG suspends an engine by itself after a CAPTCHA, 403 or 429.

## Privacy and footprint

- Both containers listen on `127.0.0.1` only.
- Nothing leaves your machine except the search queries and page requests themselves.
- `data/usage.jsonl` logs which provider served each call, with no content.
- Crawl4AI runs headless Chromium. The compose file gives it 2 GB of shared memory and a 6 GB memory limit.

## Development

```bash
uv sync --group dev
uv run pytest -q                   # unit tests, no network
uv run python scripts/smoke.py     # live end-to-end check against the local stack
uv run python -m web_router.ensure # run the watchdog once and print a JSON report
```

Code map: `router.py` holds the chains, cache and cooldowns, `providers.py` the HTTP clients, `quality.py` the checks, `stack.py` the Docker self-healing and `server.py` the MCP tool definitions.

## Limitations

- SearXNG forwards queries to public engines. Heavy automated use from one IP can get individual engines throttled. The other engines, the DuckDuckGo step and the cache absorb this, but a residential IP and moderate volume work best.
- The relevance check is lexical. It catches unrelated results, but not subtly wrong ones.
- `crawl` is local only by design.
- Respect the terms of service and `robots.txt` of the sites you fetch.

## Prior art

- [mcp-omnisearch](https://github.com/spences10/mcp-omnisearch) combines Tavily, Exa, Firecrawl, Brave and others behind one server, but you pick the provider yourself.
- [SearXNG MCP servers](https://github.com/ihor-sokoliuk/mcp-searxng) and the [Crawl4AI MCP](https://docs.crawl4ai.com) each cover one side.

web-router puts the free stack first and makes paying a fallback with a reason attached.

## License

[MIT](LICENSE)

