import type { Report } from './report.ts';

export interface Project {
  id: string;
  name: string;
}

export interface Run {
  project: string;
  savedAt: number;
  source: 'ZIP' | 'JSON' | 'Демо';
  report: Report;
}

// Rows are in reverse insertion order, including imports and repeated demo runs.
export function previousVersion(rows: Run[], index: number) {
  return rows.findIndex((row, i) => i > index &&
    row.project === rows[index].project && !row.report.execution_error);
}

export function totals(report: Report) {
  const checks = report.groups.flatMap(group => group.checks);
  return {
    issues: checks.reduce((sum, check) => sum + check.findings.length, 0),
    incomplete: checks.filter(c => c.status === 'unverified' || c.complete === false).length,
  };
}

export function openHistory(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('game-build-history', 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      db.createObjectStore('projects', { keyPath: 'id' });
      db.createObjectStore('runs', { autoIncrement: true }).createIndex('project', 'project');
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export function save(db: IDBDatabase, item: Project | Run): Promise<void> {
  const store = 'report' in item ? 'runs' : 'projects';
  return new Promise((resolve, reject) => {
    const tx = db.transaction(store, 'readwrite');
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error);
    tx.objectStore(store).add(item);
  });
}

export function readProjects(db: IDBDatabase): Promise<Project[]> {
  return new Promise((resolve, reject) => {
    const request = db.transaction('projects').objectStore('projects').getAll();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export function readRuns(db: IDBDatabase, project: string): Promise<Run[]> {
  return new Promise((resolve, reject) => {
    const request = db.transaction('runs').objectStore('runs').index('project').getAll(project);
    request.onsuccess = () => resolve(request.result.reverse());
    request.onerror = () => reject(request.error);
  });
}
