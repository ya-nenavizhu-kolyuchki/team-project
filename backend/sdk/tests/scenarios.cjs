const vm = require("node:vm");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const read = file => fs.readFileSync(__dirname + "/../" + file, "utf8");

async function scenario(name) {
  const page = vm.createContext({document: {currentScript: {dataset: {scenario: name}}}});
  let ms = 0;
  page.performance = { now: () => ms };
  page.window = page;
  vm.runInContext(read("observer.js"), page);
  if (name === "missing") return page.__sdkSnapshot();
  if (name.startsWith("time-")) {
    let finish;
    const sdk = { features: { LoadingAPI: { ready() {} } } };
    let calls = 0;
    ms = 12;
    page.YaGames = {
      async init() {
        calls++;
        if (name === "time-retry" && calls === 1) throw new Error("offline");
        if (calls === 1) await new Promise(resolve => { finish = resolve; });
        return sdk;
      },
    };
    page.YaGames = page.YaGames;
    if (name === "time-idle") return page.__sdkSnapshot();
    ms = 18;
    const first = page.YaGames.init();
    if (name === "time-pending") {
      ms = 10000;
      return page.__sdkSnapshot();
    }
    if (name === "time-retry") {
      await assert.rejects(first, /offline/);
      ms = 143;
      await page.YaGames.init();
    } else {
      ms = 143;
      finish();
      await first;
    }
    ms = 876;
    sdk.features.LoadingAPI.ready();
    if (name === "time-repeat") {
      ms = 900;
      await page.YaGames.init();
      ms = 950;
      sdk.features.LoadingAPI.ready();
    }
    if (name === "time-many") {
      for (let i = 0; i < 100; i++) sdk.features.LoadingAPI.ready();
    }
  } else if (name === "external") {
    page.YaGames = { init() { throw new Error("offline"); } };
    assert.throws(() => page.YaGames.init(), /offline/);
  } else if (name === "forward") {
    const api = { ready(value) { assert.equal(this, api); return value; } };
    page.YaGames = { async init(value) {
      assert.equal(this, page.YaGames);
      assert.equal(value, 42);
      return { features: { LoadingAPI: api } };
    }};
    const sdk = await page.YaGames.init(42);
    assert.equal(sdk.features.LoadingAPI.ready(7), 7);
  } else {
    vm.runInContext(read("adapter.js"), page);
    if (name === "init-error") {
      await assert.rejects(page.YaGames.init(), /init-error/);
    } else {
      const sdk = await page.YaGames.init();
      if (name === "ok") sdk.features.LoadingAPI.ready();
    }
  }
  return page.__sdkSnapshot();
}

(async () => {
  const results = {};
  for (const name of ["missing", "no-ready", "ok", "init-error", "external", "forward",
                      "time-idle", "time-pending", "time-delay", "time-retry",
                      "time-repeat", "time-many"])
    results[name] = await scenario(name);
  console.log(JSON.stringify(results));
})();
