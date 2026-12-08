"""Build the example report from two local fictional sites (no internet needed).

    python examples/demo/run_demo.py            # writes examples/demo/report.html

The "after" site contains planted problems; see tests/fixture_sites.py.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")]

import fixture_sites  # noqa: E402
from seo_migration_check import cli  # noqa: E402


def main() -> int:
    old_server, old_base = fixture_sites.serve(fixture_sites.old_site)
    new_server, new_base = fixture_sites.serve(fixture_sites.new_site)
    map_file = os.path.join(HERE, "redirects.csv")
    snap = os.path.join(HERE, "before.json")
    try:
        cli.main(["snapshot", old_base, "-s", "/sitemap.xml", "-o", snap])
        cli.main(["compare", snap, new_base, "--map", map_file, "--check-redirects",
                  "--report", os.path.join(HERE, "report.html"), "--markdown", os.path.join(HERE, "summary.md")])
        # Show the fictional sites under readable names instead of local ports.
        for name in ("report.html", "summary.md"):
            path = os.path.join(HERE, name)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            text = text.replace(old_base, "https://www.northwind.example").replace(new_base, "https://new.northwind.example")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    finally:
        for s in (old_server, new_server):
            s.shutdown()
            s.server_close()
        if os.path.exists(snap):
            os.remove(snap)
    return 0


if __name__ == "__main__":
    sys.exit(main())
