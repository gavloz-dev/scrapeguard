# ScrapeGuard prototype

Extract a table from a static HTML page without silently replacing a good CSV with broken data. A small JSON recipe describes one repeating element, the fields inside it, a minimum row count and an optional unique key. When the page changes, failed checks name the row or field and leave the old CSV alone.

## Try it locally

Use Python 3.10+ and run these commands from this directory:

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python scrapeguard.py --html examples/catalog.html --recipe examples/catalog.json --out catalog.csv
    .venv/bin/python scrapeguard.py --html examples/catalog-changed.html --recipe examples/catalog.json --out catalog.csv

The first command that runs ScrapeGuard writes two rows. The second exits with status 2 because the price selector no longer matches. The existing CSV stays intact.

For a page you have permission to scrape, replace the HTML argument with `--url https://example.org/path` and adapt the recipe to the page. Local files work without a network connection. A field uses a row-relative CSS selector, extracts text by default, or reads the specified HTML attribute. Mark a field optional with `"required": false`. A unique key is always required even if its field is optional. CSV cells that look like spreadsheet formulas are prefixed with an apostrophe.

The prototype only fetches one static HTML page, checks robots.txt, and stops on redirects and HTTP errors rather than trying to bypass them. A JavaScript-generated catalog requires an authorized saved HTML export. It does not crawl, schedule jobs or validate the truth of source data. Review the site's terms and don't extract private data.

## Tests

    .venv/bin/python -m unittest -v

Uses synthetic files and a loopback HTTP server; no third-party site is needed.
