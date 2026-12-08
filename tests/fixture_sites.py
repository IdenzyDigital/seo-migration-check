"""Two small fictional sites — before and after a migration — served locally for tests and the demo report.

The "after" site has deliberate problems: a temporary redirect, a redirect chain, a missing redirect,
a canonical left pointing at staging, a page left noindex, lost structured data, a changed title, a removed H1,
dropped hreflang and a soft 404.
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PRODUCT_LD = '{"@context":"https://schema.org","@type":"Product","name":"Trail Runner 2","offers":{"@type":"Offer","price":"120.00","priceCurrency":"USD"}}'
ORG_LD = '{"@context":"https://schema.org","@type":"Organization","name":"Northwind Outdoor"}'


def page(title, h1, body, *, desc="", canonical="", robots="", hreflang=(), jsonld=(), links=()):
    head = [f"<title>{title}</title>"]
    if desc:
        head.append(f'<meta name="description" content="{desc}">')
    if robots:
        head.append(f'<meta name="robots" content="{robots}">')
    if canonical:
        head.append(f'<link rel="canonical" href="{canonical}">')
    head += [f'<link rel="alternate" hreflang="{lang}" href="{href}">' for lang, href in hreflang]
    head += [f'<script type="application/ld+json">{ld}</script>' for ld in jsonld]
    nav = "".join(f'<a href="{href}">{text}</a> ' for href, text in links)
    h1_html = f"<h1>{h1}</h1>" if h1 else ""
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>{''.join(head)}</head>"
            f"<body><nav>{nav}</nav>{h1_html}<p>{body}</p></body></html>")


OLD_NAV = [("/", "Home"), ("/shop/trail-runner-2/", "Trail Runner 2"), ("/blog/choosing-trail-shoes/", "Blog"),
           ("/about/", "About"), ("/contact/", "Contact")]
NEW_NAV = [("/", "Home"), ("/products/trail-runner-2/", "Trail Runner 2"),
           ("/journal/choosing-trail-shoes/", "Journal"), ("/about-us/", "About"), ("/contact-us/", "Contact")]

SHOE_TEXT = "Lightweight trail running shoe with a grippy outsole and a rock plate. Free returns within 30 days."
BLOG_TEXT = "How to choose trail running shoes: fit, drop, cushioning and outsole lugs for mud and rock."


def old_site(base: str) -> dict:
    return {
        "/sitemap.xml": (200, {"Content-Type": "application/xml"},
                         '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                         + "".join(f"<url><loc>{base}{p}</loc></url>" for p, _ in OLD_NAV) + "</urlset>"),
        "/": (200, {}, page("Northwind Outdoor - Trail Running Gear", "Trail running gear", "Shoes and packs.",
                            desc="Trail running shoes and packs.", canonical=f"{base}/", jsonld=[ORG_LD],
                            hreflang=[("en", f"{base}/"), ("de", f"{base}/de/")], links=OLD_NAV)),
        "/shop/trail-runner-2/": (200, {}, page("Trail Runner 2 - Northwind Outdoor", "Trail Runner 2", SHOE_TEXT,
                                                desc="Trail Runner 2 trail shoe.",
                                                canonical=f"{base}/shop/trail-runner-2/",
                                                jsonld=[PRODUCT_LD], links=OLD_NAV)),
        "/blog/choosing-trail-shoes/": (200, {}, page("How to Choose Trail Running Shoes", "How to choose trail shoes",
                                                      BLOG_TEXT, desc="A practical guide.",
                                                      canonical=f"{base}/blog/choosing-trail-shoes/", links=OLD_NAV)),
        "/about/": (200, {}, page("About Northwind Outdoor", "About us", "A small outdoor shop since 2011.",
                                  desc="About the shop.", canonical=f"{base}/about/", links=OLD_NAV)),
        "/contact/": (200, {}, page("Contact Northwind Outdoor", "Contact", "Write to us any time.",
                                    desc="Contact the shop.", canonical=f"{base}/contact/", links=OLD_NAV)),
    }


def new_site(base: str) -> dict:
    moved = {"Location": "/products/trail-runner-2/"}
    return {
        "/": (200, {}, page("Northwind Outdoor - Trail Running Gear", "Trail running gear", "Shoes and packs.",
                            desc="Trail running shoes and packs.", canonical=f"{base}/", jsonld=[ORG_LD],
                            links=NEW_NAV)),  # hreflang dropped
        # Product page: title changed, structured data lost.
        "/products/trail-runner-2/": (200, {}, page("Trail Runner 2", "Trail Runner 2", SHOE_TEXT,
                                                    desc="Trail Runner 2 trail shoe.",
                                                    canonical=f"{base}/products/trail-runner-2/", links=NEW_NAV)),
        # Journal post: canonical still points at staging, noindex left over from staging.
        "/journal/choosing-trail-shoes/": (200, {}, page("How to Choose Trail Running Shoes",
                                                         "How to choose trail shoes", BLOG_TEXT,
                                                         desc="A practical guide.", robots="noindex, nofollow",
                                                         canonical="https://staging.northwind.example/journal/choosing-trail-shoes/",
                                                         links=NEW_NAV)),
        # About: H1 removed.
        "/about-us/": (200, {}, page("About Northwind Outdoor", "", "A small outdoor shop since 2011.",
                                     desc="About the shop.", canonical=f"{base}/about-us/", links=NEW_NAV)),
        "/contact-us/": (200, {}, page("Contact Northwind Outdoor", "Contact", "Write to us any time.",
                                       desc="Contact the shop.", canonical=f"{base}/contact-us/", links=NEW_NAV)),
        # Redirects from old URLs.
        "/shop/trail-runner-2/": (301, moved, ""),                                         # correct
        "/blog/choosing-trail-shoes/": (302, {"Location": "/journal/choosing-trail-shoes/"}, ""),  # temporary
        "/about/": (301, {"Location": "/about-us"}, ""),                                   # chain: -> /about-us -> /about-us/
        "/about-us": (301, {"Location": "/about-us/"}, ""),
        # /contact/ has no redirect -> falls through to the soft-404 handler below.
        "__soft404__": (200, {}, page("Page not found", "Not found", "Sorry.", links=NEW_NAV)),
    }


REDIRECT_MAP = """old_url,new_url
/shop/trail-runner-2/,/products/trail-runner-2/
/blog/choosing-trail-shoes/,/journal/choosing-trail-shoes/
/about/,/about-us/
/contact/,/contact-us/
"""


class _Handler(BaseHTTPRequestHandler):
    routes: dict = {}

    def do_GET(self):  # noqa: N802 - http.server API
        route = self.routes.get(self.path.split("?")[0]) or self.routes.get("__soft404__") \
            or (404, {}, "<html><body><h1>Not found</h1></body></html>")
        status, headers, body = route
        self.send_response(status)
        headers = {"Content-Type": "text/html; charset=utf-8", **headers}
        for k, v in headers.items():
            self.send_header(k, v)
        data = body.encode()
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def serve(build) -> tuple[ThreadingHTTPServer, str]:
    """Start a site built by `build(base)` on a free local port. Returns (server, base)."""
    handler = type("Handler", (_Handler,), {"routes": {}})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    handler.routes = build(base)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, base
