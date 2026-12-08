"""Snapshots: fingerprints of a set of pages, taken from sitemaps and/or an explicit list of paths."""
from __future__ import annotations

import concurrent.futures as cf
import re
import sys
import time
import urllib.parse
from xml.etree import ElementTree

from . import __version__
from .fetch import Fetcher
from .page import BASE, fingerprint, forbidden_hits, norm_url, origin

# A path that must not exist: the site should answer 404, not 200 (soft 404) or a redirect to the home page.
PROBE_404 = "/seo-migration-check-404-probe/"
DEFAULT_PATHS = ["/", PROBE_404]
_SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def sitemap_paths(fetcher: Fetcher, base: str, sitemaps: list[str], warn=print) -> list[str]:
    """Page paths from sitemaps; sitemap indexes are followed. URLs on other hosts are skipped with a warning."""
    root_url = origin(base)
    queue = [s if s.startswith("http") else root_url + "/" + s.lstrip("/") for s in sitemaps]
    seen: set[str] = set()
    paths: list[str] = []
    while queue:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        r = fetcher.get(url)
        if r.status in (301, 302, 307, 308) and r.headers.get("location"):
            queue.append(urllib.parse.urljoin(url, r.headers["location"]))  # e.g. /sitemap.xml -> /sitemap_index.xml
            continue
        if r.status != 200:
            warn(f"warning: sitemap {url} returned HTTP {r.status}")
            continue
        try:
            root = ElementTree.fromstring(r.body.strip().encode())
        except ElementTree.ParseError as e:
            warn(f"warning: sitemap {url} is not valid XML ({e})")
            continue
        is_index = root.tag == _SITEMAP_NS + "sitemapindex"
        for loc in root.iter(_SITEMAP_NS + "loc"):
            u = norm_url(loc.text, root_url)
            if is_index:
                queue.append(u.replace(BASE, root_url, 1) if u.startswith(BASE) else u)
            elif u.startswith(BASE):
                paths.append(u[len(BASE):] or "/")
            else:
                warn(f"warning: sitemap {url} lists a URL on another host: {u}")
    return paths


def take(base: str, *, sitemaps: list[str] | None = None, paths: list[str] | None = None,
         fetcher: Fetcher | None = None, workers: int = 4, forbid: re.Pattern | None = None,
         warn=None) -> dict:
    """Fingerprint every page of `base` listed in `sitemaps` plus `paths` (plus the home page and a 404 probe)."""
    warn = warn or (lambda m: print(m, file=sys.stderr))
    fetcher = fetcher or Fetcher()
    root_url = origin(base)
    found = sitemap_paths(fetcher, base, sitemaps or [], warn) if sitemaps else []
    todo = list(dict.fromkeys([p if p.startswith("/") else "/" + p for p in (paths or [])] + found + DEFAULT_PATHS))

    def one(path: str):
        try:
            r = fetcher.get(root_url + path)
            fp = fingerprint(r.status, r.headers, r.body, root_url)
            if forbid is not None:
                fp["forbidden"] = forbidden_hits(r.body, forbid)
            return path, fp
        except Exception as e:  # network errors are reported per page, not fatal
            return path, {"status": None, "error": f"{type(e).__name__}: {e}"}

    with cf.ThreadPoolExecutor(max(1, workers)) as ex:
        pages = dict(ex.map(one, todo))
    return {
        "tool": f"seo-migration-check {__version__}",
        "base": root_url,
        "taken_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "sitemaps": sitemaps or [],
        "pages": dict(sorted(pages.items())),
    }
