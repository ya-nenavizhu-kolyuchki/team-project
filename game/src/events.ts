interface SDK {
  features: { LoadingAPI: { ready(): void } };
}

type EventType = 'page_start' | 'sdk_loaded' | 'sdk_unavailable' | 'init_called'
  | 'init_success' | 'init_error' | 'resources_loaded' | 'image_error'
  | 'menu_ready' | 'game_ready';

interface Window {
  YaGames?: { __localDemo?: boolean; init(): Promise<SDK> };
  gameEvents: { type: EventType; timeMs: number; detail?: string }[];
}

declare const sdkConfig: { initDelay: number; callReady: boolean };

window.gameEvents = [{ type: 'page_start', timeMs: 0 }];

function record(type: EventType, detail?: string) {
  const event = { type, timeMs: Math.round(performance.now()), detail };
  window.gameEvents.push(event);
  window.dispatchEvent(new CustomEvent('game-event', { detail: event }));
}
