"""Command line interface.

  seo-migration-check snapshot https://example.com -s /sitemap.xml -o before.json
  seo-migration-check compare before.json https://staging.example.com --new-auth user:pass
  seo-migration-check compare before.json https://example.com --map redirects.csv --check-redirects
  seo-migration-check redirects --map redirects.csv --old-base https://example.com

Exit codes: 0 - nothing at or above --fail-on; 1 - findings at or above --fail-on; 2 - usage error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time

from . import __version__, diff, redirects as redir, report, snapshot, urlmap
from .fetch import Fetcher
from .page import FIELDS

FAIL_LEVELS = {"critical": {"critical"}, "warning": {"critical", "warning"},
               "info": {"critical", "warning", "info"}, "never": set()}


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--insecure", action="store_true", help="do not verify TLS certificates (staging)")
    p.add_argument("--workers", type=int, default=4, help="parallel requests (default 4; be gentle)")
    p.add_argument("--timeout", type=float, default=30, help="request timeout, seconds")


def _outputs(p: argparse.ArgumentParser) -> None:
    p.add_argument("--report", metavar="FILE.html", help="write a self-contained HTML report")
    p.add_argument("--markdown", metavar="FILE.md", help="write a Markdown summary (e.g. $GITHUB_STEP_SUMMARY)")
    p.add_argument("--json", metavar="FILE.json", help="write all findings as JSON")
    p.add_argument("--fail-on", choices=list(FAIL_LEVELS), default="warning",
                   help="exit with code 1 when findings of this severity or higher exist (default: warning)")


def _pattern(items: list[str]) -> re.Pattern | None:
    return re.compile("|".join(f"(?:{x})" for x in items), re.I) if items else None


def _paths_file(path: str | None) -> list[str]:
    if not path:
        return []
    with open(path, encoding="utf-8") as f:
        return [urlmap.to_path(line) for line in f if line.strip() and not line.startswith("#")]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="seo-migration-check", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("snapshot", help="fingerprint the pages of a site and save them to a JSON file")
    s.add_argument("base", help="site address, e.g. https://example.com")
    s.add_argument("-o", "--out", required=True, help="output JSON file")
    s.add_argument("-s", "--sitemap", action="append", default=[], help="sitemap path or URL (repeatable)")
    s.add_argument("-p", "--path", action="append", default=[], help="extra page path (repeatable)")
    s.add_argument("--paths-file", help="file with one path or URL per line")
    s.add_argument("--auth", help="user:password for HTTP Basic auth")
    s.add_argument("--forbid", action="append", default=[],
                   help="regex that must not appear in the raw HTML, e.g. a staging hostname (repeatable)")
    _common(s)

    c = sub.add_parser("compare", help="compare two snapshots or live sites, page by page")
    c.add_argument("old", help="snapshot file or site address (before)")
    c.add_argument("new", help="snapshot file or site address (after / staging)")
    c.add_argument("-s", "--sitemap", action="append", default=[],
                   help="sitemap for a live OLD side (the new side is checked on the same pages)")
    c.add_argument("-p", "--path", action="append", default=[], help="extra page path (repeatable)")
    c.add_argument("--paths-file", help="file with one path or URL per line")
    c.add_argument("--map", help="CSV of old_url,new_url pairs for pages whose address changes")
    c.add_argument("--check-redirects", action="store_true",
                   help="also request every mapped old URL on --redirect-base and check its redirect")
    c.add_argument("--redirect-base", help="where old URLs are requested (default: the new site address)")
    c.add_argument("--old-auth", help="user:password for the old side")
    c.add_argument("--new-auth", help="user:password for the new side (password-protected staging)")
    c.add_argument("--ignore", default="", help=f"comma-separated fields to skip: {','.join(FIELDS)}")
    c.add_argument("--forbid", action="append", default=[],
                   help="regex that must not appear in the new side's raw HTML (repeatable)")
    _common(c)
    _outputs(c)

    r = sub.add_parser("redirects", help="check that old URLs redirect to the right new URLs")
    r.add_argument("--map", required=True, help="CSV of old_url,new_url pairs")
    r.add_argument("--old-base", required=True, help="site where old URLs are requested (usually the live site)")
    r.add_argument("--new-base", help="site of relative new URLs (default: --old-base)")
    r.add_argument("--auth", help="user:password for HTTP Basic auth")
    r.add_argument("--max-hops", type=int, default=10)
    _common(r)
    _outputs(r)
    return p


def _is_url(s: str) -> bool:
    return s.startswith(("http://", "https://"))


def _load_side(src: str, *, auth, args, sitemaps, paths, forbid=None) -> dict:
    if _is_url(src):
        fetcher = Fetcher(auth=auth, insecure=args.insecure, timeout=args.timeout)
        return snapshot.take(src, sitemaps=sitemaps, paths=paths, fetcher=fetcher, workers=args.workers,
                             forbid=forbid)
    with open(src, encoding="utf-8") as f:
        return json.load(f)


def _write_outputs(args, meta, findings, redirect_results) -> None:
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(report.html_report(meta, findings, redirect_results))
    if args.markdown:
        with open(args.markdown, "a", encoding="utf-8") as f:
            f.write(report.markdown(meta, findings, redirect_results) + "\n")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(report.to_json(meta, findings, redirect_results))


def _exit_code(fail_on: str, findings, redirect_results) -> int:
    levels = FAIL_LEVELS[fail_on]
    severities = [f.severity for f in findings or []] + [r.severity for r in redirect_results or [] if r.severity]
    return 1 if any(s in levels for s in severities) else 0


def cmd_snapshot(args) -> int:
    fetcher = Fetcher(auth=args.auth, insecure=args.insecure, timeout=args.timeout)
    snap = snapshot.take(args.base, sitemaps=args.sitemap, paths=args.path + _paths_file(args.paths_file),
                         fetcher=fetcher, workers=args.workers, forbid=_pattern(args.forbid))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    errors = sum(1 for v in snap["pages"].values() if v.get("error"))
    print(f"{len(snap['pages'])} pages -> {args.out}" + (f" ({errors} request errors)" if errors else ""))
    flagged = {p: v["forbidden"] for p, v in snap["pages"].items() if v.get("forbidden")}
    for path, hits in flagged.items():
        print(f"  forbidden text on {path}: {hits[:5]}")
    return 1 if errors or flagged else 0


def cmd_compare(args) -> int:
    ignore = {x.strip() for x in args.ignore.split(",") if x.strip()}
    unknown = ignore - set(FIELDS)
    if unknown:
        print(f"error: unknown --ignore fields: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    pairs = urlmap.load(args.map) if args.map else []
    mapping = urlmap.path_map(pairs)
    extra = args.path + _paths_file(args.paths_file) + [urlmap.to_path(o) for o, _ in pairs]
    old = _load_side(args.old, auth=args.old_auth, args=args, sitemaps=args.sitemap, paths=extra)
    new_paths = [mapping.get(p, p) for p in old["pages"]]
    new = _load_side(args.new, auth=args.new_auth, args=args, sitemaps=[], paths=new_paths,
                     forbid=_pattern(args.forbid))
    findings = diff.compare(old, new, mapping, ignore)
    for path, fp in new["pages"].items():
        if fp.get("forbidden"):
            findings.append(diff.Finding("", path, "text", "critical", f"forbidden text found: {fp['forbidden'][:5]}"))

    redirect_results = None
    if args.check_redirects:
        if not pairs:
            print("error: --check-redirects needs --map", file=sys.stderr)
            return 2
        base = args.redirect_base or (args.new if _is_url(args.new) else None)
        if not base:
            print("error: --check-redirects needs --redirect-base when NEW is a snapshot file", file=sys.stderr)
            return 2
        fetcher = Fetcher(auth=args.new_auth, insecure=args.insecure, timeout=args.timeout)
        redirect_results = redir.check(pairs, base, new.get("base") or base, fetcher, args.workers)

    meta = {"old": f"{old['base']} ({old.get('taken_at', '')})", "new": f"{new['base']} ({new.get('taken_at', '')})",
            "pages": len(old["pages"]), "generated": time.strftime("%Y-%m-%d %H:%M")}
    print(report.text(meta, findings, redirect_results))
    _write_outputs(args, meta, findings, redirect_results)
    return _exit_code(args.fail_on, findings, redirect_results)


def cmd_redirects(args) -> int:
    pairs = urlmap.load(args.map)
    fetcher = Fetcher(auth=args.auth, insecure=args.insecure, timeout=args.timeout)
    results = redir.check(pairs, args.old_base, args.new_base, fetcher, args.workers, args.max_hops)
    meta = {"old": args.old_base, "new": args.new_base or args.old_base, "generated": time.strftime("%Y-%m-%d %H:%M")}
    print(report.text(meta, None, results))
    _write_outputs(args, meta, None, results)
    return _exit_code(args.fail_on, None, results)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return {"snapshot": cmd_snapshot, "compare": cmd_compare, "redirects": cmd_redirects}[args.cmd](args)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
