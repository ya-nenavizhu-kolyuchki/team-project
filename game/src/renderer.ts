const canvas = document.querySelector('canvas')!;
const ctx = canvas.getContext('2d')!;
const ink = '#38263b';
const alphabet = 'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ0123456789! —';

function resize() {
  const ratio = innerWidth / innerHeight;
  canvas.width = Math.max(256, Math.round(270 * ratio));
  canvas.height = Math.round(canvas.width / ratio);
  ctx.imageSmoothingEnabled = false;
}

function box(x: number, y: number, w: number, h: number, color: string | CanvasGradient) {
  ctx.fillStyle = color;
  ctx.fillRect(Math.round(x), Math.round(y), w, h);
}

function label(font: HTMLImageElement, text: string, x: number, y: number, size = 1, white = false) {
  x = Math.round(x - (text.length * 6 - 1) * size / 2);
  for (const char of text) {
    ctx.drawImage(font, alphabet.indexOf(char) * 6, white ? 7 : 0, 5, 7,
                  x, Math.round(y), 5 * size, 7 * size);
    x += 6 * size;
  }
}

function landscape(img: Images, ground: number, distance: number, time: number) {
  const { width: w, height: h } = canvas;
  const sky = ctx.createLinearGradient(0, 0, 0, ground);
  sky.addColorStop(0, '#63c9f1');
  sky.addColorStop(0.55, '#a8e7f4');
  sky.addColorStop(0.9, '#ffe4a2');
  box(0, 0, w, h, sky);

  const sunX = Math.round(w * 0.81);
  const sunY = Math.round(ground * (w < 365 ? 0.17 : 0.34));
  for (let y = -23; y <= 23; y++) {
    const r = Math.round(Math.sqrt(529 - y * y));
    box(sunX - r, sunY + y, 2 * r + 1, 1, '#fff8c0');
  }
  for (const [x, y, size] of [[0.08, 0.29, 90], [0.83, 0.38, 72], [0.21, 0.1, 45], [0.7, 0.13, 36], [0.02, 0.53, 54]]) {
    const left = (x * w + 90 - time * 0.002 % (w + 96) + w + 96) % (w + 96) - 90;
    ctx.drawImage(img.cloud, Math.round(left), Math.round(y * ground), size, size / 3);
  }
  for (let x = -Math.floor(distance * 0.12) % 480; x < w; x += 480) {
    ctx.drawImage(img.background, x, ground - 108);
  }
  box(0, ground, w, h - ground, '#fbb95c');
  for (let x = -Math.floor(distance) % 240; x < w; x += 240) {
    ctx.drawImage(img.sand, x, ground);
  }
}

function cactus(img: Images['cactus'], x: number, ground: number, height: number) {
  const width = Math.round(height * 0.75);
  const top = ground - height;
  box(x - 3, ground - 1, width + 6, 2, '#c57238');
  if (img) {
    ctx.drawImage(img, x, top, width, height);
  } else {
    box(x + width / 2 - 4, top, 8, height, '#197448');
    box(x, top + 8, 5, 11, '#197448');
    box(x, top + 15, width, 5, '#197448');
    box(x + width - 5, top + 5, 5, 12, '#197448');
  }
}

function menu(img: Images, lost: boolean, score: number) {
  const { width: w, height: h } = canvas;
  const center = Math.round(w / 2);
  const y = Math.round(h * 0.51);
  ctx.drawImage(img.title, center - 109, Math.round(h * 0.34) - 34);
  if (lost) label(img.font, 'СЧЁТ ' + score, center, y - 10);
  box(center - 51, y, 102, 32, ink);
  box(center - 54, y + 3, 108, 26, ink);
  box(center - 51, y + 3, 102, 26, '#b5352c');
  box(center - 51, y + 3, 102, 22, '#f35430');
  box(center - 51, y + 3, 102, 2, '#ff9561');
  if (lost) {
    label(img.font, 'ЕЩЁ РАЗ', center, y + 8, 2, true);
  } else {
    for (let i = 0; i < 5; i++) {
      box(center - 43 + 2 * i, y + 9 + i, 2, 11 - 2 * i, '#fff8de');
    }
    label(img.font, 'ИГРАТЬ', center + 8, y + 8, 2, true);
  }
  const touch = matchMedia('(pointer: coarse)').matches;
  label(img.font, touch ? 'КАСАНИЕ — ПРЫЖОК' : 'ПРОБЕЛ ИЛИ КЛИК — ПРЫЖОК', center, h * 0.9);
}

function render(img: Images, state: State, time: number) {
  const { width: w, height: h } = canvas;
  const ground = Math.round(h * 0.8);
  const { mode, distance, score, best, altitude, obstacles } = state;
  landscape(img, ground, distance, time);
  ctx.drawImage(img.cup, 14, 12);
  label(img.font, 'РЕКОРД ' + String(best).padStart(5, '0'), 71, 17);
  if (mode === 'run') label(img.font, String(score).padStart(5, '0'), Math.max(150, w / 2), 14, 2);

  if (mode === 'menu') {
    cactus(img.cactus, Math.round(w * 0.77), ground, 40);
    cactus(img.cactus, Math.round(w * 0.77) + 32, ground, 26);
  } else {
    for (const item of obstacles) cactus(img.cactus, Math.round(item.x), ground, item.height);
  }
  let frame = 0;
  if (mode === 'lost') frame = 4;
  else if (altitude > 0) frame = 3;
  else if (mode === 'run') frame = 1 + Math.floor(distance / 16) % 2;
  const x = state.x;
  box(x + 6, ground - 1, 36, 2, '#c57238');
  ctx.drawImage(img.dino, frame * 48, 0, 48, 42, x, ground - 42 - Math.round(altitude), 48, 42);
  if (mode !== 'run') menu(img, mode === 'lost', score);
}
