"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

class Element {
  constructor(id) { this.id = id; this.listeners = {}; this.value = ""; this.textContent = ""; this.hidden = false; this.disabled = false; this.dataset = {}; this._html = ""; }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  set innerHTML(value) { this._html = String(value); }
  get innerHTML() { return this._html; }
  dispatchEvent(event) { this.lastEvent = event; }
  async trigger(name, supplied = {}) {
    const event = Object.assign({ target: this, preventDefault() {}, stopPropagation() {} }, supplied);
    for (const handler of this.listeners[name] || []) await handler(event);
  }
}

const appPath = path.resolve(__dirname, "../app/web/static/app.js");
const appSource = fs.readFileSync(appPath, "utf8");
function appFunction(name) {
  const starts = [appSource.indexOf("  function " + name + "("), appSource.indexOf("  async function " + name + "(")]
    .filter((index) => index >= 0);
  assert.ok(starts.length, "app.js should define " + name);
  const start = Math.min(...starts);
  const end = appSource.indexOf("\n  }", start);
  assert.ok(end > start, "could not read app.js function " + name);
  return appSource.slice(start, end + 4);
}

async function testCurrentScreenCandidatesExpireAfterFailure() {
  const ids = ["screen-summary", "screen-warnings", "screen-progress", "screen-run", "screen-table",
    "screen-empty", "screen-badge", "screen-body", "screen-to-backtest", "bt-asset"];
  const nodes = new Map(ids.map((id) => [id, new Element(id)]));
  const scenarios = [
    { status: "done", result: { rows: [{ code: "000001.SZ" }], count: 1, scanned: 1, as_of: "20261208", universe: "all_a" } },
    { status: "error", error: "invalid expression" },
    { status: "done", result: { rows: [], count: 0, scanned: 20, as_of: "20261208", universe: "all_a" } },
    { status: "done", result: { rows: [{ code: "600000.SH" }], count: 1, scanned: 1, as_of: "20261208", universe: "all_a" } },
  ];
  const state = { latestScreenAssets: [] };
  let activeRun = -1;
  const context = {
    state,
    $(id) { return nodes.get(id) || null; },
    async api(url, options = {}) {
      if (url === "/screen/jobs" && options.method === "POST") {
        activeRun += 1;
        return { job_id: "screen-job" };
      }
      if (url === "/screen/jobs/screen-job") return scenarios[activeRun];
      throw new Error("Unexpected screen API " + url);
    },
    window: { QBWConsolidation: { screenCompleted() {} } },
    Event: class { constructor(type, options) { this.type = type; this.options = options; } },
    screenBody: () => ({ expression: "close > 10" }),
    applyUniverseMode() { state.scopeApplied = true; },
    screenProgress() {},
    renderWarnings() {},
    boardSummaryHtml: () => "",
    screenUniverseLabel: String,
    fmtInt: String,
    fmtDate: String,
    fmtNumber: String,
    fmtPrice: String,
    fmtMoney: String,
    num: (value) => Number.isFinite(Number(value)) ? Number(value) : null,
    escapeHtml: String,
    errorDetail: (error) => error && error.message || String(error),
    toast() {},
    withButton: async (_button, _label, action) => action(),
    sleep: async () => {},
    navigateWorkspace() {},
  };
  context.renderScreenResult = vm.runInNewContext(appFunction("renderScreenResult") + "\nrenderScreenResult", context);
  context.runScreen = vm.runInNewContext(appFunction("runScreen") + "\nrunScreen", context);
  context.sendScreenCandidatesToBacktest = vm.runInNewContext(
    appFunction("sendScreenCandidatesToBacktest") + "\nsendScreenCandidatesToBacktest", context,
  );

  await context.runScreen();
  assert.deepEqual(Array.from(state.latestScreenAssets), ["stock:000001.SZ"]);
  assert.equal(nodes.get("screen-to-backtest").disabled, false);

  await context.runScreen();
  assert.deepEqual(Array.from(state.latestScreenAssets), [], "starting a new run invalidates the last successful candidates");
  assert.equal(nodes.get("screen-to-backtest").disabled, true, "failed current run disables candidate handoff");
  context.sendScreenCandidatesToBacktest();
  assert.equal(nodes.get("bt-asset").value, "", "failed current run cannot write the prior result into backtest scope");

  await context.runScreen();
  assert.deepEqual(Array.from(state.latestScreenAssets), [], "a successful empty result has no handoff candidates");
  assert.equal(nodes.get("screen-to-backtest").disabled, true);

  await context.runScreen();
  assert.deepEqual(Array.from(state.latestScreenAssets), ["stock:600000.SH"]);
  assert.equal(nodes.get("screen-to-backtest").disabled, false, "a later successful result re-enables handoff");
  context.sendScreenCandidatesToBacktest();
  assert.equal(nodes.get("bt-asset").value, "stock:600000.SH", "handoff sends only the newest successful result");
  assert.equal(state.scopeApplied, true);
}
async function main() {
  const ids = [
    "con-screen-plan-refresh", "con-screen-plan-save", "con-screen-plan-load", "con-screen-plan-run",
    "con-screen-plan-name", "con-screen-plan", "con-screen-revision", "con-screen-run-date",
    "con-screen-plan-status", "con-screen-plan-error", "con-screen-plan-summary", "con-screen-plan-results",
    "con-screen-plan-head", "con-screen-plan-body", "con-screen-plan-warnings", "con-screen-plan-progress",
    "con-screen-plan-progress-bar", "con-screen-plan-progress-text", "con-screen-history-refresh",
    "con-screen-history-empty", "con-screen-history-table", "con-screen-history-body",
    "con-screen-plan-send-backtest", "con-maintenance-workflow", "con-maintenance-options",
    "con-maintenance-kind", "con-maintenance-submit", "con-maintenance-refresh", "con-maintenance-status",
    "con-maintenance-error", "con-maintenance-result", "con-maintenance-progress",
    "con-maintenance-progress-bar", "con-maintenance-progress-text",
  ];
  const nodes = new Map(ids.map((id) => [id, new Element(id)]));
  nodes.get("con-screen-plan-name").value = "expression plan";
  nodes.get("con-screen-run-date").value = "20261201";
  nodes.get("con-maintenance-workflow").value = "daily_update";
  const calls = [];
  const sendCalls = [];
  let savedPlan = null;
  const api = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === "/screen/plans" && options.method === "POST") {
      savedPlan = { plan_id: "plan-new", revision: "rev-1", name: options.body.name,
        mode: "expression", request: options.body.request };
      return { plan: savedPlan };
    }
    if (url === "/screen/plans") return { plans: savedPlan ? [savedPlan] : [] };
    if (url === "/screen/plans/plan-new/versions") return { versions: [{ revision: "rev-1" }] };
    if (url.startsWith("/tasks?kind=screen")) return { tasks: [{
      task_id: "task-screen", kind: "screen", status: "succeeded",
      created_at: "2026-12-08", result_ref: { kind: "screen", id: "screen-old" },
      input_snapshot: { mode: "expression", as_of: "20261201" },
    }] };
    if (url === "/screen/results/screen-old") return {
      schema_version: 1, screen_id: "screen-old", mode: "expression", as_of: "20261201",
      payload: { count: 2, rows: [{ code: "000001.SZ", name: "平安银行", score: 2.3 }, { code: "600000.SH", name: "浦发银行", score: 1.8 }] },
      selection_snapshot: { assets: ["000001.SZ", "600000.SH"] },
    };
    throw new Error("Unexpected API call " + url);
  };
  global.document = { getElementById: (id) => nodes.get(id) || null, querySelectorAll: () => [] };
  global.window = { setTimeout, clearTimeout };
  const source = path.resolve(__dirname, "../app/web/static/consolidation.js");
  delete require.cache[require.resolve(source)];
  require(source);
  window.QBWConsolidation.mount({
    api,
    getScreenRequest: () => ({ expression: "close > 10", as_of: "20261201", universe: "all_a", boards: ["main"] }),
    sendScreenCandidatesToBacktest: (assets) => sendCalls.push(assets),
  });
  await window.QBWConsolidation.routeChanged("screen");
  await nodes.get("con-screen-plan-save").trigger("click");
  const save = calls.find((call) => call.url === "/screen/plans" && call.options.method === "POST");
  assert.deepEqual(JSON.parse(JSON.stringify(save.options.body)), {
    name: "expression plan", mode: "expression",
    request: { expression: "close > 10", as_of: "20261201", universe: "all_a", boards: ["main"] },
  });
  assert.ok(calls.some((call) => call.url === "/tasks?kind=screen&limit=100"),
    "screen history loads only screen tasks in the screening workspace");
  assert.equal(calls.some((call) => /\/factors|\/signals|strategy-configurations|\/strategy-catalog/.test(call.url)), false,
    "the retired factor, signal, configuration and catalog flows are not requested");

  const button = { dataset: { screenResult: "screen-old" } };
  const target = { closest: (selector) => selector === "[data-screen-result]" ? button : null };
  await nodes.get("con-screen-history-body").trigger("click", { target });
  assert.ok(calls.some((call) => call.url === "/screen/results/screen-old"));
  assert.equal(nodes.get("con-screen-plan-summary").hidden, false);
  await nodes.get("con-screen-plan-send-backtest").trigger("click");
  assert.deepEqual(sendCalls, [["stock:000001.SZ", "stock:600000.SH"]]);
  await testCurrentScreenCandidatesExpireAfterFailure();
  process.stdout.write("Expression plan and screen result history workflow passed\n");
}

main().catch((error) => {
  process.stderr.write((error && error.stack) || String(error));
  process.exitCode = 1;
});
