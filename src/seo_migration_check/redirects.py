"""Redirect checks: every old URL should reach the expected new URL in one permanent hop and return 200."""
from __future__ import annotations

import concurrent.futures as cf
import urllib.parse
from dataclasses import asdict, dataclass, field

from .fetch import Fetcher
from .page import origin

PERMANENT = {301, 308}
TEMPORARY = {302, 303, 307}

# verdict -> severity
VERDICTS = {
    "ok": None,
    "chain": "warning",          # right target, more than one hop
    "temporary": "warning",      # right target, but 302/307 instead of 301/308
    "wrong_target": "critical",  # ends somewhere else
    "not_redirected": "critical",  # old URL answers 200 itself although the map says it moved
    "broken": "critical",        # ends in 4xx/5xx
    "loop": "critical",
    "too_many_hops": "critical",
    "error": "critical",
}


@dataclass
class RedirectResult:
    old_url: str
    expected: str
    verdict: str
    severity: str | None
    message: str
    hops: list = field(default_factory=list)  # [[status, url], ...] including the final response

    def as_dict(self) -> dict:
        return asdict(self)


def absolute(url: str, base: str) -> str:
    url = url.strip()
    if url.startswith(("http://", "https://")):
        return url
    if url.startswith("//"):
        return urllib.parse.urlsplit(base).scheme + ":" + url
    return origin(base) + (url if url.startswith("/") else "/" + url)


def same_url(a: str, b: str) -> bool:
    pa, pb = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
    return ((pa.scheme, pa.netloc.lower(), pa.path or "/", pa.query)
            == (pb.scheme, pb.netloc.lower(), pb.path or "/", pb.query))


def follow(fetcher: Fetcher, url: str, max_hops: int = 10) -> tuple[list, str | None]:
    """Follow redirects by hand. Returns hops [[status, url], ...] and an error kind (loop/too_many_hops) or None."""
    hops: list = []
    seen: set[str] = set()
    current = url
    for _ in range(max_hops + 1):
        if current in seen:
            return hops, "loop"
        seen.add(current)
        r = fetcher.get(current)
        hops.append([r.status, current])
        loc = r.headers.get("location")
        if r.status in PERMANENT | TEMPORARY and loc:
            current = urllib.parse.urljoin(current, loc)
            continue
        return hops, None
    return hops, "too_many_hops"


def check_one(fetcher: Fetcher, old_url: str, expected: str, max_hops: int = 10) -> RedirectResult:
    try:
        hops, problem = follow(fetcher, old_url, max_hops)
    except Exception as e:
        return RedirectResult(old_url, expected, "error", VERDICTS["error"], f"{type(e).__name__}: {e}")
    if problem:
        return RedirectResult(old_url, expected, problem, VERDICTS[problem],
                              f"{problem.replace('_', ' ')} after {len(hops)} requests", hops)
    final_status, final_url = hops[-1]
    redirects = hops[:-1]
    if not redirects:
        if same_url(old_url, expected):
            if final_status == 200:
                return RedirectResult(old_url, expected, "ok", None, "unchanged URL returns 200", hops)
            return RedirectResult(old_url, expected, "broken", "critical",
                                  f"unchanged URL returns {final_status}", hops)
        if final_status == 200:
            return RedirectResult(old_url, expected, "not_redirected", "critical",
                                  "old URL returns 200 instead of redirecting", hops)
        return RedirectResult(old_url, expected, "broken", "critical",
                              f"old URL returns {final_status} with no redirect", hops)
    if not same_url(final_url, expected):
        return RedirectResult(old_url, expected, "wrong_target", "critical",
                              f"redirects to {final_url} ({final_status}), expected {expected}", hops)
    if final_status != 200:
        return RedirectResult(old_url, expected, "broken", "critical",
                              f"reaches the right URL but it returns {final_status}", hops)
    if len(redirects) > 1:
        return RedirectResult(old_url, expected, "chain", "warning",
                              f"{len(redirects)} hops: " + " -> ".join(str(s) for s, _ in redirects), hops)
    if redirects[0][0] not in PERMANENT:
        return RedirectResult(old_url, expected, "temporary", "warning",
                              f"temporary redirect ({redirects[0][0]}) instead of 301/308", hops)
    return RedirectResult(old_url, expected, "ok", None, f"{redirects[0][0]} -> 200", hops)


def check(pairs: list[tuple[str, str]], old_base: str, new_base: str | None = None,
          fetcher: Fetcher | None = None, workers: int = 4, max_hops: int = 10) -> list[RedirectResult]:
    """Check every (old, new) pair. Relative old URLs are requested on `old_base` (the live domain);
    relative new URLs are expected on `new_base` (defaults to `old_base`)."""
    fetcher = fetcher or Fetcher()
    new_base = new_base or old_base
    jobs = [(absolute(o, old_base), absolute(n, new_base)) for o, n in pairs]
    with cf.ThreadPoolExecutor(max(1, workers)) as ex:
        return list(ex.map(lambda j: check_one(fetcher, j[0], j[1], max_hops), jobs))
