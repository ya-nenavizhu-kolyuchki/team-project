import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

try:
    from playwright.async_api import Error
except ModuleNotFoundError as exc:
    if exc.name != "playwright":
        raise
    raise unittest.SkipTest("Для тестов браузерных обработчиков нужен Playwright") from exc

from backend.sdk.hooks import SDKHooks
from backend.sdk.report import OBSERVER


class HookTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hooks = SDKHooks()
        self.page = Mock(url="http://localhost/index.html")
        self.page.is_closed.return_value = False
        self.page.add_init_script = AsyncMock()
        self.page.evaluate = AsyncMock(return_value={"connected": True, "init": "resolved"})

    async def test_partial_timeout(self):
        await self.hooks.before_load(self.page)
        self.page.add_init_script.assert_awaited_once_with(script=OBSERVER)
        group = await self.hooks.after_load(self.page)
        self.assertEqual(group["id"], "sdk")
        self.page.is_closed.return_value = True
        checks = (await self.hooks.after_load(self.page, reason="Таймаут"))["checks"]
        self.assertEqual([x["status"] for x in checks], ["passed", "passed", "unverified"])
        self.assertIn("Таймаут", checks[2]["evidence"])
        self.page.evaluate.assert_awaited_once()
        self.assertEqual(self.hooks.result("Таймаут")["checks"], checks)

    async def test_missing_snapshot(self):
        for value in (None, "invalid", {"error": 1}, Error("closed")):
            self.page.evaluate.side_effect = [value]
            group = await self.hooks.after_load(self.page)
            self.assertTrue(all(c["status"] == "unverified" for c in group["checks"]))

    async def test_new_run(self):
        await self.hooks.after_load(self.page)
        await self.hooks.before_load(self.page)
        self.assertEqual(self.hooks.result()["checks"][0]["status"], "unverified")

    async def test_cancellation(self):
        self.page.evaluate.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.hooks.after_load(self.page)
