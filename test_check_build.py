from pathlib import Path
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import urlopen
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZIP_DEFLATED, ZipFile

from backend.preflight import BROWSER_GROUPS, check
from backend.server import app
from check_build import check_browser, check_build, main, summary


def successful_browser(directory):
    assert (directory / "index.html").is_file()
    return [dict(id=group, checks=[dict(check(ident, "passed", "OK", "None"), description=label) for ident, label in checks])
            for group, checks in BROWSER_GROUPS.items()]


class BuildCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.build = self.directory / "game.zip"

    def write(self, files):
        with ZipFile(self.build, "w") as archive:
            for name in files:
                archive.writestr(name, "<title>Test game</title>")

    def test_output_hard_link_cannot_overwrite_input(self):
        self.write(["nested/index.html"])
        original = self.build.read_bytes()
        output = self.directory / "report.json"
        try:
            output.hardlink_to(self.build)
        except OSError as error:
            self.skipTest(f"Hard links unavailable: {error}")
        self.assertEqual(main([str(self.build), "--out", str(output)]), 2)
        self.assertEqual(self.build.read_bytes(), original)

    def test_correct_archive_has_four_groups(self):
        self.write(["index.html", "assets/game.js"])
        report = check_build(self.build, successful_browser)
        self.assertEqual(len(report["groups"]), 4)
        self.assertEqual(summary(report), (0, 0))

    def test_missing_index_writes_report_and_marks_browser_unverified(self):
        self.write(["nested/index.html"])
        output = self.directory / "report.json"
        with patch("check_build.check_browser") as browser:
            self.assertEqual(main([str(self.build), "--out", str(output)]), 1)
        browser.assert_not_called()
        self.assertIn('"status": "unverified"', output.read_text(encoding="utf-8"))

    def test_strict_unverified_has_separate_exit(self):
        self.write(["index.html"])

        def browser_with_limit(directory):
            groups = successful_browser(directory)
            groups[0]["checks"][0].update(status="unverified", complete=False)
            return groups

        report = check_build(self.build, browser_with_limit)
        output = self.directory / "report.json"
        with patch("check_build.check_build", return_value=report):
            self.assertEqual(main([str(self.build), "--out", str(output)]), 0)
            self.assertEqual(main([str(self.build), "--out", str(output), "--fail-on-unverified"]), 3)

    def test_archive_limit_and_unreadable_input_are_reported(self):
        self.build.write_bytes(b"not a zip")
        report = check_build(self.build, successful_browser)
        failed = report["groups"][0]["checks"][0]
        self.assertEqual(failed["id"], "archive.unpack")
        self.assertEqual(failed["findings"][0]["id"],
                         f"archive.unpack.{uuid5(NAMESPACE_URL, failed['evidence'])}")
        self.write(["index.html"])
        with ZipFile(self.build, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("index.html", "game")
            with archive.open("too-large.bin", "w") as padding:
                block = b"\0" * 1_000_000
                for _ in range(100):
                    padding.write(block)
        report = check_build(self.build, successful_browser)
        failed = report["groups"][0]["checks"][0]
        self.assertEqual(failed["evidence"], "Распакованный объём превышает 100 МБ.")
        self.assertEqual(failed["findings"][0]["id"],
                         f"archive.unpack.{uuid5(NAMESPACE_URL, failed['evidence'])}")

    def test_archive_names_and_folders_use_integration_api_ids(self):
        self.write(["index.html", "my file.txt", "новая папка/a.txt", "новая папка/b.txt"])
        report = check_build(self.build, successful_browser)
        checks = report["groups"][0]["checks"]
        by_id = {check["id"]: check for check in checks}
        self.assertEqual(by_id["archive.unpack"]["status"], "passed")
        self.assertEqual(by_id["archive.index"]["status"], "passed")
        self.assertEqual(by_id["archive.names"]["status"], "issue")
        self.assertEqual([(f["id"], f["location"]) for f in by_id["archive.names"]["findings"]],
                         [("my file.txt", "my file.txt"), ("новая папка", "новая папка")])

    def test_cli_and_api_share_empty_index_and_invalid_png_findings(self):
        with ZipFile(self.build, "w") as archive:
            archive.writestr("index.html", "")
            archive.writestr("sprite.png", "not a PNG")
        cli = check_build(self.build, successful_browser)
        (self.directory / "index.html").touch()
        with patch.dict(app.config, BROWSER_RUNNER=lambda *_: successful_browser(self.directory)):
            with app.test_client() as client, self.build.open("rb") as stream:
                response = client.post("/api/checks", data={"build": (stream, self.build.name)})
        self.assertEqual(response.status_code, 200)
        api = response.get_json()
        self.assertEqual(cli["groups"], api["groups"])
        issues = {c["id"] for c in cli["groups"][0]["checks"] if c["status"] == "issue"}
        self.assertEqual(issues, {"archive.empty_index", "archive.png_signature"})

    def test_asset_server_serves_files_without_directory_indexes(self):
        assets = self.directory / "assets"
        assets.mkdir()
        (assets / "index.html").write_text("asset index", encoding="utf-8")

        def verify_asset_routes(url, **_kwargs):
            with urlopen(urljoin(url, "assets/index.html"), timeout=2) as response:
                self.assertEqual(response.status, 200)
            for path in ("assets/", "assets"):
                with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                    urlopen(urljoin(url, path), timeout=2)
                self.assertEqual(error.exception.code, 404)
            return []

        with patch("browser_check.run_browser", side_effect=verify_asset_routes):
            check_browser(self.directory)

    def test_case_distinct_assets_follow_the_filesystem_without_overwriting(self):
        upper = self.directory / "Game.png"
        upper.write_text("test")
        case_sensitive = not (self.directory / "game.png").exists()
        with ZipFile(self.build, "w") as archive:
            archive.writestr("index.html", "<title>Test game</title>")
            archive.writestr("assets/Game.png", "first")
            archive.writestr("assets/game.png", "second")

        def verify_files(directory):
            self.assertEqual((directory / "assets/Game.png").read_text(), "first")
            self.assertEqual((directory / "assets/game.png").read_text(), "second")
            return successful_browser(directory)

        report = check_build(self.build, verify_files)
        unpack = report["groups"][0]["checks"][0]
        self.assertEqual(unpack["status"], "passed" if case_sensitive else "issue")

    def test_chromium_startup_failure_writes_json_and_returns_two_without_strict_flag(self):
        from playwright.async_api import Error

        self.write(["index.html"])
        output = self.directory / "report.json"
        driver = SimpleNamespace(chromium=SimpleNamespace(launch=AsyncMock(side_effect=Error("Cannot launch Chromium"))),
                                 stop=AsyncMock())
        with patch("browser_check.async_playwright", return_value=SimpleNamespace(start=AsyncMock(return_value=driver))):
            self.assertEqual(main([str(self.build), "--out", str(output)]), 2)
        driver.stop.assert_awaited_once()
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["execution_error"]["code"], "browser_startup")
        self.assertEqual(summary(report), (0, 5))

