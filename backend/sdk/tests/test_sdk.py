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

    def test_timing(self):
        checks = sdk_group(self.snapshots["time-delay"])["checks"]
        for check, time in zip(checks, [12, 18, 876]):
            self.assertIn(f"{time} мс", check["evidence"])
        self.assertIn("143 мс", checks[1]["evidence"])
        self.assertIn("733 мс после init", checks[2]["evidence"])

    def test_no_call_vs_pending(self):
        idle = sdk_group(self.snapshots["time-idle"])["checks"]
        self.assertIn("не наблюдался", idle[1]["evidence"])
        pending = sdk_group(self.snapshots["time-pending"], reason="Таймаут")["checks"]
        self.assertIn("Незавершённых Promise — 1", pending[1]["evidence"])
        self.assertIn("10000 мс", pending[2]["evidence"])
        self.assertIn("Таймаут", pending[2]["evidence"])
        self.assertEqual([x["status"] for x in pending], ["passed", "unverified", "unverified"])

    def test_retry(self):
        init = sdk_group(self.snapshots["time-retry"])["checks"][1]
        self.assertEqual(init["status"], "passed")
        self.assertLess(init["evidence"].index("offline"), init["evidence"].index("init №2"))

    def test_same_object_not_wrapped_twice(self):
        checks = sdk_group(self.snapshots["time-repeat"])["checks"]
        for check in checks[1:]:
            self.assertEqual(check["status"], "passed")
            self.assertIn("Всего вызовов — 2", check["evidence"])
        self.assertIn("через 50 мс после init", checks[2]["evidence"])

    def test_bounded_history(self):
        snapshot = self.snapshots["time-many"]
        self.assertEqual(len(snapshot["events"]), 16)
        ready = sdk_group(snapshot)["checks"][2]
        self.assertIn("сокращён", ready["evidence"])
        self.assertIn("ready №101", ready["evidence"])
