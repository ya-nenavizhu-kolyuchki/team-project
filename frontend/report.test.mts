import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { compareReports, parseReport } from './report.ts';

function example(name: string) {
  return parseReport(JSON.parse(readFileSync(
    new URL(`./${name}.json`, import.meta.url), 'utf8',
  )));
}

test('demo reports identify two resolved findings and distinguish new findings in reverse', () => {
  const before = example('with-issues');
  const after = example('corrected');
  assert.deepEqual(compareReports(before, after).resolved.map(({ finding }) => finding.id),
    ['missing-badge', 'counter-init']);
  assert.equal(compareReports(after, before).added.length, 2);
});

test('a skipped check does not mark a previous problem as resolved', () => {
  const before = example('with-issues');
  const after = example('corrected');
  const check = after.groups.find(group => group.id === 'resources')!.checks[0];
  check.status = 'unverified';
  const diff = compareReports(before, after);
  assert.deepEqual(diff.noLongerVerified.map(({ finding }) => finding.id), ['missing-badge']);
  assert.equal(diff.resolved.length, 1);
  assert.equal(compareReports(after, before).newWithoutBaseline.length, 1);
});

test('a missing check in a completed group does not mark a problem as resolved', () => {
  const before = example('with-issues');
  const after = example('corrected');
  after.groups.find(group => group.id === 'resources')!.checks[0].id = 'resources.other';
  assert.equal(compareReports(before, after).noLongerVerified.length, 1);
});

test('evidence can change while the identified problem remains the same', () => {
  const before = example('with-issues');
  const after = structuredClone(before);
  after.groups[2].checks[0].findings[0].evidence = 'Стек изменился';
  const diff = compareReports(before, after);
  assert.equal(diff.recurring.length, 2);
  assert.equal(diff.added.length + diff.resolved.length, 0);
});

test('a different resource query is a different finding even when browser IDs match', () => {
  const before = example('with-issues');
  const sample = before.groups.find(group => group.id === 'resources')!.checks[0].findings[0];
  sample.id = 'http_error.148471c334e61892.1';
  sample.location = 'http://localhost:8000/image.png?variant=small';
  const after = structuredClone(before);
  const replacement = after.groups.find(group => group.id === 'resources')!.checks[0].findings[0];
  replacement.location = 'http://localhost:9000/image.png?variant=large';

  const diff = compareReports(before, after);
  assert.deepEqual(diff.resolved.map(({ finding }) => finding), [sample]);
  assert.deepEqual(diff.added.map(({ finding }) => finding), [replacement]);
});

test('reordered resource query variants match across temporary ports and occurrence IDs', () => {
  const before = example('with-issues');
  const after = structuredClone(before);
  for (const [report, port, queries] of [
    [before, 8000, ['?variant=small', '', '?variant=large']],
    [after, 9000, ['?variant=large', '?variant=small', '']],
  ] as const) {
    const check = report.groups.find(group => group.id === 'resources')!.checks[0];
    check.findings = queries.map((query, index) => ({
      ...check.findings[0],
      id: `http_error.148471c334e61892.${index + 1}`,
      location: `http://localhost:${port}/image.png${query}`,
    }));
  }

  const diff = compareReports(before, after);
  assert.equal(diff.recurring.filter(({ group }) => group === 'resources').length, 3);
  assert.equal(diff.added.length + diff.resolved.length, 0);
});

test('partial issue checks preserve findings without confirming absent findings in either direction', () => {
  const before = example('with-issues');
  const beforeCheck = before.groups[2].checks[0];
  beforeCheck.findings.push({ ...beforeCheck.findings[0], id: 'second-error' });
  const after = structuredClone(before);
  const afterCheck = after.groups[2].checks[0];
  afterCheck.findings.pop();
  afterCheck.complete = false;

  const parsed = parseReport(JSON.parse(JSON.stringify(after)));
  assert.equal(parsed.groups[2].checks[0].complete, false);
  const forward = compareReports(before, parsed);
  assert.equal(forward.resolved.length, 0);
  assert.ok(forward.recurring.some(({ finding }) => finding.id === 'counter-init'));
  assert.deepEqual(forward.noLongerVerified.map(({ finding }) => finding.id), ['second-error']);

  const reverse = compareReports(parsed, before);
  assert.equal(reverse.added.length, 0);
  assert.deepEqual(reverse.newWithoutBaseline.map(({ finding }) => finding.id), ['second-error']);

  afterCheck.complete = true;
  assert.deepEqual(compareReports(before, after).resolved.map(({ finding }) => finding.id), ['second-error']);
});

test('identical JS occurrence IDs recur even when report order changes', () => {
  const before = example('with-issues');
  const check = before.groups[2].checks[0];
  const ids = ['js_error.6f05ffbd8469b85e.1', 'js_error.6f05ffbd8469b85e.2'];
  check.findings = ids.map(id => ({ ...check.findings[0], id }));
  const reordered = structuredClone(before);
  reordered.groups[2].checks[0].findings.reverse();
  for (const after of [structuredClone(before), reordered]) {
    const diff = compareReports(before, after);
    assert.deepEqual(diff.ambiguous, []);
    assert.equal(diff.added.length + diff.resolved.length, 0);
    assert.deepEqual(
      diff.recurring.filter(({ group }) => group === 'javascript').map(({ finding }) => finding.id).sort(),
      ids,
    );
  }
});

test('shifted occurrence numbers do not identify which identical JS error disappeared', () => {
  const before = example('with-issues');
  const after = structuredClone(before);
  const sample = before.groups[2].checks[0].findings[0];
  const first = { ...sample, id: 'js_error.6f05ffbd8469b85e.1', evidence: '10:1 | Error: load failed' };
  const second = { ...sample, id: 'js_error.6f05ffbd8469b85e.2', evidence: '90:1 | Error: load failed' };
  before.groups[2].checks[0].findings = [first, second];
  after.groups[2].checks[0].findings = [{ ...second, id: first.id }];

  for (const [oldReport, newReport] of [[before, after], [after, before]]) {
    const diff = compareReports(oldReport, newReport);
    assert.equal(diff.resolved.length + diff.added.length, 0);
    assert.equal(diff.recurring.some(({ group }) => group === 'javascript'), false);
    assert.deepEqual(diff.ambiguous.map(item => [item.previous.length, item.current.length]),
      oldReport === before ? [[2, 1]] : [[1, 2]]);
  }
  assert.equal(compareReports(before, example('corrected')).resolved.filter(
    ({ group }) => group === 'javascript',
  ).length, 2);
});

test('report validation checks completeness type and status compatibility', () => {
  const report = example('corrected');
  const check = report.groups[2].checks[0];
  assert.throws(() => parseReport({ ...report, groups: report.groups.map(group =>
    group.id === 'javascript' ? { ...group, checks: [{ ...check, complete: 'false' }] } : group,
  ) }));
  check.complete = false;
  assert.throws(() => parseReport(report));
  check.status = 'unverified';
  assert.equal(parseReport(report).groups[2].checks[0].complete, false);
});

test('report validation rejects duplicate groups and inconsistent statuses', () => {
  const report = example('with-issues');
  assert.throws(() => parseReport({ ...report, groups: [...report.groups.slice(1), report.groups[1]] }));
  report.groups[1].checks[0].status = 'passed';
  assert.throws(() => parseReport(report));
});

test('timeline round-trips with a bounded JPEG and remains optional for legacy reports', () => {
  const report = example('with-issues');
  const finding = report.groups[2].checks[0].findings[0];
  finding.timeline = {
    action: 'Загрузка страницы',
    elapsed_ms: 100,
    screenshot: { mime_type: 'image/jpeg', elapsed_ms: 130, data: 'YWJj' },
  };
  const parsed = parseReport(JSON.parse(JSON.stringify(report)));
  assert.deepEqual(parsed.groups[2].checks[0].findings[0].timeline, finding.timeline);
  finding.timeline.screenshot!.elapsed_ms = 80;
  assert.throws(() => parseReport(report));
});

test('execution failure is preserved when a CLI report is reopened and exported', () => {
  const report = example('with-issues');
  report.execution_error = { code: 'browser_startup', message: 'Не удалось запустить Chromium.' };
  assert.deepEqual(parseReport(JSON.parse(JSON.stringify(report))).execution_error, report.execution_error);
});

