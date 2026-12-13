import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

from generate import compile_game, variant, write_zip
from scenarios import CASES, SIZES
from verify import EXPECTED, compare, read_report, validate

cases = {case['id']: case for case in CASES}


class BuildTests(unittest.TestCase):
    def test_archives(self):
        base = compile_game()
        self.assertEqual(len(cases), 20)
        self.assertEqual(variant(base, 'A01'), variant(base, 'F02'))
        self.assertIn(b'data-scenario="init-error"', variant(base, 'E02')['index.html'])
        self.assertNotIn('js/sdk-mock.js', variant(base, 'E01'))
        with tempfile.TemporaryDirectory() as tmp:
            for key, case in cases.items():
                with self.subTest(key=key):
                    path = Path(tmp) / case['archive']
                    write_zip(path, variant(base, key), SIZES.get(key))
                    with ZipFile(path) as archive:
                        self.assertIsNone(archive.testzip())
                        names = archive.namelist()
                        indexes = [n for n in names if Path(n).name == 'index.html']
                        expected = {'B01': [], 'B02': ['game/index.html']}
                        self.assertEqual(indexes, expected.get(key, ['index.html']))
                        self.assertEqual(any(' ' in name for name in names), key == 'B03')
                        self.assertEqual(any(not n.isascii() for n in names), key in ('B04', 'F01'))
                        if key in SIZES:
                            size = sum(f.file_size for f in archive.infolist())
                            self.assertEqual(size, 100_000_000 + (key == 'B06'))


class ReportTests(unittest.TestCase):
    def test_root_index_required(self):
        self.assertEqual(cases['B01']['expected']['groups'], cases['B02']['expected']['groups'])
        for key in ('B01', 'B02'):
            with self.subTest(key=key):
                report = deepcopy(cases[key]['expected'])
                groups = validate(report)
                archive = groups.pop('archive')['checks']
                index = archive[0]
                self.assertEqual((index['id'], index['status']), ('archive.index', 'issue'))
                for group in groups.values():
                    for check in group['checks']:
                        self.assertEqual(check['status'], 'unverified')
                archive.extend(dict(index, id=ident, status='passed', findings=[])
                               for ident in ('archive.unpack', 'archive.names'))
                self.assertEqual(compare(cases[key], report, Counter()), [])
                index['id'], archive[-1]['id'] = archive[-1]['id'], index['id']
                self.assertTrue(compare(cases[key], report, Counter()))

    def test_references(self):
        self.assertEqual(json.loads(EXPECTED.read_text(encoding='utf-8')), CASES)
        for case in CASES:
            with self.subTest(key=case['id']):
                self.assertEqual(compare(case, case['expected'], Counter()), [])

    def test_sdk_init_and_ready_are_independent(self):
        report = deepcopy(cases['E02']['expected'])
        sdk = validate(report)['sdk']['checks']
        self.assertEqual([c['status'] for c in sdk], ['passed', 'issue', 'unverified'])
        sdk[-1]['status'] = 'passed'
        counts = Counter()
        self.assertTrue(compare(cases['E02'], report, counts))
        self.assertEqual(counts['missed_unverified'], 1)
        self.assertEqual(counts['tp'], 1)

    def test_actual_evidence(self):
        report = deepcopy(cases['F01']['expected'])
        groups = validate(report)
        resource = groups['resources']['checks'][0]['findings'][0]
        resource.update(id='another-id', location='http://localhost:9000/assets/cactus.png?v=7')
        report['groups'].reverse()
        self.assertEqual(compare(cases['F01'], report, Counter()), [])
        resource['evidence'] = 'HTTP 403'
        counts = Counter()
        self.assertTrue(compare(cases['F01'], report, counts))
        self.assertEqual((counts['tp'], counts['fp'], counts['fn']), (3, 1, 1))

    def test_partial_check_keeps_findings_but_fails_full_scenario(self):
        case = cases['C01']
        report = deepcopy(case['expected'])
        report['run_id'] = 'run-C01'
        report['groups'][1]['checks'][0]['complete'] = False
        counts = Counter()
        self.assertIn('resources: частичная проверка с находками (1)', compare(case, report, counts))
        self.assertEqual((counts['tp'], counts['fp'], counts['fn']), (1, 0, 0))
        self.assertEqual(counts['unexpected_partial'], 1)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'partial.json'
            path.write_text(json.dumps(report), encoding='utf-8')
            cmd = [sys.executable, EXPECTED.with_name('verify.py'), '--reports', tmp, '--scenario', 'C01']
            result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 1)
            self.assertIn('TP 1, FP 0, FN 0', result.stdout)
            self.assertIn('Частичные проверки с находками: ожидаемых 0, неожиданных 1', result.stdout)

    def test_invalid_reports(self):
        for change in (
            lambda r: r.update(duration_ms=-1),
            lambda r: r.update(schema_version=True),
            lambda r: r['groups'].pop(),
            lambda r: r['groups'][0].update(checks=[]),
            lambda r: r['groups'][3]['checks'].append(r['groups'][3]['checks'][0]),
            lambda r: r['groups'][1]['checks'][0].update(status='unverified'),
            lambda r: r['groups'][1]['checks'][0].update(findings=[]),
            lambda r: r['groups'][1]['checks'][0].update(complete='false'),
            lambda r: r['groups'][3]['checks'][-1].update(complete=True),
            lambda r: r['groups'][2]['checks'][0].update(status='failed'),
        ):
            report = deepcopy(cases['F01']['expected'])
            change(report)
            with self.assertRaises(ValueError):
                validate(report)

    def test_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report-random.ndjson'
            progress = '{"type":"progress","group":"archive","phase":"running"}\n'
            path.write_text(progress)
            with self.assertRaises(ValueError):
                read_report(path)
            first = dict(cases['F01']['expected'], run_id='run-F01')
            event = dict(type='report', report=first)
            path.write_text(progress + json.dumps(event) + '\n')
            other = Path(tmp) / 'another.json'
            other.write_text(json.dumps(dict(cases['F02']['expected'], run_id='run-F02', duration_ms=70)))
            cmd = [sys.executable, EXPECTED.with_name('verify.py'), '--reports', tmp, '--scenario', 'F01', 'F02']
            self.assertIn('70.0 мс', subprocess.check_output(cmd, text=True))
            other.write_text(json.dumps(first))
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 1)

    def test_exported_reference_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'reference.json'
            path.write_text(json.dumps(cases['F01']['expected']))
            cmd = [sys.executable, EXPECTED.with_name('verify.py'), '--reports', tmp, '--scenario', 'F01']
            result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 1)
            self.assertIn('эталон', result.stdout)


if __name__ == '__main__':
    unittest.main()

