async function initSDK() {
  if (!window.YaGames) return;
  record('init_called');
  try {
    const sdk = await window.YaGames.init();
    record('init_success');
    return sdk;
  } catch (error) {
    record('init_error', error instanceof Error ? error.message : String(error));
  }
}

interface Config {
  speed: number;
  maxSpeed: number;
  acceleration: number;
  jump: number;
  gravity: number;
}

const sprites = ['dino', 'cactus', 'background', 'cloud', 'sand', 'title', 'font', 'cup'] as const;
type Images = Record<Exclude<typeof sprites[number], 'cactus'>, HTMLImageElement> & { cactus?: HTMLImageElement };
interface Game {
  images: Images;
  jump: HTMLAudioElement;
  config: Config;
}

async function loadGame(): Promise<Game> {
  const defaults = { speed: 155, maxSpeed: 286, acceleration: 3, jump: 372, gravity: 990 };
  const config = location.protocol === 'file:' ? defaults : fetch('config.json')
    .then(response => response.ok ? response.json() : defaults)
    .catch(() => defaults);

  const images = {} as Images;
  const loading = sprites.map(async name => {
    const image = new Image();
    image.src = 'assets/' + name + '.png';
    try {
      await image.decode();
      images[name] = image;
    } catch (error) {
      if (name !== 'cactus') throw error;
      record('image_error', name);
    }
  });
  const jump = new Audio('assets/jump.wav');
  jump.preload = 'auto';
  const sound = new Promise<void>(resolve => {
    jump.oncanplaythrough = jump.onerror = () => resolve();
    setTimeout(resolve, 1000); // Some mobile browsers wait for a tap before loading audio.
  });
  await Promise.all([...loading, sound]);
  return { images, jump, config: await config };
}
