import { openHistory, previousVersion, readProjects, readRuns, save, totals,
  type Project, type Run } from './history.ts';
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

function evidenceFor(finding: Finding, label = 'Доказательство', onScreenshotLoad?: () => void): HTMLElement {
  const block = el('div');
  const details = el('details', '', 'finding-evidence');
  details.append(el('summary', label), detailsFor(finding));
  const timeline = finding.timeline;
  const screenshot = timeline?.screenshot;
  if (timeline && screenshot) {
    const src = `data:image/jpeg;base64,${screenshot.data}`;
    const delay = `Снято через ${screenshot.elapsed_ms - timeline.elapsed_ms} мс после сбоя`;
    const preview = el('button', '', 'shot-preview');
    preview.type = 'button';
    const thumb = el('img');
    thumb.alt = '';
    if (onScreenshotLoad) {
      thumb.onload = onScreenshotLoad;
    } else {
      thumb.loading = 'lazy';
    }
    thumb.onerror = () => preview.replaceWith(el('p', 'Не удалось открыть скриншот.', 'meta'));
    thumb.src = src;
    const caption = el('span', 'Открыть скриншот ↗');
    caption.append(el('small', delay));
    preview.append(thumb, caption);
    preview.onclick = () => {
      const dialog = el('dialog', '', 'shot-viewer');
      dialog.setAttribute('aria-label', 'Скриншот игры');
      const close = el('button', 'Закрыть', 'button');
      close.type = 'button';
      close.onclick = () => dialog.close();
      const save = el('a', 'Скачать JPEG');
      save.href = src;
      save.download = `game-${screenshot.elapsed_ms}ms.jpg`;
      const bar = el('div', '', 'shot-actions');
      bar.append(save, close);
      const picture = el('img');
      picture.src = src;
      picture.alt = finding.description;
      dialog.append(bar, picture, el('p', delay, 'meta'));
      dialog.onclose = () => dialog.remove();
      document.body.append(dialog);
      dialog.showModal();
    };
    block.append(preview);
  } else if (timeline) {
    details.append(el('p', 'Скриншот недоступен.', 'meta'));
  }
  block.append(details);
  return block;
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
  const screenshotCount = el('span', '', 'status shot-count');
  screenshotCount.hidden = true;
  summary.append(screenshotCount);
  let loadedScreenshots = 0;
  const countScreenshot = () => {
    loadedScreenshots += 1;
    screenshotCount.textContent = `Скриншотов: ${loadedScreenshots}`;
    screenshotCount.hidden = false;
  };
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
        card.append(el('strong', finding.description), evidenceFor(finding, undefined, countScreenshot));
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
    ['Исправлено', diff.resolved, 'passed', true],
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
        item.append(evidenceFor(finding, rows === diff.resolved
          ? 'Как проявлялась ошибка раньше' : 'Показать доказательство'));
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
  project.disabled = createProject.disabled = cancelProject.disabled = projectName.disabled = value;
  projectForm.querySelector('button')!.disabled = value;
  baseline.disabled = value;
  versions.querySelectorAll('button').forEach(button => { button.disabled = value; });
  input.disabled = value;
  reportInput.disabled = value;
  submit.disabled = value || !input.files?.length;
  for (const button of exampleButtons) button.disabled = value;
}

function showError(message: string) {
  error.textContent = message;
  error.hidden = false;
}

const project = get<HTMLSelectElement>('project');
const projectForm = get<HTMLFormElement>('project-form');
const projectName = get<HTMLInputElement>('project-name');
const createProject = get<HTMLButtonElement>('create-project');
const cancelProject = get<HTMLButtonElement>('cancel-project');
const baseline = get<HTMLSelectElement>('baseline');
const versions = get('versions');
const historyPanel = get('history');
const workspace = get('workspace');
const dateFormat = new Intl.DateTimeFormat('ru', { dateStyle: 'short', timeStyle: 'short' });
let db: IDBDatabase | undefined;
const session = new Map<string, Run[]>();
let rows: Run[] = [];
let selected = 0;

function temporaryHistory() {
  const warning = get('storage-warning');
  warning.textContent = 'Хранилище недоступно. Новые отчёты доступны до перезагрузки. Скачайте нужные JSON.';
  warning.hidden = false;
}

function editingProject(editing: boolean) {
  projectForm.hidden = !editing;
  get('project-controls').hidden = editing;
  cancelProject.hidden = !project.length;
  workspace.hidden = editing;
  historyPanel.hidden = editing || !rows.length;
  reportSection.hidden = editing || !rows.length;
  comparison.hidden = editing || !rows.length || !baseline.value;
  error.hidden = true;
  if (editing) projectName.focus();
}

function version(index: number) {
  return 'v' + (rows.length - index);
}

function compareSelected() {
  comparison.hidden = true;
  if (!baseline.value) return;
  const from = Number(baseline.value);
  showComparison(rows[from].report, rows[selected].report);
  get('comparison-title').textContent = 'Что изменилось · ' + version(from) + ' → ' + version(selected);
}

function selectVersion(index: number) {
  selected = index;
  const report = rows[index].report;
  showReport(report);
  get('report-title').textContent = 'Отчёт · ' + version(index);
  versions.querySelectorAll('button').forEach((button, i) => {
    button.setAttribute('aria-pressed', String(i === index));
  });
  baseline.replaceChildren(new Option('Без сравнения', ''));
  if (!report.execution_error) {
    rows.forEach((row, i) => {
      if (i > index && !row.report.execution_error) {
        baseline.add(new Option(version(i) + ' · ' + row.report.build_name, String(i)));
      }
    });
  }
  get('compare-controls').hidden = baseline.length === 1;
  get('baseline-label').textContent = 'Сравнить ' + version(index) + ' с';
  const previous = previousVersion(rows, index);
  baseline.value = previous >= 0 && !report.execution_error ? String(previous) : '';
  compareSelected();
  announcement.textContent = report.execution_error?.message ?? 'Открыт отчёт ' + version(index) + ' · ' + report.build_name;
}

function renderHistory() {
  historyPanel.hidden = !rows.length;
  reportSection.hidden = comparison.hidden = true;
  get('history-title').textContent = project.selectedOptions[0].text + ' · История проверок';
  versions.replaceChildren();
  historyPanel.querySelector('.history-scroll')!.scrollTop = 0;
  get('upload-title').textContent = rows.length ? 'Новая версия · v' + (rows.length + 1) : 'Первая сборка';
  if (!rows.length) {
    for (const id of groupIds) showGroup(id, 'Ожидает запуска');
    return;
  }
  rows.forEach(({ report, source, savedAt }, i) => {
    const row = el('tr');
    const cell = el('td');
    const button = el('button', version(i), 'version');
    button.setAttribute('aria-label', 'Открыть ' + version(i) + ' · ' + report.build_name);
    button.onclick = () => selectVersion(i);
    cell.append(button);
    const file = el('td', report.build_name);
    file.append(el('small', source, 'meta'));
    const { issues, incomplete } = totals(report);
    const previous = previousVersion(rows, i);
    const diff = previous < 0 || report.execution_error ? null : compareReports(rows[previous].report, report);
    const status = el('td');
    const label = report.execution_error ? 'Сбой запуска' : incomplete ? 'Частично' :
      issues ? 'Есть проблемы' : 'Пройдено';
    status.append(el('span', label, 'status ' + (report.execution_error || incomplete ? 'unverified' : issues ? 'issue' : 'passed')));
    row.append(cell, file, el('td', dateFormat.format(savedAt)), el('td', report.execution_error && !issues ? '—' : String(issues)),
      el('td', diff ? String(diff.resolved.length) : '—'),
      el('td', diff ? String(diff.added.length) : '—'), status);
    versions.append(row);
  });
  selectVersion(0);
}

const memoryOnly = new Set<string>();

async function refreshHistory() {
  const id = project.value;
  if (running || !id || !db || memoryOnly.has(id) || workspace.hidden) return;
  const current = rows;
  try {
    const latest = await readRuns(db, id);
    // Runs are append-only. Preserve the selected comparison when nothing changed.
    if (running || project.value !== id || current !== rows || latest.length <= rows.length) return;
    rows = latest;
    session.set(id, rows);
    renderHistory();
  } catch {
    // Keep the current view and retry on the next focus.
  }
}

window.addEventListener('focus', refreshHistory);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) void refreshHistory();
});

async function switchProject() {
  setRunning(true);
  error.hidden = true;
  input.value = reportInput.value = '';
  get('file-name').textContent = 'Файл ещё не выбран';
  const id = project.value;
  try {
    rows = db && !memoryOnly.has(id) ? await readRuns(db, id) : session.get(id) ?? [];
    session.set(id, rows);
    try { localStorage.setItem('last-game-project', id); } catch { /* Optional preference */ }
    editingProject(false);
    renderHistory();
  } catch {
    workspace.hidden = historyPanel.hidden = reportSection.hidden = comparison.hidden = true;
    showError('Не удалось открыть историю проекта. Попробуйте выбрать проект ещё раз.');
  } finally {
    setRunning(false);
  }
}

async function persist(item: Project | Run) {
  const id = 'report' in item ? item.project : item.id;
  if (!db || memoryOnly.has(id)) return;
  try {
    await save(db, item);
    if ('report' in item) {
      rows = await readRuns(db, id);
      session.set(id, rows);
    }
  } catch {
    memoryOnly.add(id);
    temporaryHistory();
  }
}

project.onchange = switchProject;
baseline.onchange = compareSelected;
createProject.onclick = () => editingProject(true);
cancelProject.onclick = () => editingProject(false);
projectName.oninput = () => projectName.setCustomValidity('');
projectForm.onsubmit = async event => {
  event.preventDefault();
  if (running) return;
  const name = projectName.value.trim();
  const id = name.normalize().toLocaleLowerCase('ru');
  if (!id || Array.from(project.options).some(option => option.value === id)) {
    projectName.setCustomValidity(id ? 'Такой проект уже есть' : 'Введите название игры');
    projectName.reportValidity();
    return;
  }
  setRunning(true);
  await persist({ name, id });
  project.add(new Option(name, id, false, true));
  projectName.value = '';
  session.set(id, []);
  await switchProject();
};

async function initialize() {
  setRunning(true);
  try {
    db = await openHistory();
    for (const item of await readProjects(db)) project.add(new Option(item.name, item.id));
  } catch {
    db = undefined;
    temporaryHistory();
  }
  if (project.length) {
    try {
      const last = localStorage.getItem('last-game-project');
      if (last && Array.from(project.options).some(option => option.value === last)) project.value = last;
    } catch { /* Optional preference */ }
    await switchProject();
  } else {
    setRunning(false);
  }
}

async function acceptReport(report: Report, source: Run['source']) {
  const run = { project: project.value, savedAt: Date.now(), source, report };
  rows.unshift(run);
  await persist(run);
  input.value = '';
  get('file-name').textContent = 'Файл ещё не выбран';
  renderHistory();
  historyPanel.scrollIntoView({ block: 'start' });
}

void initialize();

reportInput.addEventListener('change', async () => {
  const file = reportInput.files?.[0];
  if (!file || running) return;
  error.hidden = true;
  setRunning(true);
  try {
    if (file.size > 10 * 1024 * 1024) throw new Error('Лимит файла — 10 МБ.');
    await acceptReport(parseReport(JSON.parse(await file.text())), 'JSON');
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
    await acceptReport(report, isDemo ? 'Демо' : 'ZIP');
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
