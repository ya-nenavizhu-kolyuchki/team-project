(() => {
  // Install before game scripts. Keep a bounded snapshot per document.
  if (window.__sdkSnapshot) return;
  const state = { connected: false, demo: false, init: "unknown", ready: false };
  window.__sdkSnapshot = () => ({ ...state });

  function watchReady(sdk) {
    const api = sdk?.features?.LoadingAPI;
    const ready = api?.ready;
    if (typeof ready !== "function") return;
    api.ready = function (...args) {
      const result = Reflect.apply(ready, this, args);
      state.ready = true;
      return result;
    };
  }

  function failed(error) {
    state.init = "failed";
    state.error = "Ошибка YaGames.init()";
    try {
      state.error = String(error).slice(0, 500);
      state.demoError = state.demo && error?.code === "DEMO_INIT_ERROR";
    } catch { /* The rejection reason need not be a string. */ }
    throw error;
  }

  function watchInit(games) {
    const init = games?.init;
    if (typeof init !== "function") return;
    state.connected = true;
    state.demo = games.__localDemo === true;
    games.init = function (...args) {
      state.init = "pending";
      state.ready = false;
      delete state.error;
      delete state.demoError;
      let result;
      try {
        result = Reflect.apply(init, this, args);
      } catch (error) {
        return failed(error);
      }
      if (typeof result?.then !== "function") return result;
      // Return the chain so the game still receives rejections.
      return result.then(sdk => {
        if (sdk) {
          state.init = "resolved";
          try { watchReady(sdk); } catch { /* SDK may be read-only. */ }
        }
        return sdk;
      }, failed);
    };
  }

  // Observe assignment synchronously, including init() in the same script.
  let games = window.YaGames;
  function observe(value) {
    try { watchInit(value); } catch { /* Leave unsupported SDKs alone. */ }
  }
  if (!Object.getOwnPropertyDescriptor(window, "YaGames")) {
    Object.defineProperty(window, "YaGames", {
      configurable: true,
      enumerable: true,
      get: () => games,
      set(value) {
        games = value;
        observe(value);
      },
    });
  }
  observe(games);
})();
