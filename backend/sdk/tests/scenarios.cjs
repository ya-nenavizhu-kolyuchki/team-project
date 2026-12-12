const vm = require("node:vm");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const read = file => fs.readFileSync(__dirname + "/../" + file, "utf8");

async function scenario(name) {
  const page = vm.createContext({document: {currentScript: {dataset: {scenario: name}}}});
  page.window = page;
  vm.runInContext(read("observer.js"), page);
  if (name === "missing") return page.__sdkSnapshot();
  if (name === "external") {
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
  for (const name of ["missing", "no-ready", "ok", "init-error", "external", "forward"])
    results[name] = await scenario(name);
  console.log(JSON.stringify(results));
})();
