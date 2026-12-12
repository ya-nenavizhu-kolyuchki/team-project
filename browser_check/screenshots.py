"""Keep a bounded set of frames taken shortly after observed failures."""

import asyncio
from base64 import b64encode
from collections.abc import Callable

from playwright.async_api import Error, Page

MAX_SCREENSHOTS = 4
MAX_JPEG_BYTES = 192_000
CAPTURE_SECONDS = 1


class Screenshots:
    def __init__(self, page: Page, elapsed_ms: Callable[[], int]):
        self.page = page
        self.elapsed_ms = elapsed_ms
        self.attempts = 0
        self.pending = None

    def capture(self, finding):
        if self.attempts >= MAX_SCREENSHOTS or (self.pending and not self.pending.done()):
            return
        self.attempts += 1
        self.pending = asyncio.create_task(self._save(finding["timeline"]))

    async def _save(self, timeline):
        try:
            async with asyncio.timeout(CAPTURE_SECONDS):
                data = await self.page.screenshot(type="jpeg", quality=60, scale="css")
        except (Error, TimeoutError):
            return
        if len(data) <= MAX_JPEG_BYTES:
            timeline["screenshot"] = dict(
                mime_type="image/jpeg", data=b64encode(data).decode("ascii"),
                elapsed_ms=self.elapsed_ms(),
            )

    async def finish(self):
        if self.pending:
            await self.pending
