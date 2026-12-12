// Local demo only. Include explicitly in a test build.
(() => {
  if (window.YaGames) return;
  const fail = document.currentScript?.dataset.scenario === "init-error";
  window.YaGames = {
    __localDemo: true,
    async init() {
      if (fail) throw Object.assign(new Error("Demo SDK: init-error"), { code: "DEMO_INIT_ERROR" });
      return { features: { LoadingAPI: { ready() {} } } };
    },
  };
})();
