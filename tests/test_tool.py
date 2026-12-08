"""Tests run against two local fixture sites; no internet access needed.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

import fixture_sites  # noqa: E402
from seo_migration_check import cli, diff, redirects, snapshot, urlmap  # noqa: E402
from seo_migration_check.fetch import Fetcher  # noqa: E402
from seo_migration_check.page import BASE, fingerprint, norm_url  # noqa: E402


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


class PageTests(unittest.TestCase):
    def test_norm_url_replaces_own_host_only(self):
        base = "https://example.com"
        self.assertEqual(norm_url("https://www.example.com/a/#x", base), BASE + "/a/")
        self.assertEqual(norm_url("/b/", base), BASE + "/b/")
        self.assertEqual(norm_url("https://example.com.evil.net/", base), "https://example.com.evil.net/")
        self.assertEqual(norm_url("https://other.org/x", base), "https://other.org/x")

    def test_fingerprint_fields(self):
        html = fixture_sites.page("T", "H", "Body", desc="D", canonical="https://example.com/p/",
                                  robots="noindex", jsonld=[fixture_sites.PRODUCT_LD],
                                  links=[("/p/", "P"), ("https://other.org/", "O")])
        fp = fingerprint(200, {"content-type": "text/html"}, html, "https://example.com")
        self.assertEqual(fp["title"], "T")
        self.assertEqual(fp["canonical"], BASE + "/p/")
        self.assertEqual(fp["robots"], "noindex")
        self.assertEqual(fp["jsonld"], ["Offer", "Product"])
        self.assertEqual(fp["links_int"], [BASE + "/p/"])
        self.assertEqual(fp["links_ext"], ["https://other.org/"])

    def test_invalid_jsonld_is_flagged(self):
        html = fixture_sites.page("T", "H", "B", jsonld=['{"@type": "Product",}'])
        fp = fingerprint(200, {}, html, "https://example.com")
        self.assertIn("INVALID_JSON", fp["jsonld"])


class UrlMapTests(unittest.TestCase):
    def test_load_skips_header_and_comments(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
            f.write("old,new\n# comment\nhttps://example.com/a/,/b/\n\n/c/,https://example.com/d/?x=1\n")
        try:
            pairs = urlmap.load(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(urlmap.path_map(pairs), {"/a/": "/b/", "/c/": "/d/?x=1"})

    def test_rewrite_mapped_references(self):
        m = {"/a/": "/b/"}
        self.assertEqual(urlmap.rewrite(BASE + "/a/", m), BASE + "/b/")
        self.assertEqual(urlmap.rewrite(["en " + BASE + "/a/"], m), ["en " + BASE + "/b/"])
        self.assertEqual(urlmap.rewrite({"url": BASE + "/x/"}, m), {"url": BASE + "/x/"})


class LiveFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_server, cls.old_base = fixture_sites.serve(fixture_sites.old_site)
        cls.new_server, cls.new_base = fixture_sites.serve(fixture_sites.new_site)
        cls.tmp = tempfile.mkdtemp()
        cls.map_file = os.path.join(cls.tmp, "map.csv")
        with open(cls.map_file, "w") as f:
            f.write(fixture_sites.REDIRECT_MAP)

    @classmethod
    def tearDownClass(cls):
        for server in (cls.old_server, cls.new_server):
            server.shutdown()
            server.server_close()

    def test_snapshot_of_same_site_has_no_findings(self):
        a = snapshot.take(self.old_base, sitemaps=["/sitemap.xml"], workers=2)
        b = snapshot.take(self.old_base, paths=list(a["pages"]), workers=2)
        self.assertEqual(len(a["pages"]), 6)  # 5 sitemap pages + 404 probe
        self.assertEqual(diff.compare(a, b), [])

    def test_compare_finds_planted_problems(self):
        old = snapshot.take(self.old_base, sitemaps=["/sitemap.xml"], workers=2)
        mapping = urlmap.path_map(urlmap.load(self.map_file))
        new = snapshot.take(self.new_base, paths=[mapping.get(p, p) for p in old["pages"]], workers=2)
        found = {(f.old_path, f.field, f.severity) for f in diff.compare(old, new, mapping)}
        expected = {
            ("/", "hreflang", "critical"),
            ("/shop/trail-runner-2/", "title", "critical"),
            ("/shop/trail-runner-2/", "jsonld", "warning"),
            ("/blog/choosing-trail-shoes/", "canonical", "critical"),
            ("/blog/choosing-trail-shoes/", "robots", "critical"),
            ("/about/", "headings", "warning"),
            (snapshot.PROBE_404, "status", "critical"),
        }
        self.assertTrue(expected <= found, f"missing: {expected - found}")
        # A correctly migrated canonical and nav links must not be reported.
        self.assertNotIn(("/contact/", "canonical", "critical"), found)
        self.assertNotIn(("/shop/trail-runner-2/", "canonical", "critical"), found)
        self.assertNotIn(("/contact/", "links_int", "warning"), found)
        self.assertNotIn(("/contact/", "links_int", "info"), found)

    def test_redirect_verdicts(self):
        pairs = urlmap.load(self.map_file)
        results = {urlmap.to_path(r.old_url): r.verdict
                   for r in redirects.check(pairs, self.new_base, fetcher=Fetcher(), workers=2)}
        self.assertEqual(results, {
            "/shop/trail-runner-2/": "ok",
            "/blog/choosing-trail-shoes/": "temporary",
            "/about/": "chain",
            "/contact/": "not_redirected",  # soft-404 page answers 200
        })

    def test_redirect_loop_and_wrong_target(self):
        def site(base):
            return {"/a/": (301, {"Location": "/b/"}, ""), "/b/": (301, {"Location": "/a/"}, ""),
                    "/c/": (301, {"Location": "/home/"}, ""), "/home/": (200, {}, "<html></html>"),
                    "/d/": (301, {"Location": "/gone/"}, "")}
        server, base = fixture_sites.serve(site)
        try:
            r = {urlmap.to_path(x.old_url): x.verdict for x in redirects.check(
                [("/a/", "/z/"), ("/c/", "/expected/"), ("/d/", "/gone/")], base, workers=1)}
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(r, {"/a/": "loop", "/c/": "wrong_target", "/d/": "broken"})

    def test_cli_end_to_end(self):
        snap = os.path.join(self.tmp, "old.json")
        html = os.path.join(self.tmp, "report.html")
        js = os.path.join(self.tmp, "report.json")
        md = os.path.join(self.tmp, "summary.md")
        self.assertEqual(cli.main(["snapshot", self.old_base, "-s", "/sitemap.xml", "-o", snap]), 0)
        code = cli.main(["compare", snap, self.new_base, "--map", self.map_file, "--check-redirects",
                         "--report", html, "--json", js, "--markdown", md])
        self.assertEqual(code, 1)
        data = json.loads(_read(js))
        self.assertGreaterEqual(data["summary"]["critical"], 5)
        self.assertEqual(data["redirect_summary"], {"ok": 1, "critical": 1, "warning": 2})
        page = _read(html)
        self.assertIn("SEO Migration Check", page)
        self.assertIn("staging.northwind.example", page)
        self.assertIn("| critical |", _read(md))
        self.assertEqual(cli.main(["compare", snap, snap, "--fail-on", "warning"]), 0)

    def test_sitemap_redirect_and_index_are_followed(self):
        def site(base):
            return {"/sitemap.xml": (301, {"Location": "/sitemap_index.xml"}, ""),
                    "/sitemap_index.xml": (200, {}, '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                           f'<sitemap><loc>{base}/pages.xml</loc></sitemap></sitemapindex>'),
                    "/pages.xml": (200, {}, '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                   f'<url><loc>{base}/a/</loc></url></urlset>')}
        server, base = fixture_sites.serve(site)
        try:
            paths = snapshot.sitemap_paths(Fetcher(), base, ["/sitemap.xml"], warn=lambda m: None)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(paths, ["/a/"])

    def test_cli_rejects_unknown_ignore_field(self):
        self.assertEqual(cli.main(["compare", "a.json", "b.json", "--ignore", "nope"]), 2)

    def test_forbid_pattern(self):
        snap = os.path.join(self.tmp, "forbid.json")
        code = cli.main(["snapshot", self.new_base, "-p", "/journal/choosing-trail-shoes/", "-o", snap,
                         "--forbid", r"staging\.northwind"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
