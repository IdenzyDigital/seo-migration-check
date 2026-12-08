"""Redirect maps: a CSV of old URL -> new URL pairs (absolute URLs or paths)."""
from __future__ import annotations

import csv
import urllib.parse

from .page import BASE


def to_path(url: str) -> str:
    """'https://example.com/a/?q=1' -> '/a/?q=1'; '/a/' stays; 'a/' -> '/a/'."""
    url = url.strip()
    if url.startswith(("http://", "https://", "//")):
        p = urllib.parse.urlsplit(url)
        return (p.path or "/") + (f"?{p.query}" if p.query else "")
    return url if url.startswith("/") else "/" + url


def load(path: str) -> list[tuple[str, str]]:
    """Read `old,new` rows. A header row, blank lines and lines starting with # are skipped."""
    pairs: list[tuple[str, str]] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            cells = [c.strip() for c in row]
            if not cells or not cells[0] or cells[0].startswith("#"):
                continue
            if len(cells) < 2 or not cells[1]:
                raise ValueError(f"{path}: row without a new URL: {row}")
            if not pairs and not cells[0].startswith(("/", "http", "//")):
                continue  # header
            pairs.append((cells[0], cells[1]))
    return pairs


def path_map(pairs: list[tuple[str, str]]) -> dict[str, str]:
    return {to_path(old): to_path(new) for old, new in pairs}


def rewrite(value, mapping: dict[str, str]):
    """Rewrite {BASE}/old references inside a fingerprint value to {BASE}/new, so that a correctly migrated
    canonical or internal link is not reported as a change."""
    if not mapping:
        return value
    if isinstance(value, str):
        if value.startswith(BASE):
            return BASE + mapping.get(value[len(BASE):], value[len(BASE):])
        if " " + BASE in value:  # hreflang entries: "en {BASE}/path"
            head, _, url = value.rpartition(" ")
            return f"{head} {rewrite(url, mapping)}"
        return value
    if isinstance(value, list):
        return [rewrite(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: rewrite(v, mapping) for k, v in value.items()}
    return value
