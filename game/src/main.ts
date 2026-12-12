interface State {
  mode: 'menu' | 'run' | 'lost';
  best: number;
  score: number;
  distance: number;
  altitude: number;
  x: number;
  obstacles: { x: number; height: number }[];
}

const bestKey = 'dino-best';
const soundButton = document.querySelector<HTMLButtonElement>('#sound')!;
let muted = false;
soundButton.onclick = () => {
  muted = !muted;
  soundButton.setAttribute('aria-pressed', String(!muted));
  soundButton.blur();
};

function play({ images, config, jump }: Game) {
  const state: State = { x: 0, mode: 'menu', best: 0, score: 0, distance: 0, altitude: 0, obstacles: [] };
  try { state.best = Number(localStorage.getItem(bestKey)) || 0; } catch {}
  let speed: number, velocity: number, next: number, last: number;

  function layout() {
    resize();
    const x = Math.round(canvas.width * 0.16);
    for (const item of state.obstacles) item.x += x - state.x;
    state.x = x;
  }
  layout();
  window.addEventListener('resize', layout);

  function action() {
    if (state.mode !== 'run') {
      state.mode = 'run';
      state.distance = state.score = state.altitude = velocity = 0;
      state.obstacles = [];
      speed = config.speed;
      next = 0;
      return;
    }
    if (state.altitude > 0) return;
    velocity = config.jump;
    if (!muted) {
      jump.currentTime = 0;
      jump.play().catch(() => {});
    }
  }
  canvas.addEventListener('pointerdown', action);
  window.addEventListener('keydown', event => {
    if (event.code !== 'Space' || event.target === soundButton) return;
    event.preventDefault();
    if (!event.repeat) action();
  });

  function advance(dt: number) {
    speed = Math.min(config.maxSpeed, speed + config.acceleration * dt);
    state.distance += speed * dt;
    state.score = Math.floor(state.distance / 10);
    velocity -= config.gravity * dt;
    state.altitude = Math.max(0, state.altitude + velocity * dt);
    next -= speed * dt;
    if (next <= 0) {
      const height = [26, 33, 40][Math.floor(Math.random() * 3)];
      state.obstacles.push({ x: canvas.width, height });
      next = speed * (1.1 + Math.random() * 0.8);
    }

    for (const item of state.obstacles) {
      item.x -= speed * dt;
      const left = item.x + 4;
      const right = item.x + item.height * 0.75 - 4;
      if (right > state.x + 13 && left < state.x + 37 && state.altitude < item.height - 4) {
        state.mode = 'lost';
        if (state.score > state.best) {
          state.best = state.score;
          try { localStorage.setItem(bestKey, String(state.best)); } catch {}
        }
        break;
      }
    }
    if (state.obstacles[0]?.x < -32) state.obstacles.shift();
  }

  function tick(time: number) {
    const dt = Math.min((time - last) / 1000, 0.04);
    last = time;
    if (state.mode === 'run') advance(dt);
    render(images, state, time);
    requestAnimationFrame(tick);
  }
  last = performance.now();
  tick(last);
}

async function start() {
  const sdk = await initSDK();
  const game = await loadGame();
  record('resources_loaded');
  play(game);
  record('menu_ready');
  if (sdk && sdkConfig.callReady) {
    sdk.features.LoadingAPI.ready();
    record('game_ready');
  }
}
start();
