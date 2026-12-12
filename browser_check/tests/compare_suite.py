"""Cross-module regression tests. Run with python -m browser_check.tests.compare_suite TEAM_DIR."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

from .test_browser import inspect


def runtime(source, **options):
    return inspect(source, **options)["javascript.runtime"]


class ComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(sys.argv[1]).resolve()
        sys.path.insert(0, str(root / "game"))
        from verify import validate

        source = """<script>function fail() { throw Error('A') } fail()</script>
        <script>throw Error('B')</script><script>Promise.reject(Error('C'))</script>"""
        partial = """<script>function fail() { throw Error('A') } fail()</script>
        <script>setTimeout(()=>{throw Error('B')}, 5000)
        setTimeout(()=>Promise.reject(Error('C')), 5000)</script>"""
        checks = [
            runtime(source),
            runtime("\n\n\n    " + source),
            runtime(partial, timeout_seconds=3, observation_seconds=6),
        ]
        reports = []
        for i, check in enumerate(checks):
            report = json.loads((root / "frontend/corrected.json").read_bytes())
            report["run_id"] = str(i)
            next(g for g in report["groups"] if g["id"] == "javascript")["checks"] = [check]
            validate(report)
            reports.append(report)
        script = """
            import {parseReport, compareReports} from './frontend/report.ts';
            import {readFileSync} from 'node:fs';
            const [full, moved, partial] = JSON.parse(readFileSync(0,'utf8')).map(parseReport);
            const ids = (a,b) => Object.fromEntries(Object.entries(compareReports(a,b))
                .map(([key,items]) => [key, items.map(item => item.finding.id)]));
            console.log(JSON.stringify([ids(full,moved),ids(full,partial),ids(partial,full),
                partial.groups.find(g=>g.id==='javascript').checks[0]]));
        """
        raw = subprocess.check_output(["node", "--input-type=module", "-e", script],
                                      input=json.dumps(reports).encode(), cwd=root)
        cls.moved, cls.forward, cls.reverse, cls.partial = json.loads(raw)
        cls.ids = [f["id"] for f in checks[0]["findings"]]

    def test_partial_survives_validation(self):
        self.assertIs(self.partial["complete"], False)
        self.assertEqual(self.partial["status"], "issue")
        self.assertEqual([f["id"] for f in self.partial["findings"]], self.ids[:1])

    def test_move(self):
        self.assertEqual(len(self.ids), 3)
        self.assertCountEqual(self.moved["recurring"], self.ids)
        self.assertFalse(self.moved["added"] or self.moved["resolved"])

    def test_partial_second(self):
        self.assertEqual(self.forward["recurring"], self.ids[:1])
        self.assertCountEqual(self.forward["noLongerVerified"], self.ids[1:], self.forward)
        self.assertFalse(self.forward["resolved"])

    def test_partial_first(self):
        self.assertEqual(self.reverse["recurring"], self.ids[:1])
        self.assertCountEqual(self.reverse["newWithoutBaseline"], self.ids[1:], self.reverse)
        self.assertFalse(self.reverse["added"])


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1], verbosity=2)
