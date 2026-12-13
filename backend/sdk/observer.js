(() => {
  if (window.__sdkSnapshot) return;
  const now = performance.now.bind(performance);
  const started = now();
  const state = {
    connected: false, demo: false, init: "unknown", ready: false,
    initCalls: 0, readyCalls: 0, pending: 0, dropped: 0,
  };
  const events = [];
  const wrappers = new WeakSet();
  const resolvedTimes = new WeakMap();

  // Keep the first four events and the most recent twelve per document.
  function record(group, label, time = now()) {
    if (events.length === 16) {
      events.splice(4, 1);
      state.dropped++;
    }
    events.push({ group, text: Math.round(time) + " мс — " + label });
  }

  window.__sdkSnapshot = () => ({
    ...state,
    observedMs: Math.round(now() - started),
    events: events.map(event => ({ ...event })),
  });

  function watchReady(sdk, resolvedAt) {
    const api = sdk?.features?.LoadingAPI;
    const ready = api?.ready;
    if (typeof ready === "function") resolvedTimes.set(api, resolvedAt);
    if (typeof ready !== "function" || wrappers.has(ready)) return;
    function observedReady(...args) {
      const time = now();
      const call = ++state.readyCalls;
      const label = "ready №" + call;
      const delay = Math.round(time - resolvedTimes.get(api));
      record("ready", label + " (через " + delay + " мс после init)", time);
      try {
        const result = Reflect.apply(ready, this, args);
        state.ready = true;
        return result;
      } catch (error) {
        record("ready", label + " выбросил исключение");
        throw error;
      }
    }
    wrappers.add(observedReady);
    api.ready = observedReady;
  }

  function watchInit(games) {
    const init = games?.init;
    if (typeof init !== "function" || wrappers.has(init)) return;
    const demo = games.__localDemo === true;
    state.connected = true;
    state.demo ||= demo;
    record("connection", "обнаружен YaGames.init");

    function observedInit(...args) {
      const label = "init №" + (++state.initCalls);
      record("init", label + " вызван");
      state.pending++;
      if (state.init !== "resolved") state.init = "pending";

      function failed(error) {
        state.pending--;
        let message = "Ошибка YaGames.init()";
        let demoError = false;
        try {
          message = String(error).slice(0, 200);
          if (demo && error?.code === "DEMO_INIT_ERROR") demoError = true;
        } catch { /* A rejection reason may not be printable. */ }
        record("init", label + " отклонён — " + message);
        if (state.init !== "resolved") {
          state.init = "failed";
          state.error = message;
          state.demoError = demoError;
          state.initFailureMs = Math.round(now() - started);
        }
        throw error;
      }

      let result;
      try {
        result = Reflect.apply(init, this, args);
      } catch (error) {
        return failed(error);
      }
      if (typeof result?.then !== "function") {
        state.pending--;
        record("init", label + " не вернул Promise");
        if (state.init !== "resolved") state.init = "unknown";
        return result;
      }
      return result.then(sdk => {
        state.pending--;
        if (sdk && typeof sdk === "object") {
          const time = now();
          record("init", label + " завершён успешно", time);
          state.init = "resolved";
          delete state.error;
          delete state.demoError;
          delete state.initFailureMs;
          try { watchReady(sdk, time); } catch { /* SDK may be read-only. */ }
        } else {
          record("init", label + " завершён без объекта SDK");
          if (state.init !== "resolved") state.init = "unknown";
        }
        return sdk;
      }, failed);
    }
    wrappers.add(observedInit);
    games.init = observedInit;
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

