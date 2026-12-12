"""Headless checks for trusted loopback HTTP URLs."""

import asyncio
import math
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from playwright.async_api import Page, Route, async_playwright


def _origin(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname
    if (parsed.scheme != "http" or host not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None or parsed.port == 0):
        raise ValueError("Expected a loopback HTTP URL")
    return f"http://{'[::1]' if host == '::1' else host}:{parsed.port or 80}"


async def check_page(
    url: str,
    *,
    timeout: float = 15,
    before_load: Callable[[Page], Awaitable[None]] | None = None,
) -> str:
    """Return the title after load. Timeout in seconds includes setup, excludes cleanup."""
    origin = _origin(url)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Expected a positive finite timeout")

    async def restrict(route: Route) -> None:
        try:
            allowed = _origin(route.request.url) == origin
        except ValueError:
            allowed = False
        if allowed:
            await route.continue_()
        else:
            await route.abort("blockedbyclient")

    async with async_playwright() as pw:
        browser = None
        context = None
        try:
            async with asyncio.timeout(timeout):
                browser = await pw.chromium.launch(
                    headless=True,
                    chromium_sandbox=True,
                    timeout=0,
                    # Chromium can follow redirects without a second route callback.
                    args=["--proxy-server=127.0.0.1:0",
                          f"--proxy-bypass-list=<-loopback>;{origin}"],
                )
                context = await browser.new_context(service_workers="block")
                await context.route("**/*", restrict)
                await context.route_web_socket("**/*", lambda ws: ws.close())
                page = await context.new_page()
                if before_load:
                    await before_load(page)
                await page.goto(url, wait_until="load", timeout=0)
                return await page.title()
        finally:
            try:
                if context:
                    await context.close()
            finally:
                if browser:
                    await browser.close()
