# SEO Migration Check

Free, open-source CLI and GitHub Action that checks a website before and after an SEO migration — redirects,
titles, canonicals, hreflang, structured data, links and content — page by page.

Site migrations lose traffic for boring reasons: a missing redirect, a canonical still pointing at staging, a page
left `noindex`, structured data that didn't make it into the new templates. SEO Migration Check takes a snapshot of
every page before the change and tells you exactly what is different afterwards.

![Example report](docs/example-report.png)

*Example report for two small fictional sites with planted problems — run `python examples/demo/run_demo.py`
to build it yourself.*

## What it checks

**Every page** (old page against its new counterpart, same URL or mapped URL):

| Severity | Checks |
|---|---|
| critical | HTTP status, redirect target, title, canonical, meta robots, `X-Robots-Tag`, hreflang, soft 404 |
| warning | meta description, Open Graph, H1–H3, structured data (`@type`s, invalid JSON-LD), internal links, forms |
| info | visible text, images and alt text, external links, pages that only exist on the new site |

The site's own address is replaced with a placeholder, so a staging copy on another domain compares directly
with production, and old internal URLs are translated through your redirect map, so a correctly migrated canonical
or menu link is not reported as a change. Identical findings on many pages (a site-wide menu or footer) are
collapsed into one row.

**Every old URL** in your redirect map:

| Result | Meaning |
|---|---|
| ok | one 301/308 hop to the expected URL, which returns 200 |
| chain | right destination, but more than one hop |
| temporary | right destination, but 302/307 instead of 301/308 |
| wrong_target | ends somewhere else (often the home page) |
| not_redirected | the old URL answers 200 itself |
| broken / loop | ends in 4xx/5xx, or loops |

## Install

```bash
pip install git+https://github.com/IdenzyDigital/seo-migration-check@v0.1.1
```

(A PyPI package — `pip install seo-migration-check` — is on the way.)

Python 3.10+. Dependencies: `beautifulsoup4`, `lxml`.

## Three ways to use it

### 1. Before launch: production vs staging

```bash
# snapshot the live site from its sitemap
seo-migration-check snapshot https://www.example.com -s /sitemap.xml -o before.json

# compare staging with it (password-protected staging is fine; staging is noindex on purpose, so skip robots)
seo-migration-check compare before.json https://staging.example.com \
  --new-auth user:password --ignore robots --report report.html
```

If URLs change in the new site, add `--map redirects.csv` (see below) and every old page is compared with its new
address.

### 2. After launch: old snapshot vs the new site, plus redirects

```bash
seo-migration-check compare before.json https://www.example.com \
  --map redirects.csv --check-redirects --report report.html
```

`--check-redirects` requests every old URL from the map on the live site and checks where it ends up.
Redirects alone:

```bash
seo-migration-check redirects --map redirects.csv --old-base https://www.example.com --report redirects.html
```

For a domain move, use `--old-base https://old-domain.com --new-base https://new-domain.com`.

### 3. In CI: on every deploy

```yaml
# .github/workflows/seo-check.yml
name: SEO check
on: [deployment_status]
jobs:
  seo:
    if: github.event.deployment_status.state == 'success'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: IdenzyDigital/seo-migration-check@v1
        with:
          old: https://www.example.com
          new: ${{ github.event.deployment_status.environment_url }}
          sitemap: /sitemap.xml
          ignore: robots
          fail-on: critical
```

The job summary shows a table of findings; the HTML report is written to `seo-migration-report.html` (upload it with
`actions/upload-artifact` if you want to keep it). Inputs: `old`, `new`, `sitemap`, `map`, `check-redirects`,
`new-auth`, `ignore`, `fail-on`, `report`, `args`.

## Redirect map

A CSV with the old and new URL of every page whose address changes. Absolute URLs or paths; a header row and lines
starting with `#` are ignored.

```csv
old_url,new_url
/shop/trail-runner-2/,/products/trail-runner-2/
/blog/choosing-trail-shoes/,/journal/choosing-trail-shoes/
https://old-domain.com/about/,https://www.example.com/about-us/
```

Pages that keep their URL don't need to be listed.

## Options

```text
seo-migration-check snapshot BASE -o FILE [-s SITEMAP]... [-p PATH]... [--paths-file FILE]
                             [--auth USER:PASS] [--forbid REGEX]... [--insecure] [--workers N]

seo-migration-check compare OLD NEW [-s SITEMAP]... [-p PATH]... [--paths-file FILE] [--map CSV]
                            [--check-redirects] [--redirect-base URL] [--old-auth U:P] [--new-auth U:P]
                            [--ignore FIELDS] [--forbid REGEX]... [--report HTML] [--markdown MD] [--json JSON]
                            [--fail-on critical|warning|info|never] [--insecure] [--workers N]

seo-migration-check redirects --map CSV --old-base URL [--new-base URL] [--auth U:P] [--max-hops N]
                              [--report HTML] [--markdown MD] [--json JSON] [--fail-on ...]
```

- `OLD` and `NEW` are a snapshot file or a site address. When `NEW` is a site, it is checked on the same pages as
  `OLD` (through the map), so pages missing on the new site show up.
- `--forbid REGEX` flags raw HTML that must not ship: a staging hostname, `lorem ipsum`, a test analytics ID.
- `--ignore` field names: `status, location, title, description, canonical, robots, x_robots, hreflang, og,
  headings, jsonld, links_int, links_ext, images, forms, text`.
- Exit code: `0` — nothing at or above `--fail-on` (default `warning`); `1` — findings; `2` — usage error.

## Limits

- Checks the HTML the server returns; it does not execute JavaScript (yet). For client-rendered sites, check the
  pre-rendered or server-rendered output.
- It is not a crawler: pages come from sitemaps, `--path` and `--paths-file`. Use it alongside a full crawl.
- It compares; it doesn't judge whether the old version was right. Run an audit on the old site first.
- Be gentle with production: the default is 4 parallel requests. The user agent identifies the tool.

## Development

```bash
pip install -e .
python -m unittest discover -s tests -v      # runs against local fixture sites, no internet needed
python examples/demo/run_demo.py             # rebuilds examples/demo/report.html
```

## About

Built and maintained by [Idenzy Digital](https://idenzydigital.com). We run site migrations for clients and kept
writing the same checks, so this is the version we use — cleaned up and open-sourced. Need a hand with a migration?
[See how we do it](https://idenzydigital.com/services/seo-migration/).

MIT License.
