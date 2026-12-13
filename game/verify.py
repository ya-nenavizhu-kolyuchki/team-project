"""Compare exported v1 reports with the test builds, independently of export filenames."""
import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

from scenarios import GROUPS, SDK_CHECKS

EXPECTED = Path(__file__).with_name('expected-results.json')


def text(value):
    return isinstance(value, str) and bool(value.strip())


def by_id(items, field):
    if not isinstance(items, list):
        raise ValueError(f'{field}: ожидается массив')
    result = {}
    for item in items:
        if not isinstance(item, dict) or not text(item.get('id')) or item['id'] in result:
            raise ValueError(f'{field}: отсутствует или повторяется id')
        result[item['id']] = item
    return result


def validate(report):
    if not isinstance(report, dict) or type(report.get('schema_version')) is not int or report['schema_version'] != 1:
        raise ValueError('Ожидается отчёт schema_version 1')
    if not text(report.get('run_id')) or not text(report.get('build_name')):
        raise ValueError('Нужны run_id и build_name')
    ms = report['duration_ms']
    if ms is not None and (type(ms) not in (int, float) or not math.isfinite(ms) or ms < 0):
        raise ValueError('Некорректное duration_ms')
    groups = by_id(report['groups'], 'groups')
    if set(groups) != set(GROUPS):
        raise ValueError('Нужны четыре группы: ' + ', '.join(GROUPS))
    for group in groups.values():
        checks = by_id(group['checks'], 'checks')
        if not checks:
            raise ValueError(f"{group['id']}: нет проверок")
        for check in checks.values():
            findings = by_id(check['findings'], 'findings')
            status = check['status']
            if status not in ('passed', 'issue', 'unverified') or (status == 'issue') != bool(findings):
                raise ValueError(f"{check['id']}: несовместимые status и findings")
            complete = check.get('complete')
            if ('complete' in check and type(complete) is not bool
                    or complete is False and status == 'passed'
                    or complete is True and status == 'unverified'):
                raise ValueError(f"{check['id']}: несовместимые status и complete")
            for item in [check, *findings.values()]:
                if not all(text(item.get(k)) for k in ('description', 'evidence', 'hint')):
                    raise ValueError(f"{item['id']}: нужны description, evidence и hint")
                if item['location'] is not None and not text(item['location']):
                    raise ValueError(f"{item['id']}: некорректный location")
    return groups


def matches(group, want, got):
    if group == 'sdk':
        return want['id'] == got['id']
    # Browser URLs, ports and stack frames change between runs.
    evidence = got['evidence']
    location = unquote(re.split(r'[?#]', got['location'] or '')[0])
    if group == 'resources':
        path = '/' + want['location'].lstrip('/')
        return ('/' + location.lstrip('/')).endswith(path) and bool(re.search(r'\b404\b', evidence))
    if group == 'javascript':
        return want['evidence'] in evidence
    if want['location']:
        path = want['location']
        return location.lstrip('/') == path or path in unquote(evidence)
    return want['id'] == got['id'] or want['evidence'] in evidence


def compare(case, report, counts):
    actual = validate(report)
    if report['build_name'] != case['archive']:
        raise ValueError('Отчёт относится к другому архиву')
    differences = []

    def compare_checks(name, group, expected, checks):
        statuses = {check['status'] for check in checks}
        want = expected['status']
        skipped = sum(c['status'] == 'unverified' for c in checks)
        if skipped:
            counts['expected_unverified' if want == 'unverified' else 'unexpected_unverified'] += skipped
        elif want == 'unverified':
            counts['missed_unverified'] += 1
        if statuses != {want} and not (want == 'issue' and statuses == {'passed', 'issue'}):
            differences.append(f"{name}: {', '.join(sorted(statuses)) or 'нет проверки'} вместо {want}")

        partial = sum(c['status'] == 'issue' and c.get('complete') is False for c in checks)
        if expected['status'] == 'issue' and expected.get('complete') is False:
            if partial:
                counts['expected_partial'] += partial
            else:
                counts['missed_partial'] += 1
                differences.append(f'{name}: ожидалась частичная проверка с находками')
        elif partial:
            counts['unexpected_partial'] += partial
            differences.append(f'{name}: частичная проверка с находками ({partial})')

        remaining = [(c['id'], f) for c in checks for f in c['findings']]
        for problem in expected['findings']:
            match = next(((key, f) for key, f in remaining
                          if (expected['id'] != 'archive.index' or key == 'archive.index')
                          and matches(group, problem, f)), None)
            if match is None:
                counts['fn'] += 1
                differences.append(f"пропущено {problem['id']}")
            else:
                counts['tp'] += 1
                remaining.remove(match)
        counts['fp'] += len(remaining)
        differences.extend(f"лишнее {key}/{f['id']}" for key, f in remaining)

    for group in case['expected']['groups']:
        name = group['id']
        checks = actual[name]['checks']
        if name != 'sdk':
            compare_checks(name, name, group['checks'][0], checks)
            continue
        sdk = by_id(checks, 'sdk')
        for expected in group['checks']:
            key = expected['id']
            compare_checks(key, name, expected, [sdk[key]] if key in sdk else [])
        for key in sdk.keys() - set(SDK_CHECKS):
            differences.append(f'лишняя проверка SDK {key}')
            counts['fp'] += len(sdk[key]['findings'])
    return differences


def read_report(path):
    raw = path.read_text(encoding='utf-8')
    if path.suffix == '.json':
        return json.loads(raw)
    last = None
    for line in raw.splitlines():
        event = json.loads(line)
        if last is not None or not isinstance(event, dict):
            raise ValueError('Некорректный поток NDJSON')
        if event['type'] == 'error':
            raise ValueError(event['message'])
        if event['type'] == 'report':
            last = event['report']
        elif event['type'] != 'progress' or event['group'] not in GROUPS or event['phase'] not in ('running', 'finished'):
            raise ValueError('Некорректное событие прогресса')
    if last is None:
        raise ValueError('Нет финального отчёта NDJSON')
    return last


def rate(numerator, denominator):
    return f'{numerator / denominator:.2%}' if denominator else '—'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--reports', type=Path, required=True)
    parser.add_argument('--scenario', nargs='+', help='Проверить только указанные ID')
    args = parser.parse_args()
    cases = by_id(json.loads(EXPECTED.read_text(encoding='utf-8')), 'cases')
    selected = args.scenario or list(cases)
    if set(selected) - cases.keys() or len(set(selected)) != len(selected):
        parser.error('Неизвестный или повторный ID сценария')
    if not args.reports.is_dir():
        parser.error('Не найдена папка с отчётами')

    reports = {}
    errors = 0
    for path in sorted(args.reports.iterdir()):
        if path.suffix not in ('.json', '.ndjson'):
            continue
        try:
            report = read_report(path)
            if not isinstance(report, dict) or not text(report.get('build_name')):
                raise ValueError('Нет build_name')
            if isinstance(report.get('run_id'), str) and report['run_id'].startswith('expected-'):
                raise ValueError('Получен эталон. Нужен отчёт реальной проверки ZIP.')
            reports.setdefault(report['build_name'], []).append(report)
        except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
            print(f'{path.name}: ошибка отчёта {error}')
            errors += 1

    counts = Counter()
    times = []
    for key in selected:
        case = cases[key]
        found = reports.get(case['archive'], [])
        if len(found) != 1:
            print(key, 'несколько отчётов' if found else 'нет отчёта')
            continue
        report = found[0]
        try:
            differences = compare(case, report, counts)
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            print(f'{key}: ошибка отчёта {error}')
            continue
        if report['duration_ms'] is not None:
            times.append(report['duration_ms'])
        counts['read'] += 1
        counts['matched'] += not differences
        print(key, ', '.join(differences) or 'OK')

    tp, fp, fn = counts['tp'], counts['fp'], counts['fn']
    print(f"Совпало {counts['matched']}/{len(selected)}, получено отчётов {counts['read']}")
    print(f'TP {tp}, FP {fp}, FN {fn}, Precision {rate(tp, tp + fp)}, Recall {rate(tp, tp + fn)}')
    print(f"Unverified: ожидаемых {counts['expected_unverified']}, неожиданных {counts['unexpected_unverified']}, "
          f"пропущенных {counts['missed_unverified']}")
    print(f"Частичные проверки с находками: ожидаемых {counts['expected_partial']}, "
          f"неожиданных {counts['unexpected_partial']}, пропущенных {counts['missed_partial']}")
    if times:
        print(f'Среднее время {sum(times) / len(times):.1f} мс, общее {sum(times):g} мс ({len(times)} замеров)')
    else:
        print('Нет замеров времени')
    return int(bool(errors) or counts['matched'] != len(selected))


if __name__ == '__main__':
    raise SystemExit(main())

