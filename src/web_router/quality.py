from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

STOPWORDS = {
    "the", "and", "for", "with", "what", "how", "why", "who", "are", "is", "was", "from", "that", "this",
    "about", "into", "best", "vs", "versus", "does", "can", "you", "your", "use", "using",
    "как", "что", "это", "для", "или", "при", "под", "над", "без", "есть", "так", "где", "когда",
    "чем", "его", "она", "они", "все", "the", "які", "або", "для", "що", "це", "як",
}
TOKEN_RE = re.compile(r"\w[\w\-.]*", re.UNICODE)
LINK_RE = re.compile(r"\[[^\]]*\]\([^)]*\)")

BLOCK_MARKERS = (
    "just a moment...",
    "checking your browser",
    "cf-browser-verification",
    "attention required! | cloudflare",
    "enable javascript and cookies to continue",
    "verify you are human",
    "are you a robot",
    "unusual traffic from your computer",
    "access denied",
    "request blocked",
    "ddos protection by",
    "please complete the security check",
    "captcha",
    "403 forbidden",
    "you have been blocked",
    "pardon our interruption",
    "performing security verification",
    "security service to protect against malicious bots",
    "checking if the site connection is secure",
    "enable javascript to continue",
    "please enable js and disable any ad blocker",
    "one more step",
    "press & hold to confirm you are a human",
)
TITLE_MARKERS = (
    "just a moment",
    "attention required",
    "access denied",
    "security check",
    "robot check",
    "captcha",
    "are you a robot",
    "verifying you are human",
)


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str

    @staticmethod
    def good(reason: str = "ok") -> "Verdict":
        return Verdict(True, reason)

    @staticmethod
    def bad(reason: str) -> "Verdict":
        return Verdict(False, reason)


def query_tokens(query: str) -> list[str]:
    tokens = []
    for raw in TOKEN_RE.findall(query.lower()):
        tok = raw.strip("-.")
        if len(tok) >= 3 and tok not in STOPWORDS and not tok.startswith(("site:", "http")):
            tokens.append(tok)
    return tokens


def _stem(token: str) -> str:
    if len(token) <= 5:
        return token
    return token[: max(5, int(len(token) * 0.7))]


def search_verdict(query: str, results: list[dict[str, Any]], wanted: int) -> Verdict:
    if not results:
        return Verdict.bad("no_results")
    need = max(1, min(3, wanted))
    if len(results) < need:
        return Verdict.bad(f"too_few_results:{len(results)}")
    stems = [_stem(t) for t in query_tokens(query)]
    if stems:
        hits = 0
        for r in results:
            hay = " ".join(str(r.get(k) or "") for k in ("title", "snippet", "url")).lower()
            if any(s in hay for s in stems):
                hits += 1
        relevance = hits / len(results)
        if relevance < 0.3:
            return Verdict.bad(f"low_relevance:{relevance:.2f}")
    return Verdict.good()


def page_verdict(
    content: str | None,
    status: int | None = None,
    min_chars: int = 200,
    title: str | None = None,
    error: str | None = None,
) -> Verdict:
    if status is not None and status >= 400:
        return Verdict.bad(f"http_{status}")
    text = (content or "").strip()
    if error and len(text) < min_chars:
        low_err = error.lower()
        if "anti-bot" in low_err or "blocked" in low_err or "captcha" in low_err:
            return Verdict.bad("blocked:fetcher_detected")
        return Verdict.bad(f"error:{error[:80]}")
    if not text:
        return Verdict.bad("empty")
    low_title = (title or "").strip().lower()
    if low_title and len(text) < 6000 and any(m in low_title for m in TITLE_MARKERS):
        return Verdict.bad(f"blocked:title:{low_title[:40]}")
    if len(text) < 4000:
        head = text[:4000].lower()
        for marker in BLOCK_MARKERS:
            if marker in head:
                return Verdict.bad(f"blocked:{marker}")
    if len(text) < min_chars:
        return Verdict.bad(f"too_short:{len(text)}")
    if len(text) < 5000:
        link_chars = sum(len(m) for m in LINK_RE.findall(text))
        if link_chars / len(text) > 0.6:
            return Verdict.bad("mostly_links")
    return Verdict.good()


def same_site(a: str, b: str) -> bool:
    ha = (urlparse(a).hostname or "").removeprefix("www.")
    hb = (urlparse(b).hostname or "").removeprefix("www.")
    return bool(ha) and ha == hb

