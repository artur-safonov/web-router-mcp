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

**web-router** gives your agent four tools (`search`, `fetch`, `crawl`, `map`). Each call walks a chain of providers from free to paid and stops at the first result that passes a quality check. The agent gets back only the results. If you want to see which provider served each call, force a provider or check the health of the stack, turn on [advanced mode](#advanced-mode).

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

- **Works out of the box.** One MCP server, four tools with a handful of parameters, responses that contain only results. Your agent never has to choose between providers.
- **Quality gates, not just error handling.** It falls back on empty or irrelevant search results, Cloudflare and CAPTCHA pages, HTTP 4xx/5xx, JavaScript-only shells and link-farm pages, as well as on errors.
- **Cost control.** Results are cached (6 h for searches, 24 h for pages). A provider that answers "out of credits" or "rate limited" is paused automatically. Paid calls can be disabled globally, or per request in advanced mode.
- **Self-healing stack.** Containers restart on failure, autoheal restarts unhealthy ones, a watchdog brings Docker back after reboots, and the server itself repairs the stack when a local call fails.
- **Long pages and PDFs.** `fetch` returns plain Markdown in chunks and extracts text from PDFs. The end of each chunk tells the agent which `offset` to read next.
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

# optional: also turn off the built-in web search
# web_search = "disabled"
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

### Install the agent skill

[`skills/web-router/SKILL.md`](skills/web-router/SKILL.md) tells the agent when to use web-router. The client's built-in web search stays the first choice for ordinary lookups. The agent switches to web-router when that search finds nothing useful, hits a limit, fails or cannot open a page, and goes to it directly to read a full page or PDF, crawl a site or list its URLs. Paid APIs are reached only through web-router, after its free engines.

Without the skill the agent mostly keeps using its built-in search and rarely discovers web-router on its own.

| Client | Install |
| --- | --- |
| **Codex** on macOS or Linux | `mkdir -p ~/.codex/skills && cp -r skills/web-router ~/.codex/skills/` |
| **Codex** on Windows | `New-Item -ItemType Directory -Force $HOME\.codex\skills; Copy-Item -Recurse skills\web-router $HOME\.codex\skills\` |
| **Claude Code** | `mkdir -p ~/.claude/skills && cp -r skills/web-router ~/.claude/skills/` |
| **Other clients** | Paste the text of `SKILL.md` into the system prompt or rules file. |

Restart the client after installing. No AGENTS.md or CLAUDE.md lines are needed. The server also sends its own short usage notes when it connects.

### Built-in search or web-router

We ran the same six queries through Codex's built-in search (answered by Claude) and through web-router. The skill is built on what we saw.

| | Built-in search | web-router |
| --- | --- | --- |
| Returns | a ready answer assembled from several sources | links with snippets, then the page itself through `fetch` |
| Best for | questions where the agent needs to find something and answer | exact figures from one site, full pages, PDFs, whole sites |
| Time per query | 10–25 s | 2–3 s |
| Cost | the client's subscription quota | free, paid APIs only as a fallback |
| Weak spot | may mix in figures from other sources | the agent has to read and combine the sources itself |

In one test the built-in search added price ranges for a product that the store page did not show. That is why the skill tells the agent to open the page with `fetch` whenever exact prices, rates, versions or dates from a specific site matter. Six queries is a small sample, so take the timings as rough.

### Replace other search MCPs and their skills

Plugins and connectors for Firecrawl, Parallel, Exa and Tavily usually ship agent skills, such as `firecrawl` or `parallel-web-search`. Their descriptions are written to be picked as often as possible, for example "use for web searches, factual lookups, current information and documentation questions". Every time the agent follows one of them, it spends credits on that service, even when a free engine would have answered.

Remove those servers and connectors and put their API keys into web-router's `.env`. web-router then uses the same accounts, but only as a fallback. Turn their skills off as well. Disabling a connector does not reliably hide the skills that came with it.

| Client | How |
| --- | --- |
| **Codex** | Remove other search servers from `[mcp_servers]` in `~/.codex/config.toml`. Turn off ChatGPT app connectors for these services with an `[apps.<connector id>]` table containing `enabled = false`. Turn off each of their skills with a `[[skills.config]]` entry holding the skill's `path` and `enabled = false`. The path contains the plugin version, so check again after the plugin updates. |
| **Claude Code** | Remove other search servers with `claude mcp remove <name>`. Uninstall their plugins or delete their folders from `~/.claude/skills`. |
| **Claude Desktop, Cursor and others** | Remove other search servers from the MCP config and delete their rules or skills. |

**If you keep them**, put web-router ahead of them in `AGENTS.md`, `CLAUDE.md` or your system prompt:

```markdown
Use the web_router MCP for web search and page reading.
Use other search MCPs only after web_router has failed for this request.
```

Instructions make a direct call to another tool less likely, but models still do it now and then. Removing the tools and skills is the only reliable way.

**Built-in web search** in Codex, Claude Code and other clients can stay, and the skill uses it first. It runs on the client's subscription and never touches the API keys that web-router protects. If you want every search to go through web-router, turn it off with `web_search = "disabled"` in Codex or `{"permissions": {"deny": ["WebSearch", "WebFetch"]}}` in Claude Code's `.claude/settings.json`, and edit the first paragraph of the skill.

### Keep it running after reboots

| OS | What to do |
| --- | --- |
| **Windows** | Enable *Start Docker Desktop when you sign in*, then run `powershell -File scripts/install-autostart.ps1`. It registers a Task Scheduler job that runs the watchdog 45 s after logon and every 5 minutes, with no console window. |
| **Linux** | `sudo systemctl enable docker` (or enable Docker Desktop autostart), then `bash scripts/install-autostart.sh` to install a systemd user timer. |
| **macOS** | Enable Docker Desktop autostart and add a cron entry: `*/5 * * * * cd /path/to/web-router-mcp && .venv/bin/python -m web_router.ensure` |

The containers use `restart: unless-stopped`, so the watchdog only matters when Docker itself was not running or a container was stopped by hand.

## Tools

| Tool | What it does | Parameters |
| --- | --- | --- |
| `search` | Web search with title, URL and snippet per result | `query`, `max_results`, `time_range` (day/week/month/year), `language` |
| `fetch` | Read one page or PDF as Markdown | `url`, `max_chars`, `offset`, `include_links` |
| `crawl` | Breadth-first crawl of a site, local fetchers only | `url`, `max_pages` (≤60), `max_depth`, `same_domain_only`, `include_pattern`, `exclude_pattern` |
| `map` | List a site's URLs from sitemaps and page links | `url`, `search`, `limit` |

`crawl` and `map` never call paid APIs because paid crawls bill per page. Pages that fail inside a crawl are marked as failed, and the agent can retry them one by one with `fetch`, which does have the paid fallback.

Responses contain only what the agent works with. `search` and `map` return short JSON. `fetch` and `crawl` return the page as plain Markdown, so line breaks and quotes are not escaped and do not waste tokens:

```text
Title: mcp-omnisearch - npm
URL: https://www.npmjs.com/package/mcp-omnisearch

# mcp-omnisearch
...

[Characters 0-20000 of 48210. More text remains: call fetch with the same url and offset=20000.]
```

When nothing passes the quality check, the best available result comes back with a warning. When every provider fails, the response is an error instead.

### Advanced mode

Set `WEB_ROUTER_ADVANCED=1` in `.env` and restart your MCP client. This adds:

- `skip_local`, `allow_paid` and `provider` parameters on `search` and `fetch`, so the agent can skip the free engines, forbid paid ones or force one provider
- the full diagnostics in every response (`provider`, `paid`, `cached`, HTTP `status` and the `attempts` chain)
- a `status` tool with the health of Docker and the local services, configured keys, provider pauses and usage in the last 24 h. Its `heal` parameter restarts the local stack and `reset_cooldowns` lifts provider pauses.

In advanced mode `fetch` and `crawl` return JSON with all fields. An advanced `fetch` response looks like this:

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

Paid providers without an API key are left out of the chain and do not show up in `attempts`.

Advanced mode needs a few extra lines in `AGENTS.md`, `CLAUDE.md` or your system prompt, next to the skill:

```markdown
If web_router results exist but do not answer the question, reformulate the query and search again
before using skip_local=true. Pass provider=... only when a specific engine is clearly needed.
If a web_router call fails, call status (heal=true when a local service is down) and retry once.
After a paid account is topped up, call status with reset_cooldowns=true.
```

## How the quality checks work

The checks run inside web-router on every call, so the agent never has to judge a result or pick a provider itself.

**Search** results fail when there are none, when there are fewer than three, or when less than 30% of them mention any (stemmed) query word. The stemming is crude but works for English, Russian and Ukrainian.

**Pages** fail on:

- HTTP status ≥ 400
- Cloudflare, CAPTCHA or "verify you are human" markers in a short page, or a block-page title
- an anti-bot error from the fetcher
- fewer than 200 characters of text
- pages that are more than 60% Markdown links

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
| out of credits (402, quota) | 1 h |
| rate limited (429) | 10 min |
| server error (5xx) | 3 min |
| network error | 2 min |

After a top-up the provider is tried again within an hour. In advanced mode you can lift the pause right away with `status` and `reset_cooldowns=true`.

## Configuration

All settings live in `.env` (see [`.env.example`](.env.example)).

| Variable | Default | Meaning |
| --- | --- | --- |
| `SEARXNG_SECRET`, `CRAWL4AI_API_TOKEN` | generated by `web-router-init` | secrets for the local containers |
| `FIRECRAWL_API_KEY`, `PARALLEL_API_KEY`, `EXA_API_KEY`, `TAVILY_API_KEY` | empty | a provider without a key is skipped |
| `WEB_ROUTER_PAID_SEARCH_ORDER` | `parallel,exa,tavily,firecrawl` | order of paid search fallbacks |
| `WEB_ROUTER_PAID_FETCH_ORDER` | `firecrawl,parallel,exa,tavily` | order of paid fetch fallbacks |
| `WEB_ROUTER_PAID_ENABLED` | `1` | `0` forbids every paid call |
| `WEB_ROUTER_ADVANCED` | `0` | `1` turns on [advanced mode](#advanced-mode) |
| `SEARXNG_URL` / `CRAWL4AI_URL` | `http://127.0.0.1:18080` / `http://127.0.0.1:11235` | point to existing instances instead of the bundled ones |
| `WEB_ROUTER_DATA_DIR` | `./data` | cache (SQLite), usage log, watchdog log |
| `WEB_ROUTER_HEAL_WAIT_SECONDS` | `150` | how long a self-heal may wait for Docker |
| `WEB_ROUTER_HEAL_ENABLED` | `1` | set to `0` to never start Docker or the containers, useful on machines without the local stack |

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

Code map: `router.py` holds the chains, cache and cooldowns, `providers.py` the HTTP clients, `quality.py` the checks, `stack.py` the Docker self-healing, `server.py` the MCP tool definitions and `present.py` the compact responses of the default mode.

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

