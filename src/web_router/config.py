from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

LOCAL_SEARCH = ("searxng", "ddgs")
LOCAL_FETCH = ("crawl4ai", "http")
PAID = ("parallel", "exa", "tavily", "firecrawl")
KEY_ENV = {
    "parallel": "PARALLEL_API_KEY",
    "exa": "EXA_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "firecrawl": "FIRECRAWL_API_KEY",
}


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _order(name: str, default: str) -> tuple[str, ...]:
    raw = os.environ.get(name) or default
    items = [x.strip().lower() for x in raw.split(",") if x.strip()]
    return tuple(x for x in items if x in PAID)


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off")


@dataclass(frozen=True)
class Settings:
    root: Path
    data_dir: Path
    compose_file: Path
    env_file: Path
    searxng_url: str
    crawl4ai_url: str
    crawl4ai_token: str
    paid_enabled: bool
    paid_search_order: tuple[str, ...]
    paid_fetch_order: tuple[str, ...]
    keys: dict[str, str] = field(default_factory=dict)
    heal_wait_seconds: int = 150
    heal_enabled: bool = True
    advanced: bool = False

    def has_key(self, provider: str) -> bool:
        return bool(self.keys.get(provider))


def load_settings() -> Settings:
    env_file = ROOT / ".env"
    load_dotenv(env_file)
    data_dir = Path(os.environ.get("WEB_ROUTER_DATA_DIR") or ROOT / "data")
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        root=ROOT,
        data_dir=data_dir,
        compose_file=ROOT / "docker" / "docker-compose.yml",
        env_file=env_file,
        searxng_url=(os.environ.get("SEARXNG_URL") or "http://127.0.0.1:18080").rstrip("/"),
        crawl4ai_url=(os.environ.get("CRAWL4AI_URL") or "http://127.0.0.1:11235").rstrip("/"),
        crawl4ai_token=os.environ.get("CRAWL4AI_API_TOKEN", ""),
        paid_enabled=_flag("WEB_ROUTER_PAID_ENABLED", True),
        paid_search_order=_order("WEB_ROUTER_PAID_SEARCH_ORDER", "parallel,exa,tavily,firecrawl"),
        paid_fetch_order=_order("WEB_ROUTER_PAID_FETCH_ORDER", "firecrawl,parallel,exa,tavily"),
        keys={p: os.environ.get(env, "").strip() for p, env in KEY_ENV.items()},
        heal_wait_seconds=int(os.environ.get("WEB_ROUTER_HEAL_WAIT_SECONDS") or 150),
        heal_enabled=_flag("WEB_ROUTER_HEAL_ENABLED", True),
        advanced=_flag("WEB_ROUTER_ADVANCED", False),
    )

