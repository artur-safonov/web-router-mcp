"""Create .env from .env.example and fill the local service secrets with random values."""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

from .config import ROOT

GENERATED = ("SEARXNG_SECRET", "CRAWL4AI_API_TOKEN")


def init_env(root: Path = ROOT) -> list[str]:
    """Return the names of the variables that were filled. Existing values are never overwritten."""
    env = root / ".env"
    source = env if env.exists() else root / ".env.example"
    lines = source.read_text(encoding="utf-8").splitlines()
    filled: list[str] = []
    out: list[str] = []
    for line in lines:
        key, sep, value = line.partition("=")
        name = key.strip()
        if sep and name in GENERATED and not value.strip():
            line = f"{name}={secrets.token_hex(32)}"
            filled.append(name)
        out.append(line)
    present = {line.partition("=")[0].strip() for line in out}
    for name in GENERATED:
        if name not in present:
            out.append(f"{name}={secrets.token_hex(32)}")
            filled.append(name)
    env.write_text("\n".join(out) + "\n", encoding="utf-8")
    return filled


def main() -> int:
    filled = init_env()
    target = ROOT / ".env"
    print(f"{target}: generated {', '.join(filled)}" if filled else f"{target}: secrets already set, nothing changed")
    print("Add API keys for the paid fallbacks you want to use (optional), then run: docker compose -f docker/docker-compose.yml --env-file .env up -d")
    return 0


if __name__ == "__main__":
    sys.exit(main())
