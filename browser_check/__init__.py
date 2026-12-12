"""Isolated browser checks for trusted loopback HTTP URLs."""

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable

from playwright.async_api import Error, Page, Route, async_playwright

from backend.sdk.hooks import SDKHooks
from .events import Events, allowed
from .screenshots import Screenshots

BeforeLoad = Callable[[Page], Awaitable[None]]


class BrowserStartupError(RuntimeError):
    """Chromium could not start a browser session before game navigation."""


async def _close(method, seconds):
    try:
        async with asyncio.timeout(seconds):
            await method()
    except (TimeoutError, Error, OSError):
        logging.exception("Browser cleanup failed")


async def _run(url, timeout, before_load, observation, sdk_timeout, hooks, strict_startup=False):
    if not all(math.isfinite(n) and n > 0 for n in (timeout, sdk_timeout)):
        raise ValueError("Expected positive finite timeouts")
    if not math.isfinite(observation) or observation < 0:
        raise ValueError("Expected non-negative observation time")
    events = Events(url)
    browser = context = page = None
    screenshots = None
    # Keep a reference to a late driver so cleanup can stop it even on startup timeout.
    driver = asyncio.create_task(async_playwright().start())

    async def stop_driver():
        pw = await driver
        await pw.stop()

    sdk = None
    reason = ""
    navigation_started = False

    async def restrict(route: Route):
        request = route.request
        if allowed(request.url, events.local):
            await route.continue_()
        else:
            events.block(request.url, request.method, request.resource_type)
            await route.abort("blockedbyclient")

    async def block_socket(ws):
        events.block(ws.url, "GET", "websocket")
        await ws.close()

    def sdk_reason():
        return " ".join(filter(None, (reason, events.main_error, events.sdk_reason))) or None

    try:
        async with asyncio.timeout(timeout):
            pw = await asyncio.shield(driver)
            browser = await pw.chromium.launch(
                headless=True, chromium_sandbox=True, timeout=0,
                # Chromium may follow redirects without a second route callback.
                args=["--proxy-server=127.0.0.1:0",
                      f"--proxy-bypass-list=<-loopback>;{events.local}"],
            )
            context = await browser.new_context(service_workers="block")
            await context.route("**/*", restrict)
            await context.route_web_socket("**/*", block_socket)
            page = await context.new_page()
            if hooks:
                screenshots = Screenshots(page, events.elapsed)
                events.on_finding = screenshots.capture
                context.on("response", events.response)
                context.on("requestfailed", events.failed)
                session = await context.new_cdp_session(page)
                session.on("Runtime.exceptionThrown", events.exception)
                await session.send("Runtime.enable")
                await hooks.before_load(page)
            if before_load:
                await before_load(page)
            events.start = time.monotonic()
            navigation_started = True
            await page.goto(url, wait_until="load", timeout=0)
            if not hooks:
                return await page.title()
            events.action = "Наблюдение после загрузки"
            # Prime SDKHooks.result() in case the document becomes inaccessible later.
            await hooks.after_load(page, reason=sdk_reason())
            await asyncio.sleep(observation)
            if page.is_closed():
                reason = "Страница закрылась во время наблюдения."
            sdk = await hooks.after_load(page, reason=sdk_reason())
    except (TimeoutError, Error, OSError) as exc:
        if strict_startup and not navigation_started:
            detail = str(exc)[:512] or "Истёк таймаут запуска."
            raise BrowserStartupError(f"Не удалось запустить Chromium: {detail}") from exc
        if not hooks:
            raise
        reason = ("Истёк таймаут проверки." if isinstance(exc, TimeoutError)
                  else f"Проверка прервана: {str(exc)[:512]}")
        events.active = False
        if page and not page.is_closed():
            try:
                async with asyncio.timeout(sdk_timeout):
                    sdk = await hooks.after_load(page, reason=sdk_reason())
            except (TimeoutError, Error):
                pass
        if sdk is None:
            sdk = hooks.result(reason=sdk_reason())
    finally:
        events.active = False
        if screenshots:
            await screenshots.finish()
        if context:
            await _close(context.close, 1)
        if browser:
            await _close(browser.close, 2)
        await _close(stop_driver, 2)

    return [events.group("resources", reason),
            events.group("javascript", reason or events.main_error), sdk]


async def check_page(url: str, *, timeout: float = 25,
                     before_load: BeforeLoad | None = None) -> str:
    """Stage-one smoke check, returning the document title after load."""
    return await _run(url, timeout, before_load, 0, 2, None)


async def check_browser(url: str, timeout_seconds: float = 25, *,
                        observation_seconds: float = 10,
                        sdk_timeout_seconds: float = 2,
                        strict_startup: bool = False) -> list[dict]:
    """Collect three schema-v1 groups in one browser run. All times are seconds."""
    return await _run(url, timeout_seconds, None, observation_seconds,
                      sdk_timeout_seconds, SDKHooks(), strict_startup)


def run_browser(url: str, timeout_seconds: float = 25, *, strict_startup: bool = False) -> list[dict]:
    """Synchronous Flask BROWSER_RUNNER adapter."""
    return asyncio.run(check_browser(url, timeout_seconds, strict_startup=strict_startup))

