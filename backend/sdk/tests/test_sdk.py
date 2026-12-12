import json
import subprocess
import unittest
from pathlib import Path

from backend.sdk.report import sdk_group


class SDKTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = Path(__file__).with_name("scenarios.cjs")
        cls.snapshots = json.loads(subprocess.check_output(["node", str(script)]))

    def test_scenarios(self):
        for name, statuses in {
            "missing": ["unverified"] * 3,
            "no-ready": ["passed", "passed", "unverified"],
            "ok": ["passed"] * 3,
            "init-error": ["passed", "issue", "unverified"],
            "external": ["passed", "unverified", "unverified"],
            "forward": ["passed"] * 3,
        }.items():
            with self.subTest(name=name):
                checks = sdk_group(self.snapshots[name])["checks"]
                self.assertEqual([c["status"] for c in checks], statuses)
                for check in checks:
                    self.assertEqual(bool(check["findings"]), check["status"] == "issue")
                    self.assertEqual("Тестовый адаптер" in check["evidence"],
                                     name in {"ok", "no-ready", "init-error"})

    def test_timeout(self):
        checks = sdk_group(self.snapshots["no-ready"], reason="Таймаут 5 с.")["checks"]
        self.assertIn("Таймаут 5 с.", checks[2]["evidence"])
        self.assertNotIn("Таймаут", checks[1]["evidence"])

    def test_skipped(self):
        for check in sdk_group(location=None, reason="Нет index.html")["checks"]:
            self.assertEqual(check["status"], "unverified")
            self.assertIn("Нет index.html", check["evidence"])
