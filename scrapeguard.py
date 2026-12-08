"""One-page HTML extraction with explicit data checks."""
import argparse
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from soupsieve import SelectorSyntaxError

MAX_BYTES = 4 * 1024 * 1024
AGENT = "ScrapeGuard"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_limited(stream):
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("input exceeds the 4 MiB limit")
    return data


def fetch(url):
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username is not None:
        raise ValueError("use an HTTP(S) URL with no embedded credentials")
    root = urlunsplit((u.scheme, u.netloc, "/robots.txt", "", ""))
    opener = build_opener(NoRedirect())
    try:
        with opener.open(Request(root, headers={"User-Agent": AGENT}), timeout=10) as res:
            rules = read_limited(res).decode("utf-8-sig")
            if rules.lstrip().startswith("<"):
                raise ValueError("robots.txt returned HTML; refusing to guess permissions")
    except HTTPError as exc:
        if exc.code not in (404, 410):
            raise ValueError(f"robots.txt returned HTTP {exc.code}; stopped") from exc
        rules = ""
    parser = RobotFileParser(root)
    parser.parse(rules.splitlines())
    if not parser.can_fetch(AGENT, url):
        raise ValueError("robots.txt disallows this URL")
    with opener.open(Request(url, headers={"User-Agent": AGENT}), timeout=10) as res:
        if res.headers.get_content_type() not in ("text/html", "application/xhtml+xml"):
            raise ValueError("response is not HTML")
        return read_limited(res), res.headers.get_content_charset()


def load_recipe(path):
    recipe = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(recipe, dict):
        raise ValueError("recipe must be an object")
    if not isinstance(recipe.get("row"), str) or not recipe["row"].strip():
        raise ValueError("recipe requires a nonempty CSS row selector")
    fields = recipe.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise ValueError("recipe requires at least one field")
    for name, spec in fields.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("selector"), str) or not spec["selector"].strip():
            raise ValueError(f"field {name!r} requires a nonempty CSS selector")
        if "attr" in spec and (not isinstance(spec["attr"], str) or not spec["attr"].strip()):
            raise ValueError(f"field {name!r}: attr must be a nonempty string")
        if "required" in spec and type(spec["required"]) is not bool:
            raise ValueError(f"field {name!r}: required must be true or false")
    minimum = recipe.get("min_rows", 1)
    if type(minimum) is not int or minimum < 1:
        raise ValueError("min_rows must be a positive integer")
    key = recipe.get("unique_key")
    if key is not None and (not isinstance(key, str) or key not in fields):
        raise ValueError("unique_key must name a configured field")
    return recipe


def extract(html, recipe, encoding):
    soup = BeautifulSoup(html, "html.parser", from_encoding=encoding)
    matches = soup.select(recipe["row"])
    minimum = recipe.get("min_rows", 1)
    if len(matches) < minimum:
        raise ValueError(f"row selector {recipe['row']!r} matched {len(matches)}; expected at least {minimum}")
    seen = set()
    rows = []
    key = recipe.get("unique_key")
    for number, match in enumerate(matches, start=1):
        values = {}
        for name, spec in recipe["fields"].items():
            candidates = match.select(spec["selector"])
            if len(candidates) > 1:
                raise ValueError(f"row {number}, field {name!r}: selector matched {len(candidates)} elements, expected at most one")
            value = ""
            if candidates:
                tag = candidates[0]
                value = tag.get(spec["attr"], "") if "attr" in spec else tag.get_text(" ", strip=True)
                value = " ".join(value) if isinstance(value, list) else str(value).strip()
            if not value and (spec.get("required", True) or name == key):
                raise ValueError(f"row {number}, field {name!r}: missing or empty")
            values[name] = value
        if key is not None:
            value = values[key]
            if value in seen:
                raise ValueError(f"row {number}: duplicate value in key field {key!r}")
            seen.add(value)
        rows.append(values)
    return rows


def safe_cell(value):
    probe = value.lstrip()
    if probe.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def save_csv(path, rows):
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            writer = csv.DictWriter(tmp, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in rows)
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--url")
    source.add_argument("--html", type=Path)
    cli.add_argument("--recipe", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args(argv)
    try:
        if args.out.suffix.lower() != ".csv":
            raise ValueError("output must end in .csv")
        if args.out.resolve() in {p.resolve() for p in (args.html, args.recipe) if p is not None}:
            raise ValueError("output must not overwrite an input file")
        recipe = load_recipe(args.recipe)
        if args.html:
            with args.html.open("rb") as stream:
                page, encoding = read_limited(stream), None
        else:
            page, encoding = fetch(args.url)
        rows = extract(page, recipe, encoding)
        save_csv(args.out, rows)
    except (OSError, ValueError, UnicodeError, SelectorSyntaxError, URLError) as exc:
        print(f"Scrape stopped; output unchanged: {exc}", file=sys.stderr)
        return 2
    print(f"Saved {len(rows)} rows to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
