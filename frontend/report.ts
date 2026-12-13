export const groups = {
  archive: 'Структура архива',
  resources: 'Загрузка ресурсов',
  javascript: 'Ошибки JavaScript',
  sdk: 'SDK и Game Ready',
} as const;

export type Group = keyof typeof groups;
export type Status = 'passed' | 'issue' | 'unverified';

export const statuses: Record<Status, string> = {
  passed: 'Пройдено',
  issue: 'Найдена проблема',
  unverified: 'Не удалось проверить',
};

export interface Finding {
  id: string;
  description: string;
  location: string | null;
  evidence: string;
  hint: string;
  timeline?: {
    action: string;
    elapsed_ms: number;
    screenshot?: { mime_type: 'image/jpeg'; elapsed_ms: number; data: string };
  };
}

export interface Check {
  id: string;
  description: string;
  status: Status;
  complete?: boolean;
  location: string | null;
  evidence: string;
  hint: string;
  findings: Finding[];
}

export interface GroupReport {
  id: Group;
  checks: Check[];
}

export interface Report {
  schema_version: 1;
  run_id: string;
  build_name: string;
  duration_ms: number | null;
  execution_error?: { code: string; message: string };
  groups: GroupReport[];
}

export const groupIds = Object.keys(groups) as Group[];

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isElapsed(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0;
}

function isTimeline(value: unknown): boolean {
  if (!isObject(value) || !isText(value.action) || !isElapsed(value.elapsed_ms)) return false;
  const screenshot = value.screenshot;
  return screenshot === undefined || (isObject(screenshot) &&
    screenshot.mime_type === 'image/jpeg' && isElapsed(screenshot.elapsed_ms) &&
    screenshot.elapsed_ms >= value.elapsed_ms && typeof screenshot.data === 'string' &&
    screenshot.data.length > 0 && screenshot.data.length <= 256_000 &&
    screenshot.data.length % 4 === 0 && /^[a-z0-9+/]+={0,2}$/i.test(screenshot.data));
}

function isFinding(value: unknown): value is Finding {
  return isObject(value) && isText(value.id) && isText(value.description) &&
    (value.location === null || isText(value.location)) &&
    isText(value.evidence) && isText(value.hint) &&
    (value.timeline === undefined || isTimeline(value.timeline));
}

function uniqueIds(entries: { id: string }[]): boolean {
  return new Set(entries.map(({ id }) => id)).size === entries.length;
}

function isCheck(value: unknown): value is Check {
  if (!isObject(value) || !isFinding(value) || !('status' in value) ||
      !('findings' in value)) return false;
  const { status, findings } = value;
  const complete = 'complete' in value ? value.complete : undefined;
  return (complete === undefined || typeof complete === 'boolean') &&
    !(complete === false && status === 'passed') &&
    !(complete === true && status === 'unverified') &&
    Array.isArray(findings) && findings.every(isFinding) && uniqueIds(findings) &&
    (status === 'issue' ? findings.length > 0 :
      (status === 'passed' || status === 'unverified') && findings.length === 0);
}

function isGroup(value: unknown): value is GroupReport {
  return isObject(value) && groupIds.some(id => value.id === id) &&
    Array.isArray(value.checks) && value.checks.length > 0 &&
    value.checks.every(isCheck) && uniqueIds(value.checks);
}

export function parseReport(value: unknown): Report {
  if (isObject(value) && value.schema_version === 1 &&
      isText(value.run_id) && isText(value.build_name) &&
      (value.duration_ms === null ||
        (typeof value.duration_ms === 'number' && Number.isFinite(value.duration_ms) &&
          value.duration_ms >= 0)) &&
      Array.isArray(value.groups) && value.groups.length === groupIds.length &&
      value.groups.every(isGroup) && uniqueIds(value.groups)) {
    const { run_id, build_name, duration_ms, groups, execution_error } = value;
    const report: Report = { schema_version: 1, run_id, build_name, duration_ms, groups };
    if (execution_error === undefined) return report;
    if (isObject(execution_error) && isText(execution_error.code) && isText(execution_error.message)) {
      report.execution_error = { code: execution_error.code, message: execution_error.message };
      return report;
    }
  }
  throw new Error('Сервер вернул отчёт в неподдерживаемом формате.');
}

export interface ComparedFinding {
  group: Group;
  checkId: string;
  finding: Finding;
}

function outcomes(report: Report): Map<string, Check> {
  return new Map(report.groups.flatMap(group => group.checks.map(check =>
    [JSON.stringify([group.id, check.id]), check] as const)));
}

function findingsWithKeys(group: Group, findings: Finding[]) {
  const occurrences = new Map<string, number>();
  return findings.map(finding => {
    if (group !== 'resources') return [finding.id, finding] as const;
    const url = finding.location?.split('#', 1)[0] ?? '';
    const start = url.indexOf('?');
    const query = start === -1 ? '' : url.slice(start + 1);
    // Stored browser IDs count occurrences across all query variants of a path.
    const family = /^(?:http_error|request_failed)\.[a-f0-9]{16}(?=\.[1-9]\d*$)/.exec(finding.id)?.[0];
    if (!family) return [JSON.stringify([finding.id, query]), finding] as const;
    const key = JSON.stringify([family, query]);
    const occurrence = (occurrences.get(key) ?? 0) + 1;
    occurrences.set(key, occurrence);
    return [JSON.stringify([family, query, occurrence]), finding] as const;
  });
}

// Chromium currently appends an occurrence number to a JS error fingerprint.
// Those numbers can shift when a different occurrence disappears.
function javascriptFamilies(findings: Finding[]) {
  const families = new Map<string, Finding[]>();
  for (const finding of findings) {
    const key = /^(js_error|unhandled_rejection)\.[a-f0-9]{16}(?=\.[1-9]\d*$)/.exec(finding.id)?.[0];
    if (!key) continue;
    const family = families.get(key) ?? [];
    family.push(finding);
    families.set(key, family);
  }
  return families;
}

interface AmbiguousFindings {
  previous: Finding[];
  current: Finding[];
}

export function compareReports(previous: Report, current: Report) {
  const ambiguous: AmbiguousFindings[] = [];
  const previousChecks = outcomes(previous);
  const currentChecks = outcomes(current);
  const excluded = new Map<string, Set<string>>();

  for (const group of previous.groups) {
    if (group.id !== 'javascript') continue;
    for (const check of group.checks) {
      const key = JSON.stringify([group.id, check.id]);
      const next = currentChecks.get(key);
      if (!next) continue;
      const currentFamilies = javascriptFamilies(next.findings);
      const ids = new Set<string>();
      for (const [family, oldFindings] of javascriptFamilies(check.findings)) {
        const newFindings = currentFamilies.get(family);
        if (!newFindings || Math.max(oldFindings.length, newFindings.length) < 2) continue;
        const newIds = new Set(newFindings.map(({ id }) => id));
        if (oldFindings.length === newIds.size && oldFindings.every(({ id }) => newIds.has(id))) {
          continue;
        }
        ambiguous.push({ previous: oldFindings, current: newFindings });
        for (const finding of [...oldFindings, ...newFindings]) ids.add(finding.id);
      }
      if (ids.size) excluded.set(key, ids);
    }
  }

  function difference(from: Report, other: Map<string, Check>) {
    const changed: ComparedFinding[] = [];
    const uncertain: ComparedFinding[] = [];
    const recurring: ComparedFinding[] = [];
    for (const { id: group, checks } of from.groups) {
      for (const check of checks) {
        const key = JSON.stringify([group, check.id]);
        const match = other.get(key);
        const uncertainIds = excluded.get(key);
        const knownKeys = new Set(findingsWithKeys(group, match?.findings ?? []).map(([id]) => id));
        for (const [findingKey, finding] of findingsWithKeys(group, check.findings)) {
          if (uncertainIds?.has(finding.id)) continue;
          const item = { group, checkId: check.id, finding };
          if (knownKeys.has(findingKey)) recurring.push(item);
          else if (!match || match.status === 'unverified' || match.complete === false) uncertain.push(item);
          else changed.push(item);
        }
      }
    }
    return { changed, uncertain, recurring };
  }

  const before = difference(previous, currentChecks);
  const after = difference(current, previousChecks);
  return {
    resolved: before.changed,
    added: after.changed,
    recurring: after.recurring,
    noLongerVerified: before.uncertain,
    newWithoutBaseline: after.uncertain,
    ambiguous,
  };
}

