"""Comparison of two snapshots, page by page and field by field."""
from __future__ import annotations

import difflib
import json
from dataclasses import asdict, dataclass

from .page import FIELDS
from .snapshot import PROBE_404
from .urlmap import rewrite

SEVERITIES = ["critical", "warning", "info"]

# List fields stored sorted; they are re-sorted after old URLs are rewritten through the redirect map.
SORTED_FIELDS = {"hreflang", "jsonld", "links_int", "links_ext", "images", "forms"}

# What a change in each field usually means for search traffic.
FIELD_SEVERITY = {
    "status": "critical", "location": "critical", "title": "critical", "canonical": "critical",
    "robots": "critical", "x_robots": "critical", "hreflang": "critical",
    "description": "warning", "og": "warning", "headings": "warning", "jsonld": "warning",
    "links_int": "warning", "forms": "warning",
    "links_ext": "info", "images": "info", "text": "info",
}

FIELD_LABEL = {
    "status": "HTTP status", "location": "Redirect target", "title": "Title", "description": "Meta description",
    "canonical": "Canonical", "robots": "Meta robots", "x_robots": "X-Robots-Tag", "hreflang": "Hreflang",
    "og": "Open Graph", "headings": "Headings H1-H3", "jsonld": "Structured data types",
    "links_int": "Internal links", "links_ext": "External links", "images": "Images", "forms": "Forms",
    "text": "Visible text",
}


@dataclass
class Finding:
    old_path: str
    new_path: str
    field: str
    severity: str
    message: str

    def as_dict(self) -> dict:
        return asdict(self)


def _short(value, limit: int = 240) -> str:
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit] + "..."


def _field_finding(old_path: str, new_path: str, field: str, a, b) -> Finding:
    severity = FIELD_SEVERITY[field]
    label = FIELD_LABEL[field]
    if field == "status":
        if a == 200 and b != 200:
            msg = f"page returned 200 before, now returns {b}"
        else:
            msg = f"status changed: {a} -> {b}"
            severity = "warning"
    elif field == "text" and a and b:
        wa, wb = a.split(" "), b.split(" ")
        changed = [x for x in difflib.unified_diff(wa, wb, lineterm="", n=0)
                   if x[:1] in "+-" and x[:3] not in ("+++", "---")]
        msg = f"{label}: {len(wa)} -> {len(wb)} words; changed: {_short(' '.join(changed[:30]))}"
    elif isinstance(a, list) and isinstance(b, list):
        removed, added = sorted(set(a) - set(b)), sorted(set(b) - set(a))
        if not removed and not added:
            msg = f"{label}: same items, different order"
            severity = "info"
        else:
            parts = []
            if removed:
                parts.append(f"removed {_short(removed)}")
            if added:
                parts.append(f"added {_short(added)}")
            msg = f"{label}: " + "; ".join(parts)
    else:
        msg = f"{label}: {_short(a)} -> {_short(b)}"
    if field == "robots" and b and "noindex" in str(b).lower() and "noindex" not in str(a or "").lower():
        msg = f"page became noindex ({_short(b)})"
    return Finding(old_path, new_path, field, severity, msg)


def compare(old: dict, new: dict, path_map: dict[str, str] | None = None,
            ignore: set[str] | None = None) -> list[Finding]:
    """Findings for every old page against its new counterpart (same path, or the mapped path)."""
    path_map = path_map or {}
    ignore = ignore or set()
    out: list[Finding] = []
    old_pages, new_pages = old["pages"], new["pages"]
    for old_path in old_pages:
        new_path = path_map.get(old_path, old_path)
        fa = old_pages[old_path]
        fb = new_pages.get(new_path)
        if fb is None:
            out.append(Finding(old_path, new_path, "status", "critical", "page missing from the new snapshot"))
            continue
        if fa.get("error") or fb.get("error"):
            out.append(Finding(old_path, new_path, "status", "critical",
                               f"request failed: old={fa.get('error') or 'ok'}, new={fb.get('error') or 'ok'}"))
            continue
        if old_path == PROBE_404:
            if fb.get("status") == 200:
                out.append(Finding(old_path, new_path, "status", "critical",
                                   "a non-existent URL returns 200 (soft 404) instead of 404"))
            continue
        if path_map:
            fa = {k: (sorted(v) if k in SORTED_FIELDS and isinstance(v, list) else v)
                  for k, v in rewrite(fa, path_map).items()}
        for field in FIELDS:
            if field in ignore:
                continue
            a, b = fa.get(field), fb.get(field)
            if a == b:
                continue
            out.append(_field_finding(old_path, new_path, field, a, b))
    mapped_targets = set(path_map.values()) | set(old_pages)
    for new_path in new_pages:
        if new_path not in mapped_targets:
            out.append(Finding("", new_path, "status", "info", "page exists only in the new snapshot"))
    return out


def count(findings: list[Finding]) -> dict[str, int]:
    return {s: sum(1 for f in findings if f.severity == s) for s in SEVERITIES}


def group(findings: list[Finding], min_pages: int = 3) -> list[tuple[Finding, list[str]]]:
    """Identical findings on many pages (a site-wide menu, footer or tag) collapse into one row."""
    by_key: dict[tuple, list[Finding]] = {}
    for f in findings:
        by_key.setdefault((f.severity, f.field, f.message), []).append(f)
    rows: list[tuple[Finding, list[str]]] = []
    for items in by_key.values():
        if len(items) >= min_pages:
            rows.append((items[0], [i.old_path or i.new_path for i in items]))
        else:
            rows += [(i, [i.old_path or i.new_path]) for i in items]
    order = {s: n for n, s in enumerate(SEVERITIES)}
    fields = {f: n for n, f in enumerate(FIELDS)}
    rows.sort(key=lambda r: (order[r[0].severity], fields.get(r[0].field, 99), r[1][0]))
    return rows
