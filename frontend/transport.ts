import { groupIds, parseReport, type Group, type Report } from './report.ts';

export type Progress = (group: Group, phase: 'running' | 'finished') => void;
export const sdkExamples = {
  'reaction-ok': 'Реакция · исправная версия',
  'reaction-init-error': 'Реакция · ошибка инициализации',
  'reaction-late-ready': 'Реакция · поздний Game Ready',
  'memory-ok': 'Память · исправная версия',
  'memory-no-ready': 'Память · Game Ready не вызван',
  'memory-offline-sdk': 'Память · SDK недоступен',
  'maze-ok': 'Лабиринт · исправная версия',
  'maze-init-retry': 'Лабиринт · повторный init',
  'maze-delayed-init': 'Лабиринт · долгий init',
  'maze-ready-error': 'Лабиринт · исключение в Game Ready',
  'maze-missing-sprite': 'Лабиринт · отсутствует спрайт',
  'maze-delayed-js': 'Лабиринт · ошибка JavaScript через 5 секунд',
} as const;
export type Demo = 'with-issues' | 'corrected' | keyof typeof sdkExamples;

export function demoForFile(filename: string): Demo | undefined {
  return (['with-issues', 'corrected', ...Object.keys(sdkExamples)] as Demo[])
    .find(example => `${example}.zip` === filename);
}

async function readStream(response: Response, progress: Progress): Promise<Report> {
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader();
  if (!reader) throw new Error('Сервер не передал данные проверки.');
  let buffer = '';

  function readLine(line: string): Report | undefined {
    if (!line.trim()) return;
    const event: unknown = JSON.parse(line);
    if (!event || typeof event !== 'object' || !('type' in event)) {
      throw new Error('Сервер отправил неизвестное событие.');
    }
    if (event.type === 'report' && 'report' in event) return parseReport(event.report);
    if (event.type === 'error' && 'message' in event && typeof event.message === 'string') {
      throw new Error(event.message);
    }
    if (event.type === 'progress' && 'group' in event && 'phase' in event) {
      const group = groupIds.find(id => id === event.group);
      if (group && (event.phase === 'running' || event.phase === 'finished')) {
        progress(group, event.phase);
        return;
      }
    }
    throw new Error('Сервер отправил неизвестное событие.');
  }

  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) {
        const report = readLine(buffer);
        if (report) return report;
        throw new Error('Соединение прервалось до получения отчёта.');
      }
      buffer += chunk.value;
      let newline = buffer.indexOf('\n');
      while (newline !== -1) {
        const report = readLine(buffer.slice(0, newline));
        if (report) return report;
        buffer = buffer.slice(newline + 1);
        newline = buffer.indexOf('\n');
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export async function uploadBuild(file: File, progress: Progress): Promise<Report> {
  const payload = new FormData();
  payload.append('build', file);
  const response = await fetch('/api/checks', {
    method: 'POST',
    body: payload,
    signal: AbortSignal.timeout(120_000),
    headers: { Accept: 'application/x-ndjson, application/json' },
  });
  if (!response.ok) {
    if (response.status === 413) throw new Error('Архив превышает лимит загрузки сервера.');
    throw new Error(`Сервер не запустил проверку (HTTP ${response.status}).`);
  }
  if (response.headers.get('Content-Type')?.includes('application/x-ndjson')) {
    return await readStream(response, progress);
  }
  return parseReport(await response.json());
}

const pause = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

export async function runExample(example: Demo, progress: Progress): Promise<Report> {
  const response = await fetch(`./examples/${example}.json`);
  if (!response.ok) throw new Error('Не удалось открыть пример отчёта.');
  const report = parseReport(await response.json());
  for (const id of groupIds) {
    progress(id, 'running');
    await pause(220);
    progress(id, 'finished');
  }
  return report;
}
