// Same demo markers as backend/sdk/adapter.js. Only the test builds load this script.
const failInit = document.currentScript?.dataset.scenario === 'init-error';
window.YaGames ??= {
  __localDemo: true,
  async init() {
    await new Promise(resolve => setTimeout(resolve, sdkConfig.initDelay));
    if (failInit) {
      throw Object.assign(new Error('Demo SDK: init-error'), { code: 'DEMO_INIT_ERROR' });
    }
    return {
      features: {
        LoadingAPI: {
          ready() {}
        }
      }
    };
  }
};
