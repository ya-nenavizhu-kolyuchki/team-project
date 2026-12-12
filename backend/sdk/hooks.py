"""One SDK observer per browser run. The runner owns the page and deadline."""

from playwright.async_api import Error, Page

from .report import OBSERVER, sdk_group


class SDKHooks:
    def __init__(self):
        self._snapshot = None
        self._url = None

    async def before_load(self, page: Page) -> None:
        self._snapshot = None
        self._url = None
        await page.add_init_script(script=OBSERVER)

    def result(self, reason=None) -> dict:
        """Return the last available result without touching the browser."""
        return sdk_group(self._snapshot, location=self._url, reason=reason)

    async def after_load(self, page: Page, *, reason=None) -> dict:
        """Read before context teardown. Cancellation belongs to the runner."""
        if page.url != self._url:
            self._snapshot = None
            self._url = page.url
        if page.is_closed():
            return self.result(reason or "Страница уже закрыта.")
        try:
            snapshot = await page.evaluate("window.__sdkSnapshot?.()")
        except Error:
            return self.result(reason or "Playwright не смог получить снимок SDK.")
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("error", ""), str):
            return self.result(reason or "Снимок SDK отсутствует или повреждён.")
        self._snapshot = snapshot
        return self.result(reason)
