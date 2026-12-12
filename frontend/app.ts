import {
  compareReports, groupIds, groups, parseReport, statuses, type ComparedFinding,
  type Finding, type Group, type GroupReport, type Report, type Status,
} from './report.ts';
import { demoForFile, runExample, sdkExamples, uploadBuild, type Demo, type Progress } from './transport.ts';

function get<T extends HTMLElement>(id: string): T {
  return document.getElementById(id) as T;
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, text = '', className = '',
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

const form = get<HTMLFormElement>('upload-form');
const input = get<HTMLInputElement>('build');
const reportInput = get<HTMLInputElement>('report-file');
const submit = get<HTMLButtonElement>('submit');
const error = get('error');
const announcement = get('announcement');
const progress = get('progress');
const reportSection = get('report');
const comparison = get('comparison');
const isDemo = document.documentElement.dataset.mode !== 'api';
if (isDemo) {
  const list = get('sdk-examples');
  for (const [example, title] of Object.entries(sdkExamples)) {
    const row = el('li');
    const open = el('button', title, 'button');
    open.type = 'button';
    open.dataset.example = example;
    const zip = el('a', 'Скачать ZIP');
    zip.href = `./examples/${example}.zip`;
    zip.download = '';
    zip.setAttribute('aria-label', `Скачать ZIP. ${title}`);
    row.append(open, zip);
    list.append(row);
  }
}
const exampleButtons = document.querySelectorAll<HTMLButtonElement>('[data-example]');
const statusNodes = new Map<Group, HTMLElement>();
let current: Report | undefined;
let running = false;

get('mode').textContent = isDemo ? 'Демо · сохранённые отчёты' : 'Локальная проверка';
get('examples').hidden = !isDemo;

for (const id of groupIds) {
  const row = el('li');
  const label = el('span', 'Ожидает запуска', 'status');
  row.append(el('strong', groups[id]), label);
  progress.append(row);
  statusNodes.set(id, label);
}

function showGroup(group: Group, text: string, style = '') {
  const label = statusNodes.get(group);
  if (!label) return;
  label.textContent = text;
  label.className = `status ${style}`;
}

function groupStatus(group: GroupReport): Status {
  if (group.checks.some(check => check.status === 'issue')) return 'issue';
  if (group.checks.some(check => check.status === 'unverified')) return 'unverified';
  return 'passed';
}

function detailsFor(record: Finding, includeEvidence = true): HTMLElement {
  const list = el('dl');
  const fields = [
    ['Идентификатор', record.id],
    ['Файл или URL', record.location ?? 'Не указан'],
    ...(record.timeline ? [
      ['Этап', record.timeline.action],
      ['Время сбоя', `+${record.timeline.elapsed_ms} мс от начала запуска`],
    ] : []),
    ...(includeEvidence ? [['Доказательство', record.evidence]] : []),
    ['Как исправить', record.hint],
  ];
  for (const [label, value] of fields) list.append(el('dt', label), el('dd', value));
  return list;
}

function evidenceFor(finding: Finding): HTMLElement {
  const details = el('details', '', 'finding-evidence');
  details.append(el('summary', 'Доказательство'), detailsFor(finding));
  const timeline = finding.timeline;
  const screenshot = timeline?.screenshot;
  if (timeline && screenshot) {
    const frame = el('figure');
    const picture = el('img');
    picture.src = `data:image/jpeg;base64,${screenshot.data}`;
    picture.alt = 'Экран игры после обнаружения сбоя';
    picture.loading = 'lazy';
    frame.append(picture, el('figcaption', `Кадр снят через ${screenshot.elapsed_ms - timeline.elapsed_ms} мс после обнаружения сбоя.`));
    details.append(frame);
  } else if (timeline) {
    details.append(el('p', 'Скриншот недоступен.', 'meta'));
  }
  return details;
}

function downloadReport(report: Report) {
  const blob = new Blob([JSON.stringify(report, null, 2) + '\n'], {
    type: 'application/json',
  });
  const url = URL.createObjectURL(blob);
  const a = el('a');
  a.href = url;
  a.download = `report-${report.run_id.replace(/[^\w-]/g, '_')}.json`;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

function showReport(report: Report) {
  const header = el('div', '', 'report-header');
  const identity = el('div');
  const heading = el('h2', 'Отчёт о проверке');
  heading.id = 'report-title';
  const duration = report.duration_ms === null ? '' :
    ` · ${new Intl.NumberFormat('ru', { maximumFractionDigits: 2 }).format(report.duration_ms / 1000)} с`;
  identity.append(heading, el('p', `${report.build_name}${duration}`, 'meta'));
  const save = el('button', 'Скачать JSON', 'button');
  save.addEventListener('click', () => downloadReport(report));
  header.append(identity, save);

  const checks = groupIds.flatMap(id => report.groups.find(group => group.id === id)?.checks ?? []);
  const summary = el('div', '', 'summary');
  const findings = checks.reduce((sum, check) => sum + check.findings.length, 0);
  summary.append(
    el('span', `Проверок пройдено: ${checks.filter(check => check.status === 'passed').length}`, 'status passed'),
    el('span', `Найдено проблем: ${findings}`, 'status issue'),
    el('span', `Не проверено: ${checks.filter(check => check.status === 'unverified').length}`, 'status unverified'),
  );
  const partial = checks.filter(check => check.status === 'issue' && check.complete === false).length;
  if (partial) summary.append(el('span', `Проверено частично: ${partial}`, 'status unverified'));

  reportSection.replaceChildren(header, summary);
  if (report.execution_error) {
    reportSection.append(el('p', report.execution_error.message, 'error'));
  }
  for (const id of groupIds) {
    const group = report.groups.find(item => item.id === id);
    if (!group) continue;
    const status = groupStatus(group);
    showGroup(id, statuses[status], status);
    const section = el('section', '', 'result-group');
    section.append(el('h3', groups[id]));
    for (const check of group.checks) {
      const row = el('details');
      row.open = check.status !== 'passed';
      const label = el('summary', check.description);
      label.append(el('span', statuses[check.status], `status ${check.status}`));
      if (check.status === 'issue' && check.complete === false) {
        label.append(el('span', 'Проверка неполная', 'status unverified'));
      }
      row.append(label);
      if (id === 'sdk' && check.status === 'unverified') {
        const note = el('div', '', 'sdk-note');
        note.append(el('strong', 'Ограничение проверки SDK'), el('p', check.evidence));
        row.append(note);
      }
      row.append(detailsFor(check, !(id === 'sdk' && check.status === 'unverified')));
      for (const finding of check.findings) {
        const card = el('div', '', 'finding');
        card.append(el('strong', finding.description), evidenceFor(finding));
        row.append(card);
      }
      section.append(row);
    }
    reportSection.append(section);
  }
  reportSection.hidden = false;
}

function showComparison(previous: Report, report: Report) {
  const heading = el('h2', 'Что изменилось');
  heading.id = 'comparison-title';
  const diff = compareReports(previous, report);
  comparison.replaceChildren(
    heading,
    el('p', `${previous.build_name} → ${report.build_name}`, 'meta'),
  );
  const categories: [string, ComparedFinding[], string, boolean?][] = [
    ['Исправлено', diff.resolved, 'passed'],
    ['Появилось', diff.added, 'issue', true],
    ['Не удалось перепроверить', diff.noLongerVerified, 'unverified'],
    ['Осталось', diff.recurring, 'issue'],
    ['Найдено без полной предыдущей проверки', diff.newWithoutBaseline, 'unverified', true],
  ];
  const highlights = el('div', '', 'summary');
  for (const [title, rows, style] of categories) {
    highlights.append(el('span', `${title} · ${rows.length}`, `status ${style}`));
  }
  comparison.append(highlights);
  for (const [title, rows, , showEvidence] of categories) {
    if (rows.length === 0) continue;
    comparison.append(el('h3', title));
    const list = el('ul');
    for (const { group, finding } of rows) {
      const place = finding.location ? ` (${finding.location})` : '';
      const item = el('li', `${groups[group]} · ${finding.description}${place}`);
      if (showEvidence) {
        const evidence = evidenceFor(finding);
        evidence.querySelector('summary')!.textContent = 'Показать доказательство';
        item.append(evidence);
      }
      list.append(item);
    }
    comparison.append(list);
  }
  if (diff.ambiguous.length) {
    comparison.append(el('h3', 'Одинаковые ошибки JavaScript'));
    comparison.append(el('p', 'Какой именно вызов изменился, по отчётам определить нельзя.', 'meta'));
    const list = el('ul');
    for (const { previous: oldFindings, current: newFindings } of diff.ambiguous) {
      const { location, description } = newFindings[0];
      const place = location ? ` (${location})` : '';
      list.append(el('li', `${description}${place}. Было зафиксировано ${oldFindings.length}, теперь ${newFindings.length}.`));
    }
    comparison.append(list);
  }
  comparison.hidden = false;
}

function setRunning(value: boolean) {
  running = value;
  input.disabled = value;
  reportInput.disabled = value;
  submit.disabled = value || !input.files?.length;
  for (const button of exampleButtons) button.disabled = value;
}

function showError(message: string) {
  error.textContent = message;
  error.hidden = false;
}

function acceptReport(report: Report) {
  showReport(report);
  if (current) showComparison(current, report);
  if (report.execution_error) {
    if (current) {
      comparison.append(el('p', 'После сбоя предыдущая сборка сохранена как база для следующего сравнения.', 'meta'));
    }
    announcement.textContent = report.execution_error.message;
    return;
  }
  current = report;
  announcement.textContent = `Отчёт для ${report.build_name} готов.`;
}

reportInput.addEventListener('change', async () => {
  const file = reportInput.files?.[0];
  if (!file || running) return;
  error.hidden = true;
  setRunning(true);
  try {
    if (file.size > 10 * 1024 * 1024) throw new Error('Лимит файла — 10 МБ.');
    acceptReport(parseReport(JSON.parse(await file.text())));
  } catch (reason) {
    const message = reason instanceof SyntaxError ? 'Файл не содержит корректный JSON.' :
      reason instanceof Error ? reason.message : '';
    showError(`Не удалось открыть отчёт. ${message}`.trim());
  } finally {
    reportInput.value = '';
    setRunning(false);
  }
});

async function start(name: string, request: (progress: Progress) => Promise<Report>) {
  if (running) return;
  error.hidden = true;
  setRunning(true);
  for (const id of groupIds) showGroup(id, 'В очереди');
  announcement.textContent = `Запущена проверка ${name}.`;
  try {
    const report = await request((group, phase) => {
      showGroup(group, phase === 'running' ? 'Проверяем' : 'Завершено',
        phase === 'running' ? 'running' : '');
    });
    acceptReport(report);
  } catch (reason) {
    for (const id of groupIds) showGroup(id, 'Отчёт не получен', 'unverified');
    const message = reason instanceof Error ? reason.message : 'Неизвестная ошибка.';
    showError(`Проверку не удалось завершить. ${message}`);
  } finally {
    setRunning(false);
  }
}

input.addEventListener('change', () => {
  get('file-name').textContent = input.files?.[0]?.name ?? 'Файл ещё не выбран';
  submit.disabled = running || !input.files?.length;
  error.hidden = true;
});

form.addEventListener('submit', event => {
  event.preventDefault();
  const file = input.files?.[0];
  if (!file || running) return;
  if (!file.name.toLowerCase().endsWith('.zip') || file.size === 0) {
    showError('Выберите непустой ZIP-архив.');
    return;
  }
  if (!isDemo) {
    void start(file.name, update => uploadBuild(file, update));
    return;
  }
  const example = demoForFile(file.name);
  if (example === undefined) {
    showError('В деморежиме загрузите ZIP из списка примеров ниже.');
    return;
  }
  void start(file.name, update => runExample(example, update));
});

for (const button of exampleButtons) {
  button.addEventListener('click', () => {
    const example = button.dataset.example as Demo;
    void start(`${example}.zip`, update => runExample(example, update));
  });
}
