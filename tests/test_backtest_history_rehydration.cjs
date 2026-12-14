"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class Element {
  constructor(id) { this.id = id; this.listeners = {}; this.value = ""; this.disabled = false; this.dataset = {}; this.options = []; }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  querySelectorAll() { return []; }
  querySelector() { return null; }
  async trigger(name) { for (const handler of this.listeners[name] || []) await handler({ target: this, preventDefault() {}, stopPropagation() {} }); }
}

const appPath = path.resolve(__dirname, "../app/web/static/app.js");
const app = fs.readFileSync(appPath, "utf8");
function appFunction(name) {
  const starts = [app.indexOf("  function " + name + "("), app.indexOf("  async function " + name + "(")]
    .filter((index) => index >= 0);
  assert.ok(starts.length, "app.js should define " + name);
  const start = Math.min(...starts);
  const end = app.indexOf("\n  }", start);
  assert.ok(end > start, "could not read app.js function " + name);
  return app.slice(start, end + 4);
}

async function main() {
  const nodes = new Map([
    "workspace-backtest", "bt-result",
    "bt-strategy", "bt-params-json", "bt-asset", "bt-start", "bt-end",
    "bt-initial-cash", "bt-adjust", "bt-error", "bt-params", "backtest-form", "history-refresh", "history-filter", "history-body",
  ].map((id) => [id, new Element(id)]));
  nodes.get("bt-asset").value = "etf:512100.SH";
  nodes.get("bt-strategy").options = Object.assign(Object.create(null), {
    0: { value: "0AMV_multidx" },
    1: { value: "b1-gate-v5" },
    length: 2,
  });
  const state = {
    strategiesLoaded: true,
    strategies: [
      { name: "0AMV_multidx", requirements: { assets: ["index:000905.SH"] } },
      { name: "b1-gate-v5", requirements: { universe: "all_a", assets: [] } },
    ],
    universeDrafts: Object.create(null),
    selectedHistoryId: null,
    backtestParamsDrafts: Object.create(null), backtestParamsActiveKey: "0AMV_multidx",
  };
  const calls = [];
  const toasts = [];
  const errors = [];
  const oldAmvParams = {
    sleeves: "idx2000:0.7,idx500:0.2,idx300:0.1", peak_stop: 0.04, cost_bps: 0.8,
    amv_path: "amv_bt/data/amv_partial.npy", calendar_path: "amv_bt/data/calendar.json",
  };
  const context = {
    bindExperimentHistory() {},
    showBacktestTab() {},
    state,
    $: (id) => nodes.get(id) || null,
    api: async (url) => {
      calls.push(url);
      if (url === "/backtests/bt-amv-old?workspace=true") return {
        backtest_id: "bt-amv-old", status: "success", strategy_name: "0AMV_multidx",
        request_snapshot: { request: {
          strategy: { name: "0AMV_multidx", params: oldAmvParams },
          start_date: "20200101", end_date: "20241231", initial_cash: 1000000,
        } },
      };
      if (url === "/backtests/bt-old?workspace=true") return {
        backtest_id: "bt-old", status: "success", strategy_name: "b1-gate-v5",
        request_snapshot: { request: {
          strategy: { name: "b1-gate-v5", params: { threshold: 2, lookback: 20 } },
          universe: ["stock:000001.SZ", "stock:600000.SH"],
          start_date: "20200101", end_date: "20241231", initial_cash: 500000,
          adjust: "hfq",
        } },
      };
      if (url === "/backtests/bt-legacy?workspace=true") return {
        backtest_id: "bt-legacy", status: "success", strategy_name: "old-plugin",
      };
      throw new Error("Unexpected API call " + url);
    },
    renderStrategyParams() {},
    applyUniverseMode() {},
    updateStrategyDescription() {},
    universeDraftKey: (strategy) => strategy && strategy.name || "__default",
    shortId: (value) => value,
    loadHistory() {},
    toast: (message) => toasts.push(message),
    showError: (_id, error) => errors.push(error.message),
    hideError() {},
    errorDetail: (error) => error.message,
    escapeHtml: String,
  };
  context.GLOBAL_PARAM_KEYS = new Set();
  context.currentStrategy = vm.runInNewContext(appFunction("currentStrategy") + "\ncurrentStrategy", context);
  context.readJsonParams = vm.runInNewContext(appFunction("readJsonParams") + "\nreadJsonParams", context);
  context.strategyParamDefaultValue = vm.runInNewContext(appFunction("strategyParamDefaultValue") + "\nstrategyParamDefaultValue", context);
  context.activateBacktestParams = vm.runInNewContext(appFunction("activateBacktestParams") + "\nactivateBacktestParams", context);
  context.compatibleStrategyParams = vm.runInNewContext(appFunction("compatibleStrategyParams") + "\ncompatibleStrategyParams", context);
  context.collectParams = vm.runInNewContext(appFunction("collectParams") + "\ncollectParams", context);
  context.strategyParamFields = () => [];
  context.saveBacktestParamsDraft = () => {};
  context.saveBacktestEngineDraft = () => {};
  context.activateBacktestEngineDraft = () => {};
  context.scheduleBacktestPreview = () => {};
  context.engineOverridesFromPolicy = vm.runInNewContext(appFunction("engineOverridesFromPolicy") + "\nengineOverridesFromPolicy", context);
  context.backtestSnapshotPolicy = vm.runInNewContext(appFunction("backtestSnapshotPolicy") + "\nbacktestSnapshotPolicy", context);
  context.backtestPolicyIsSupported = vm.runInNewContext(appFunction("backtestPolicyIsSupported") + "\nbacktestPolicyIsSupported", context);
  context.setBacktestEngineForm = () => {};
  context.clearEngineEnvironmentForm = () => {};
  context.refreshBacktestPreview = async () => {};
  context.rehydrateBacktestSnapshot = vm.runInNewContext(appFunction("rehydrateBacktestSnapshot") + "\nrehydrateBacktestSnapshot", context);
  context.bindBacktest = vm.runInNewContext(appFunction("bindBacktest") + "\nbindBacktest", context);
  context.bindBacktest();
  const reuseHistoryRecord = vm.runInNewContext(appFunction("reuseHistoryRecord") + "\nreuseHistoryRecord", context);
  const statusBadge = vm.runInNewContext(appFunction("statusBadge") + "\nstatusBadge", { escapeHtml: String });
  assert.match(statusBadge("failed"), />失败</);
  assert.match(statusBadge("succeeded"), />成功</);

  nodes.get("bt-strategy").value = "0AMV_multidx";
  nodes.get("bt-params-json").value = '{"peak_stop":0.05}';
  await reuseHistoryRecord("bt-old");
  assert.deepEqual(calls, ["/backtests/bt-old?workspace=true"]);
  assert.equal(nodes.get("bt-strategy").value, "b1-gate-v5");
  assert.deepEqual(JSON.parse(nodes.get("bt-params-json").value), { threshold: 2, lookback: 20 });
  assert.equal(nodes.get("bt-asset").value, "stock:000001.SZ,stock:600000.SH");
  assert.equal(state.universeDrafts["b1-gate-v5"], "stock:000001.SZ,stock:600000.SH");
  assert.equal(nodes.get("bt-start").value, "20200101");
  assert.equal(nodes.get("bt-end").value, "20241231");
  assert.equal(nodes.get("bt-initial-cash").value, 500000);
  assert.equal(nodes.get("bt-adjust").value, "hfq");
  assert.equal(errors.length, 0);
  assert.equal(state.backtestParamsActiveKey, "b1-gate-v5");
  assert.deepEqual(JSON.parse(nodes.get("bt-params-json").value), { threshold: 2, lookback: 20 });
  nodes.get("bt-strategy").value = "0AMV_multidx";
  await nodes.get("bt-strategy").trigger("change");
  assert.equal(context.collectParams().threshold, undefined, "a history-reused B1 parameter is not submitted with AMV");
  assert.equal(context.collectParams().lookback, undefined);
  assert.equal(context.collectParams().peak_stop, 0.05, "AMV keeps its own advanced JSON draft");
  nodes.get("bt-strategy").value = "b1-gate-v5";
  await nodes.get("bt-strategy").trigger("change");
  assert.deepEqual(context.collectParams().threshold, 2, "switching back restores the history-reused B1 parameters");
  assert.equal(context.collectParams().lookback, 20);

  await reuseHistoryRecord("bt-legacy");
  assert.match(errors[0], /没有可复用的回测快照/);
  assert.equal(nodes.get("bt-strategy").value, "b1-gate-v5",
    "a legacy row without a snapshot remains readable but must not silently change the current form");

  await reuseHistoryRecord("bt-amv-old");
  const expectedAmvParams = { sleeves: oldAmvParams.sleeves, peak_stop: 0.04, cost_bps: 0.8 };
  assert.deepEqual(JSON.parse(nodes.get("bt-params-json").value), expectedAmvParams,
    "reusing old AMV history must omit retired server data paths");
  assert.deepEqual(JSON.parse(JSON.stringify(context.collectParams())), expectedAmvParams);
  assert.equal(oldAmvParams.amv_path, "amv_bt/data/amv_partial.npy", "history snapshots stay unchanged");
  assert.equal(oldAmvParams.calendar_path, "amv_bt/data/calendar.json");

  nodes.get("bt-params-json").value = JSON.stringify({ ...oldAmvParams, unknown_param: 3 });
  assert.deepEqual(JSON.parse(JSON.stringify(context.collectParams())), { ...expectedAmvParams, unknown_param: 3 },
    "submitting an existing draft removes only retired paths and leaves other validation to the engine");

  state.strategies.push({ name: "path-aware", params: { amv_path: "", calendar_path: "" } });
  nodes.get("bt-strategy").value = "path-aware";
  nodes.get("bt-params-json").value = JSON.stringify(oldAmvParams);
  assert.deepEqual(JSON.parse(JSON.stringify(context.collectParams())), oldAmvParams,
    "parameters explicitly declared by the current source must remain usable");
  process.stdout.write("Backtest history request snapshot reuse passed\n");
}

main().catch((error) => {
  process.stderr.write((error && error.stack) || String(error));
  process.exitCode = 1;
});
