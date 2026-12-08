"""Page fingerprints: the SEO-relevant parts of a page, with the site's own address replaced by {BASE}.

Replacing the host makes a staging copy on another domain directly comparable with production.
"""
from __future__ import annotations

import json
import re
import urllib.parse

from bs4 import BeautifulSoup

BASE = "{BASE}"

# Field order is also the order of findings in reports.
FIELDS = ["status", "location", "title", "description", "canonical", "robots", "x_robots", "hreflang", "og",
          "headings", "jsonld", "links_int", "links_ext", "images", "forms", "text"]

_IMAGE_SIZE_SUFFIX = re.compile(r"-\d+x\d+(?=\.\w+$)")  # CMS thumbnail variants: photo-300x200.jpg
_WS = re.compile(r"\s+")


def origin(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def host_variants(base: str) -> list[str]:
    """Every spelling of the site address to replace with {BASE}: http/https/protocol-relative, www or not,
    and JSON-escaped slashes."""
    netloc = urllib.parse.urlsplit(base).netloc
    bare = netloc[4:] if netloc.startswith("www.") else netloc
    out = set()
    for n in {netloc, bare, "www." + bare}:
        for scheme in ("https://", "http://", "//"):
            out.add(scheme + n)
            out.add((scheme + n).replace("/", "\\/"))
    return sorted(out, key=len, reverse=True)


def norm_url(url: str | None, base: str) -> str:
    """Absolute URL on this site -> {BASE}/path; other sites unchanged. Fragments are dropped."""
    url = (url or "").strip()
    if not url or url.startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
        return url
    url = urllib.parse.urljoin(base + "/", url).split("#")[0]
    for v in host_variants(base):
        if url.startswith(v):
            rest = url[len(v):]
            if not rest or rest[0] in "/?":
                return BASE + (rest or "/")
    return url


def clean(s: str | None) -> str:
    return _WS.sub(" ", s or "").strip()


def _jsonld_types(raw: str) -> set[str]:
    """@type values from a JSON-LD block; falls back to a regex when the JSON is invalid."""
    try:
        data = json.loads(raw)
    except ValueError:
        return {"INVALID_JSON"} | set(re.findall(r'"@type"\s*:\s*"([^"]+)"', raw))
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            t = node.get("@type")
            if isinstance(t, str):
                found.add(t)
            elif isinstance(t, list):
                found.update(x for x in t if isinstance(x, str))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return found


def fingerprint(status: int, headers: dict, html: str, base: str) -> dict:
    """Fingerprint of one response. Non-200 or non-HTML responses keep only status and redirect target."""
    fp: dict = {"status": status, "location": None}
    if headers.get("location"):
        fp["location"] = norm_url(headers["location"], base)
    fp["x_robots"] = clean(headers.get("x-robots-tag")) or None
    if status != 200 or "html" not in (headers.get("content-type") or "text/html"):
        return fp
    soup = BeautifulSoup(html, "lxml")

    def meta(**attrs):
        tag = soup.find("meta", attrs=attrs)
        return clean(tag.get("content")) if tag else None

    def link_href(rel):
        tag = soup.find("link", rel=rel)
        return norm_url(tag.get("href"), base) if tag else None

    fp["title"] = clean(soup.title.get_text()) if soup.title else None
    fp["description"] = meta(name="description")
    fp["canonical"] = link_href("canonical")
    fp["robots"] = meta(name="robots")
    fp["hreflang"] = sorted(f"{t.get('hreflang')} {norm_url(t.get('href'), base)}"
                            for t in soup.find_all("link", rel="alternate", hreflang=True))
    og = {k: meta(property=f"og:{k}") for k in ("title", "description", "url", "image")}
    fp["og"] = {k: (norm_url(v, base) if k in ("url", "image") and v else v) for k, v in og.items()}
    types: set[str] = set()
    for s in soup.find_all("script", type="application/ld+json"):
        types |= _jsonld_types(s.string or s.get_text() or "")
    fp["jsonld"] = sorted(types)

    body = soup.body or soup
    for t in body(["script", "style", "noscript", "template", "svg"]):
        t.decompose()
    fp["headings"] = [f"{t.name}: {clean(t.get_text(' '))}" for t in body.find_all(["h1", "h2", "h3"])]
    links = [norm_url(a.get("href"), base) for a in body.find_all("a", href=True)]
    fp["links_int"] = sorted({u for u in links if u.startswith(BASE)})
    fp["links_ext"] = sorted({u for u in links if u.startswith("http")})
    images = []
    for img in body.find_all("img"):
        src = img.get("data-src") or img.get("src") or ""
        src = _IMAGE_SIZE_SUFFIX.sub("", norm_url(src, base).split("?")[0])
        images.append(f"{src} | alt={clean(img.get('alt'))}")
    fp["images"] = sorted(images)
    fp["forms"] = sorted(f"{(f.get('method') or 'get').lower()} {norm_url(f.get('action') or '', base)} "
                         f"fields={len(f.find_all(['input', 'textarea', 'select']))}" for f in body.find_all("form"))
    text = clean(body.get_text(" "))
    for v in host_variants(base):
        text = text.replace(v, BASE)
    fp["text"] = text
    return fp


def forbidden_hits(html: str, pattern: re.Pattern | None, limit: int = 20) -> list[str]:
    """Matches of a forbidden pattern anywhere in the raw HTML (head, comments, scripts),
    e.g. a staging hostname or leftover placeholder text."""
    if pattern is None or not html:
        return []
    return sorted({clean(m.group(0))[:80] for m in pattern.finditer(html)})[:limit]
