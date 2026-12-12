import { copyFile, mkdir } from 'node:fs/promises';

const dist = new URL('./dist/', import.meta.url);
const examples = new URL('examples/', dist);

await mkdir(examples, { recursive: true });

const files = [
  ['index.html', dist],
  ['styles.css', dist],
  ['with-issues.json', examples],
  ['corrected.json', examples],
  ['with-issues.zip', examples],
  ['corrected.zip', examples],
];

await Promise.all(files.map(([name, destination]) =>
  copyFile(new URL(name, import.meta.url), new URL(name, destination)),
));
