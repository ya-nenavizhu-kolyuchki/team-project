import asyncio
import json
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from browser_check import check_browser
from browser_check.events import Events, MAX_EVENTS


@contextmanager
def site(html):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/drop":
                self.close_connection = True
                return
            if self.path == "/slow":
                time.sleep(8)
                return
            if self.path in ("/redirect", "/outside"):
                self.send_response(302)
                self.send_header("Location", "/" if self.path == "/redirect"
                                 else "http://127.0.0.1:1/other")
                self.end_headers()
                return
            code = {"/missing": 404, "/error": 500}.get(self.path, 200)
            self.send_response(code)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            if code == 200:
                self.wfile.write(html.encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def inspect(html, path="/", **options):
    options.setdefault("observation_seconds", 0.3)
    with site(html) as url:
        groups = asyncio.run(check_browser(url + path, **options))
    assert [g["id"] for g in groups] == ["resources", "javascript", "sdk"]
    checks = {}
    for group in json.loads(json.dumps(groups)):
        for check in group["checks"]:
            assert (check["status"] == "issue") == bool(check["findings"])
            for item in check["findings"]:
                assert set(item) == {"id", "description", "location", "evidence", "hint"}
            checks[check["id"]] = check
    return checks


class BrowserTests(unittest.TestCase):
    def test_move_js_and_promise(self):
        source = """<script>
        function fail(){ throw new Error('same') }
        function outer(){ fail() }
        outer()
        </script>
        <script>Promise.reject(new Error('same'))</script>
        <script>throw new Error('same')</script>"""
        first = inspect(source)["javascript.runtime"]
        second = inspect("\n\n\n" + source.replace("throw", "    throw"))["javascript.runtime"]
        self.assertTrue(first["complete"] and second["complete"])
        ids = [f["id"] for f in first["findings"]]
        self.assertEqual(len(set(ids)), 3)
        self.assertCountEqual(ids, [f["id"] for f in second["findings"]])
        for check, line in ((first, 2), (second, 5)):
            evidence = check["findings"][0]["evidence"]
            self.assertIn(f"| {line}:", evidence)
            self.assertIn("at fail", evidence)
            self.assertIn("at outer", evidence)

    def test_message_and_file_are_part_of_id(self):
        def finding(path, message, line):
            events = Events("http://localhost:9000/")
            url = events.url + path
            events.exception({"exceptionDetails": {
                "url": url, "text": "Uncaught", "lineNumber": line - 1,
                "exception": {"description": f"Error: {message}\r\n\tat f ({url}:{line}:9)"},
            }})
            return events.findings["javascript"][0]

        original = finding("a.js", "A", 3)
        moved = finding("a.js", "A", 90)
        self.assertEqual(original["id"], moved["id"])
        self.assertIn("a.js:90:9", moved["evidence"])
        self.assertNotEqual(original["id"], finding("b.js", "A", 3)["id"])
        self.assertNotEqual(original["id"], finding("a.js", "B", 3)["id"])

    def test_partial_resources(self):
        c = inspect('<img src="/missing">', timeout_seconds=3, observation_seconds=6)
        resource = c["resources.requests"]
        self.assertFalse(resource["complete"])
        self.assertEqual(resource["status"], "issue")
        self.assertEqual(len(resource["findings"]), 1)
        self.assertFalse(c["javascript.runtime"]["complete"])
        self.assertEqual(c["javascript.runtime"]["status"], "unverified")

    def test_http_and_network(self):
        c = inspect('<img src="/missing"><script>fetch("/error");'
                    'fetch("/drop").catch(()=>{})</script>')
        items = c["resources.requests"]["findings"]
        self.assertEqual(len(items), 3, items)
        evidence = " ".join(f["evidence"] for f in items)
        for part in ("HTTP 404", "GET image", "HTTP 500", "request_failed", "net::"):
            self.assertIn(part, evidence)

    def test_main_document(self):
        for path in ("/missing", "/drop"):
            with self.subTest(path=path):
                c = inspect("", path)
                self.assertEqual(c["resources.requests"]["status"], "issue")
                self.assertEqual(c["javascript.runtime"]["status"], "unverified")

    def test_http_failure_counted_once_per_request(self):
        c = inspect('<link rel="stylesheet" href="/missing"><script src="/error"></script>')
        findings = c["resources.requests"]["findings"]
        self.assertEqual(len(findings), 2, findings)
        self.assertTrue(all(f["id"].startswith("http_error.") for f in findings))

    def test_stable_and_fixed(self):
        html = """<script>throw new Error('same')</script>
        <script>throw new Error('same')</script>
        <script>Promise.reject(new Error('reject'))</script><img src="/missing">"""
        a, b = inspect(html), inspect(html)
        for name in ("javascript.runtime", "resources.requests"):
            ids = [f["id"] for f in a[name]["findings"]]
            self.assertEqual(ids, [f["id"] for f in b[name]["findings"]])
            self.assertEqual(len(set(ids)), len(ids))
        js = a["javascript.runtime"]["findings"]
        self.assertEqual(len(js), 3)
        self.assertEqual(sum(f["id"].startswith("unhandled_rejection.") for f in js), 1, js)
        fixed = inspect("<script>console.error('same');fetch('/slow')</script>", "/redirect")
        for key in ("javascript.runtime", "resources.requests"):
            self.assertEqual(fixed[key]["status"], "passed")
        self.assertEqual(fixed["javascript.console"]["status"], "issue")
        self.assertIn("same", fixed["javascript.console"]["findings"][0]["evidence"])

    def test_blocked(self):
        c = inspect('<script src="https://example.invalid/sdk.js"></script>'
                    '<img src="/outside"><script>new WebSocket("ws://localhost:9000")</script>')
        res = c["resources.requests"]
        self.assertEqual(res["status"], "unverified", res)
        self.assertIn("blocked_request", res["evidence"])
        self.assertIn("websocket", res["evidence"])
        for key in ("sdk.connection", "sdk.init", "sdk.ready"):
            self.assertEqual(c[key]["status"], "unverified")
            self.assertIn("заблокирован", c[key]["evidence"])

    def test_timeout_and_sdk(self):
        c = inspect("""<script>
            window.YaGames = {init: async () => ({})};
            YaGames.init();
            throw new Error('early')
            </script>""", timeout_seconds=4, observation_seconds=8, sdk_timeout_seconds=1)
        self.assertEqual(c["sdk.connection"]["status"], "passed")
        self.assertEqual(c["sdk.init"]["status"], "passed")
        self.assertIn("таймаут", c["sdk.ready"]["evidence"])
        self.assertEqual(c["resources.requests"]["status"], "unverified")
        self.assertEqual(c["javascript.runtime"]["status"], "issue")
        self.assertFalse(c["javascript.runtime"]["complete"])
        self.assertEqual(len(c["javascript.runtime"]["findings"]), 1)

    def test_delayed(self):
        c = inspect("<script>setTimeout(()=>{throw Error('late')},5000)</script>",
                    observation_seconds=5.5)
        self.assertIn("late", c["javascript.runtime"]["findings"][0]["evidence"])

    def test_timeout_during_startup(self):
        c = inspect("", timeout_seconds=0.001)
        self.assertTrue(all(item["status"] == "unverified" for item in c.values()))

    def test_sdk_snapshot_deadline(self):
        started = time.monotonic()
        c = inspect("""<script>
            window.YaGames = {init: async () => ({})};
            const read = window.__sdkSnapshot;
            window.__sdkSnapshot = () => {
                window.__sdkSnapshot = () => new Promise(()=>{});
                return read();
            };
            </script>""", timeout_seconds=3, sdk_timeout_seconds=0.25)
        self.assertLess(time.monotonic() - started, 9)
        self.assertEqual(c["sdk.connection"]["status"], "passed")
        self.assertIn("таймаут", c["sdk.init"]["evidence"])

    def test_bounds(self):
        c = inspect("<script>for(let i=0;i<110;i++) setTimeout(()=>{throw Error('x'.repeat(3000))})</script>")
        check = c["javascript.runtime"]
        self.assertEqual(len(check["findings"]), MAX_EVENTS)
        self.assertFalse(check["complete"])
        self.assertIn("лимит", check["evidence"])
        self.assertNotIn("x" * 1500, check["findings"][0]["evidence"])
