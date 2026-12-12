import asyncio
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from browser_check import check_page


@contextmanager
def serve(redirect=None):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/redirect" and redirect:
                self.send_response(302)
                self.send_header("Location", redirect)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(Path(__file__).with_name("index.html").read_bytes())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", hits
        finally:
            server.shutdown()
            thread.join()


class CoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_load(self):
        async def hook(page):
            await page.add_init_script("window.injected = 'hook'")

        with serve() as (url, _):
            self.assertEqual(await check_page(url, before_load=hook), "hook:fresh")
            self.assertEqual(await check_page(url), "OK:fresh")

    async def test_network(self):
        with serve() as (other, hits), serve(other) as (url, local_hits):
            async def hook(page):
                await page.add_init_script(f"""
                    addEventListener('DOMContentLoaded', () => {{
                        for (const src of ['{other}', '/redirect', '/allowed']) {{
                            const img = document.createElement('img');
                            img.src = src;
                            document.body.append(img);
                        }}
                    }});
                """)

            self.assertEqual(await check_page(url, before_load=hook), "OK:fresh")
            self.assertIn("/allowed", local_hits)
            self.assertIn("/redirect", local_hits)
            self.assertEqual(hits, [])

    async def test_cleanup(self):
        pages = []

        async def fail(page):
            pages.append(page)
            raise RuntimeError("hook failed")

        async def hang(page):
            pages.append(page)
            await asyncio.sleep(30)

        with serve() as (url, hits):
            with self.assertRaisesRegex(RuntimeError, "hook failed"):
                await check_page(url, before_load=fail)
            with self.assertRaises(TimeoutError):
                await check_page(url, timeout=5, before_load=hang)
            self.assertEqual(len(pages), 2)
            self.assertTrue(all(p.is_closed() for p in pages))
            self.assertEqual(hits, [])

    async def test_invalid_input(self):
        for url in ("file:///index.html", "https://localhost", "http://example.org"):
            with self.assertRaises(ValueError):
                await check_page(url)
        with self.assertRaises(ValueError):
            await check_page("http://localhost", timeout=0)
