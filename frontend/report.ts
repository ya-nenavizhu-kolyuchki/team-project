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
}

export interface Check {
  id: string;
  description: string;
  status: Status;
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
  groups: GroupReport[];
}

export const groupIds = Object.keys(groups) as Group[];

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isFinding(value: unknown): value is Finding {
  return isObject(value) && isText(value.id) && isText(value.description) &&
    (value.location === null || isText(value.location)) &&
    isText(value.evidence) && isText(value.hint);
}

function uniqueIds(entries: { id: string }[]): boolean {
  return new Set(entries.map(({ id }) => id)).size === entries.length;
}

function isCheck(value: unknown): value is Check {
  if (!isObject(value) || !isFinding(value) || !('status' in value) ||
      !('findings' in value)) return false;
  const { status, findings } = value;
  return Array.isArray(findings) && findings.every(isFinding) && uniqueIds(findings) &&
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
    const { run_id, build_name, duration_ms, groups } = value;
    return { schema_version: 1, run_id, build_name, duration_ms, groups };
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

export function compareReports(previous: Report, current: Report) {
  function difference(from: Report, to: Report) {
    const other = outcomes(to);
    const changed: ComparedFinding[] = [];
    const uncertain: ComparedFinding[] = [];
    const recurring: ComparedFinding[] = [];
    for (const { id: group, checks } of from.groups) {
      for (const check of checks) {
        const match = other.get(JSON.stringify([group, check.id]));
        const knownIds = new Set(match?.findings.map(({ id }) => id));
        for (const finding of check.findings) {
          const item = { group, checkId: check.id, finding };
          if (knownIds.has(finding.id)) recurring.push(item);
          else if (!match || match.status === 'unverified') uncertain.push(item);
          else changed.push(item);
        }
      }
    }
    return { changed, uncertain, recurring };
  }

  const before = difference(previous, current);
  const after = difference(current, previous);
  return {
    resolved: before.changed,
    added: after.changed,
    recurring: after.recurring,
    noLongerVerified: before.uncertain,
    newWithoutBaseline: after.uncertain,
  };
}
