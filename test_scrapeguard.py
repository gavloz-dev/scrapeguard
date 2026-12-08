import csv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest

HERE = Path(__file__).parent
EX = HERE / "examples"
PAGE = (EX / "catalog.html").read_bytes()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(self.path)
        if self.path == "/robots.txt":
            code, mime, body = 200, "text/plain", b"User-agent: *\nDisallow: /private\n"
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/public")
            self.end_headers()
            return
        else:
            code, mime, body = 200, "text/html", PAGE
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ScrapeGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.out = self.path / "result.csv"

    def run_cli(self, *source, recipe=EX / "catalog.json"):
        return subprocess.run(
            [sys.executable, str(HERE / "scrapeguard.py"), *map(str, source), "--recipe",
             str(recipe), "--out", str(self.out)],
            capture_output=True, text=True, timeout=15,
        )

    def assert_good(self, run):
        self.assertEqual(run.returncode, 0, run.stderr)
        with self.out.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(rows[1], {"id": "102", "product": "Serving tray", "price": "$24"})

    def test_extract(self):
        self.assert_good(self.run_cli("--html", EX / "catalog.html"))

    def test_changed_field_preserves_output(self):
        self.assert_good(self.run_cli("--html", EX / "catalog.html"))
        before = self.out.read_bytes()
        run = self.run_cli("--html", EX / "catalog-changed.html")
        self.assertEqual(run.returncode, 2)
        self.assertIn("field 'price': missing or empty", run.stderr)
        self.assertEqual(self.out.read_bytes(), before)

    def test_missing_rows(self):
        short = self.path / "short.html"
        short.write_text("<p>No products</p>")
        run = self.run_cli("--html", short)
        self.assertEqual(run.returncode, 2)
        self.assertIn("matched 0", run.stderr)
        self.assertFalse(self.out.exists())

    def test_duplicate_key(self):
        duplicate = self.path / "duplicate.html"
        duplicate.write_bytes(PAGE.replace(b'data-id="102"', b'data-id="101"'))
        run = self.run_cli("--html", duplicate)
        self.assertEqual(run.returncode, 2)
        self.assertIn("duplicate value", run.stderr)

    def test_invalid_selector(self):
        recipe = self.path / "invalid.json"
        value = json.loads((EX / "catalog.json").read_text())
        value["row"] = "+++"
        recipe.write_text(json.dumps(value))
        run = self.run_cli("--html", EX / "catalog.html", recipe=recipe)
        self.assertEqual(run.returncode, 2)
        self.assertIn("output unchanged", run.stderr)
        self.assertNotIn("Traceback", run.stderr)

    def test_http_and_robots(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.requests = []
            thread = Thread(target=server.serve_forever)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                self.assert_good(self.run_cli("--url", base + "/public"))
                denied = self.run_cli("--url", base + "/private")
                self.assertEqual(denied.returncode, 2)
                self.assertIn("robots.txt disallows", denied.stderr)
                redir = self.run_cli("--url", base + "/redirect")
                self.assertEqual(redir.returncode, 2)
                self.assertIn("302", redir.stderr)
                self.assertEqual(server.requests, ["/robots.txt", "/public", "/robots.txt", "/robots.txt", "/redirect"])
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
