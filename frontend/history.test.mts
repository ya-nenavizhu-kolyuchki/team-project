import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFileSync } from 'node:fs';
import { previousVersion, totals, type Run } from './history.ts';
import { parseReport } from './report.ts';

function run(project: string): Run {
  const report = parseReport(JSON.parse(readFileSync(new URL('./with-issues.json', import.meta.url), 'utf8')));
  return { project, report, savedAt: 0, source: 'JSON' };
}

test('baseline stays within one project and skips failed starts', () => {
  const failure = run('a');
  failure.report.execution_error = { code: 'launch', message: 'No browser' };
  const rows = [run('a'), failure, run('b'), run('a'), run('a')];
  assert.equal(previousVersion(rows, 0), 3);
  assert.equal(previousVersion(rows, 2), -1);
  assert.equal(previousVersion(rows, 3), 4);
  assert.equal(previousVersion(rows, 4), -1);
});

test('partial checks keep findings and count as incomplete', () => {
  const { report } = run('a');
  const before = totals(report);
  report.groups.find(g => g.id === 'javascript')!.checks[0].complete = false;
  assert.deepEqual(totals(report), { issues: 2, incomplete: before.incomplete + 1 });
});
