from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from check_build import BROWSER_GROUPS, check_build, main, result, summary


def successful_browser(directory):
    assert (directory / "index.html").is_file()
    return [dict(id=group, checks=[result(ident, label, "OK") for ident, label in checks])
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
        self.assertEqual(report["groups"][0]["checks"][0]["findings"][0]["id"], "invalid-zip")
        self.write(["index.html"])
        with patch("check_build.MAX_BYTES", 0):
            report = check_build(self.build, successful_browser)
        self.assertEqual(report["groups"][0]["checks"][0]["findings"][0]["id"], "size-exceeded")
