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

test('report validation rejects duplicate groups and inconsistent statuses', () => {
  const report = example('with-issues');
  assert.throws(() => parseReport({ ...report, groups: [...report.groups.slice(1), report.groups[1]] }));
  report.groups[1].checks[0].status = 'passed';
  assert.throws(() => parseReport(report));
});
