from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from . import present
from .config import load_settings
from .router import Router

INSTRUCTIONS = """Web search and page reading.
Typical flow: search, then fetch the best URLs. Long pages and PDFs come in chunks. The end of each chunk says which offset to read next.
Use crawl to read several pages of one site and map to list its URLs.
Free local engines are used first. Paid APIs are called automatically only when the local result fails quality checks.
A warning means the result is weak and nothing better was available. If results do not answer the question,
search again with a reformulated query."""

ADVANCED_INSTRUCTIONS = """Single entry point for web search and page reading.
Every call first uses free local engines (SearXNG metasearch, DuckDuckGo, Crawl4AI headless browser, plain HTTP).
Paid APIs (Parallel, Exa, Tavily, Firecrawl) are called automatically only when the local result fails quality checks
(no results, irrelevant results, blocked page, captcha, empty or JavaScript-only page).
Typical flow: search -> fetch the best URLs. Each response lists the attempts made and which provider served it.
If local results are present but not good enough for the task, first retry search with a reformulated query;
use skip_local=true only after that. Use crawl/map for multi-page site reading (local only).
If a call fails, call status (heal=true when a local service is down) and retry once."""

SETTINGS = load_settings()
ADVANCED = SETTINGS.advanced

mcp = FastMCP("web_router", instructions=ADVANCED_INSTRUCTIONS if ADVANCED else INSTRUCTIONS)
_router: Router | None = None


def get_router() -> Router:
    global _router
    if _router is None:
        _router = Router(SETTINGS)
    return _router


SearchProvider = Literal["auto", "searxng", "ddgs", "parallel", "exa", "tavily", "firecrawl"]
FetchProvider = Literal["auto", "crawl4ai", "http", "firecrawl", "parallel", "exa", "tavily"]

Query = Annotated[str, Field(description="Search query, plain keywords work best")]
MaxResults = Annotated[int, Field(ge=1, le=20, description="Number of results")]
TimeRange = Annotated[Literal["day", "week", "month", "year"] | None, Field(description="Recency filter")]
Language = Annotated[str | None, Field(description="Language code such as en, ru, uk")]
Url = Annotated[str, Field(description="http(s) URL of a page or PDF")]
MaxChars = Annotated[int, Field(ge=500, le=200000, description="Characters of content to return")]
Offset = Annotated[int, Field(ge=0, description="Start offset for reading long pages in chunks")]
IncludeLinks = Annotated[bool, Field(description="Also return links found on the page")]

# Web calls write usage records and can consume credits. When self-healing
# is enabled, recovery may also run docker compose up --remove-orphans.
WEB_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=True,
)
if not SETTINGS.heal_enabled:
    WEB_ANNOTATIONS.destructiveHint = False

# Status can clear cooldowns and repair the configured stack, but cannot
# select arbitrary websites or providers.
STATUS_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)

if ADVANCED:

    @mcp.tool(annotations=WEB_ANNOTATIONS, structured_output=False)
    async def search(
        query: Query,
        max_results: MaxResults = 8,
        time_range: TimeRange = None,
        language: Language = None,
        skip_local: Annotated[bool, Field(description="Skip local engines and go straight to paid APIs")] = False,
        allow_paid: Annotated[bool, Field(description="Allow paid fallbacks")] = True,
        provider: Annotated[SearchProvider, Field(description="Force one provider; auto uses the fallback chain")] = "auto",
    ) -> dict[str, Any]:
        """Search the web. Returns title, url and snippet per result plus the provider chain that was tried."""
        return await get_router().search(query, max_results, time_range, language, skip_local, allow_paid, provider)

    @mcp.tool(annotations=WEB_ANNOTATIONS, structured_output=False)
    async def fetch(
        url: Url,
        max_chars: MaxChars = 20000,
        offset: Offset = 0,
        include_links: IncludeLinks = False,
        skip_local: Annotated[bool, Field(description="Skip local fetchers and use paid APIs")] = False,
        allow_paid: Annotated[bool, Field(description="Allow paid fallbacks")] = True,
        provider: Annotated[FetchProvider, Field(description="Force one provider; auto uses the fallback chain")] = "auto",
    ) -> dict[str, Any]:
        """Read a web page or PDF as Markdown. Long pages are chunked; continue with offset=next_offset."""
        return await get_router().fetch(url, max_chars, offset, include_links, skip_local, allow_paid, provider)

else:

    @mcp.tool(annotations=WEB_ANNOTATIONS, structured_output=False)
    async def search(
        query: Query,
        max_results: MaxResults = 8,
        time_range: TimeRange = None,
        language: Language = None,
    ) -> dict[str, Any]:
        """Search the web. Returns title, url and snippet per result."""
        return present.search(await get_router().search(query, max_results, time_range, language))

    @mcp.tool(annotations=WEB_ANNOTATIONS, structured_output=False)
    async def fetch(
        url: Url,
        max_chars: MaxChars = 20000,
        offset: Offset = 0,
        include_links: IncludeLinks = False,
    ) -> str:
        """Read a web page or PDF as Markdown. Long pages come in chunks; the end of each chunk gives the next offset."""
        return present.fetch(await get_router().fetch(url, max_chars, offset, include_links))


@mcp.tool(annotations=WEB_ANNOTATIONS, structured_output=False)
async def crawl(
    url: Annotated[str, Field(description="Start URL")],
    max_pages: Annotated[int, Field(ge=1, le=60)] = 10,
    max_depth: Annotated[int, Field(ge=0, le=5, description="Link depth from the start page")] = 2,
    same_domain_only: bool = True,
    include_pattern: Annotated[str | None, Field(description="Regex a URL must match to be followed")] = None,
    exclude_pattern: Annotated[str | None, Field(description="Regex for URLs to skip")] = None,
    max_chars_per_page: Annotated[int, Field(ge=200, le=50000)] = 4000,
) -> dict[str, Any] | str:
    """Crawl a site breadth-first and return page contents."""
    out = await get_router().crawl(
        url, max_pages, max_depth, same_domain_only, include_pattern, exclude_pattern, max_chars_per_page
    )
    return out if ADVANCED else present.crawl(out)


@mcp.tool(name="map", annotations=WEB_ANNOTATIONS, structured_output=False)
async def map_site(
    url: Annotated[str, Field(description="Any URL on the site")],
    search: Annotated[str | None, Field(description="Keep only URLs containing this text")] = None,
    limit: Annotated[int, Field(ge=1, le=5000)] = 300,
) -> dict[str, Any]:
    """List URLs of a site from its sitemaps and page links."""
    out = await get_router().map(url, search, limit)
    return out if ADVANCED else present.map_site(out)


if ADVANCED:

    @mcp.tool(annotations=STATUS_ANNOTATIONS, structured_output=False)
    async def status(
        reset_cooldowns: Annotated[bool, Field(description="Clear paid provider cooldowns, for example after a top-up")] = False,
        heal: Annotated[bool, Field(description="Start Docker and the local containers if they are down")] = False,
    ) -> dict[str, Any]:
        """Health of local services, paid provider keys and cooldowns, and usage for the last 24 hours."""
        return await get_router().status(reset_cooldowns, heal)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
