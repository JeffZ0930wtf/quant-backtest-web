"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class Element {
  constructor(id) {
    this.id = id;
    this.dataset = {};
    this.listeners = {};
    this.value = "";
    this.disabled = false;
    this.hidden = false;
    this.readOnly = false;
    this.textContent = "";
    this._html = "";
    this.options = [];
    this.controls = [];
    this.open = false;
    this.style = {};
    this.classList = {
      values: new Set(),
      add(value) { this.values.add(value); },
      remove(value) { this.values.delete(value); },
      contains(value) { return this.values.has(value); },
    };
  }
  showModal() { this.open = true; }
  close() { this.open = false; }
  scrollIntoView() {}
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  querySelectorAll() { return this.controls; }
  querySelector() { return null; }
  dispatchEvent(event) {
    for (const handler of this.listeners[event.type] || []) handler(event);
    return true;
  }
  async trigger(name, supplied = {}) {
    const event = Object.assign({ target: this, preventDefault() {}, stopPropagation() {} }, supplied);
    for (const handler of this.listeners[name] || []) await handler(event);
  }
  set innerHTML(value) {
    this._html = String(value);
    this.options = [...this._html.matchAll(/<option value="([^"]*)"([^>]*)>/g)]
      .map((match) => ({ value: match[1], disabled: /\sdisabled(?:\s|$)/.test(match[2]) }));
    if (!this.options.some((option) => option.value === this.value && !option.disabled)) {
      this.value = (this.options.find((option) => !option.disabled) || {}).value || "";
    }
  }
  get innerHTML() { return this._html; }
}

const appPath = path.resolve(__dirname, "../app/web/static/app.js");
const app = fs.readFileSync(appPath, "utf8");
const strategyTemplate = [
  "from app.backtest.strategy import DecisionStrategy",
  "",
  "class MyStrategy(DecisionStrategy):",
  '    key = "__STRATEGY_KEY__"',
  '    label = "我的策略"',
  "    default_params = {}",
].join("\n");
const actualSources = {
  "0AMV_multidx": fs.readFileSync(path.resolve(__dirname, "../strategies/0AMV_multidx.py"), "utf8"),
  "b1-gate-v5": fs.readFileSync(path.resolve(__dirname, "../strategies/b1-gate-v5.py"), "utf8"),
};
function functionSource(name) {
  const plainStart = app.indexOf("  function " + name + "("); const asyncStart = app.indexOf("  async function " + name + "("); const start = asyncStart >= 0 && (plainStart < 0 || asyncStart < plainStart) ? asyncStart : plainStart;
  assert.ok(start >= 0, "app.js should define " + name);
  const end = app.indexOf("\n  }", start);
  assert.ok(end > start, "could not locate app.js function " + name);
  return app.slice(start, end + 4);
}
function evaluate(name, values) {
  return vm.runInNewContext(functionSource(name) + "\n" + name, values);
}

async function testNewStrategyTemplateFailurePreservesDraftAndLateResponseIsIgnored() {
  const source = { value: "existing unsaved source" };
  const error = { textContent: "" };
  const nodes = new Map([["strategy-source", source], ["strategy-error", error]]);
  const state = { strategySelectionVersion: 0, selectedStrategy: "existing" };
  const failedCalls = [];
  const failureContext = {
    state, window: { prompt: () => "new-draft" },
    STRATEGY_KEY_PATTERN: /^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/,
    $: (id) => nodes.get(id) || null, clearStrategyFeedback() {},
    api: async (url) => { failedCalls.push(url); throw new Error("template offline"); },
    showError(_id, reason) { error.textContent = reason.message; },
  };
  await evaluate("newStrategy", failureContext)();
  assert.deepEqual(failedCalls, ["/strategies/template/source?key=new-draft"]);
  assert.equal(source.value, "existing unsaved source", "template failure leaves the current editor draft unchanged");
  assert.equal(state.selectedStrategy, "existing");
  assert.match(error.textContent, /template offline/);

  let resolveTemplate;
  const pendingContext = {
    state: { strategySelectionVersion: 3, selectedStrategy: "existing" },
    window: { prompt: () => "late-draft" },
    STRATEGY_KEY_PATTERN: /^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/,
    $: (id) => nodes.get(id) || null, clearStrategyFeedback() {},
    api: async () => new Promise((resolve) => { resolveTemplate = resolve; }),
    showError() {},
  };
  const pending = evaluate("newStrategy", pendingContext)();
  pendingContext.state.strategySelectionVersion += 1;
  resolveTemplate({ key: "late-draft", source: "late template source" });
  await pending;
  assert.equal(source.value, "existing unsaved source", "a template response from an older selection cannot replace a newer draft");
  assert.equal(pendingContext.state.selectedStrategy, "existing");
}

async function main() {
  await testNewStrategyTemplateFailurePreservesDraftAndLateResponseIsIgnored();
  const nodes = new Map([
    "strategy-key", "strategy-label", "strategy-source", "strategy-current", "strategy-sub",
    "strategy-save-as-dialog", "strategy-save-as-form", "strategy-save-as-key", "strategy-save-as-label",
    "strategy-save-as-error", "strategy-save-as-cancel", "strategy-save-as-submit",
    "strategy-lines", "strategy-save", "strategy-validate", "strategy-go-backtest", "strategy-fullscreen",
    "strategy-editor-panel", "strategy-run",
    "strategy-delete", "strategy-error", "strategy-warnings", "strategy-preview",
    "strategies-list", "strategies-empty", "bt-strategy", "bt-params",
    "bt-params-json", "bt-asset", "bt-start", "bt-end", "bt-initial-cash", "bt-universe-label", "bt-asset-hint",
    "bt-adjust", "bt-loading", "bt-result", "bt-error",
    "bt-task-progress", "bt-task-progress-title", "bt-task-progress-status", "bt-task-progress-bar",
    "bt-task-progress-detail", "bt-task-stop",
    "backtest-form", "workspace-backtest", "history-refresh", "history-filter", "history-body",
  ].map((id) => [id, new Element(id)]));
  const calls = [];
  const active = [
    { key: "0AMV_multidx", label: "活跃市值多指数组合", description: "测试指数配置", default_params: { peak_stop: 0.03, sleeves: "idx2000:0.7,idx500:0.2,idx300:0.1" },
      ui: { parameters: {
        peak_stop: { label: "峰值回撤止损", group: "退出", type: "ratio_percent", scale: 100, step: 0.1 },
        sleeves: { label: "指数权重", group: "组合", type: "weights", scale: 100,
          options: [
            { value: "idx2000", label: "中证2000" },
            { value: "idx500", label: "中证500" },
            { value: "idx300", label: "沪深300" },
          ] },
      } }, editable: true,
      requirements: { universe: "index", assets: ["index:000905.SH", "index:000300.SH"] } },
    { key: "b1-gate-v5", label: "B1", default_params: { threshold: 2, exclude_st: true, hold_days: 999, hold_days_enabled: true, min_gain: 3, mv_min: 0, mv_max: 1e9 },
      ui: { parameters: {
        hold_days: { label: "持有期限", group: "退出", type: "integer", min: 0, step: 1 },
        hold_days_enabled: { label: "启用期限退出", group: "退出", type: "boolean" },
        min_gain: { label: "期限内最低涨幅", group: "退出", type: "percent", unit: "%", step: 0.1 },
        mv_min: { label: "市值下限", group: "过滤", type: "money_yi", min: 0, step: 1 },
        mv_max: { label: "市值上限", group: "过滤", type: "money_yi", min: 0, step: 1, blank_value: 1e9 },
      } }, editable: true,
      requirements: { universe: "all_a", assets: [] } },
    { key: "future-alpha", label: "Future alpha", default_params: {}, editable: true },
  ];
  const state = {
    route: "backtest", strategies: [], strategiesLoaded: false, strategySource: "online",
    selectedStrategy: null,
    strategyDirty: false, strategyLoadedKey: null, strategyLabelOriginal: "", strategyLabelDirty: false,
    strategyListErrors: Object.create(null),
    strategySelectionVersion: 0,
    backtestParamsDrafts: Object.create(null), backtestParamsActiveKey: null,
    backtestTaskPromise: null, backtestTaskSubmission: null, backtestLatestTask: null,
    backtestCancelRequestPending: false,
    universeDrafts: Object.create(null), selectedHistoryId: null,
  };
  let requestedCloneKey = "new-alpha";
  let lastValidation = null;
  let deferBacktest = false;
  let onBacktestPending = null;
  let completeBacktest = null;
  let deferredCreateKey = null;
  let onCreatePending = null;
  let completeCreate = null;
  let uuidCounter = 0;
  const storage = new Map();
  const windowObject = {
    prompt: () => requestedCloneKey,
    confirm: () => true,
    location: { hash: "" },
    showBacktestTab: (name) => { windowObject.lastBacktestTab = name; },
    setTimeout,
    crypto: { randomUUID: () => "12345678-1234-4234-8234-" + String(++uuidCounter).padStart(12, "0") },
    localStorage: {
      getItem(key) { return storage.has(key) ? storage.get(key) : null; },
      setItem(key, value) { storage.set(key, String(value)); },
      removeItem(key) { storage.delete(key); },
    },
  };
  const context = {
    state, window: windowObject,
    Event: class { constructor(type) { this.type = type; } },
    $: (id) => nodes.get(id) || null,
    STRATEGY_LABELS: {},
    PARAM_LABELS: { threshold: "阈值" },
    GLOBAL_PARAM_KEYS: new Set(["initial_cash", "start_date", "end_date", "adjust"]),
    STRATEGY_KEY_PATTERN: /^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/,
    STRATEGY_SOURCE_LIMIT: 200000,
    escapeHtml: (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
    }[char])),
    api: async (url, options = {}) => {
      calls.push({ url, options });
      if (url === "/strategies" && options.method === "POST") {
        if (active.some((item) => item.key === options.body.key)) throw new Error("duplicate strategy key");
        if (deferredCreateKey === options.body.key) {
          await new Promise((resolve) => {
            completeCreate = resolve;
            if (onCreatePending) onCreatePending();
          });
        }
        active.push({ key: options.body.key, label: lastValidation.label, default_params: lastValidation.default_params, editable: true });
        return { ok: true, strategy: { key: options.body.key } };
      }
      if (url === "/strategies") return { strategies: active };
      if (url.startsWith("/strategies/template/source?key=")) {
        const key = decodeURIComponent(url.slice("/strategies/template/source?key=".length));
        return { key, source: strategyTemplate.replace("__STRATEGY_KEY__", key) };
      }
      if (url === "/strategies/new-alpha") return { key: "new-alpha", source: "source-from-server" };
      const strategyPath = url.match(/^\/strategies\/([^/]+)$/);
      if (strategyPath && !options.method) {
        const key = decodeURIComponent(strategyPath[1]);
        if (actualSources[key]) return { key, source: actualSources[key] };
        if (key === "draft-alpha") return { key, source: strategyTemplate.replace("__STRATEGY_KEY__", key) };
      }
      if (url === "/strategies/validate") {
        const body = options.body || {};
        const sourceText = String(body.source);
        const label = body.label || (sourceText.includes("direct code label") ? "Direct source label"
          : sourceText.includes("AMV 中文") ? "AMV 中文 \"quoted\"" : "Source label");
        lastValidation = {
          valid: true,
          key: body.key || "new-alpha",
          label,
          default_params: body.params || {},
          source: "normalized-source:" + (body.key || "new-alpha") + ":" + label,
        };
        return lastValidation;
      }
      if (url === "/backtest/run") {
        return { task_id: String(options.body.submission_id).replace(/-/g, ""), status: "queued" };
      }
      if (url.startsWith("/tasks/")) {
        const taskId = url.slice("/tasks/".length);
        const success = () => ({
          task_id: taskId, status: "succeeded", progress: { done: 3, total: 3 },
          result_ref: { kind: "backtest", id: "bt-1" },
        });
        if (!deferBacktest) return success();
        return new Promise((resolve) => {
          completeBacktest = () => resolve(success());
          if (onBacktestPending) onBacktestPending();
        });
      }
      if (url === "/backtests/bt-1?workspace=true") {
        return { backtest_id: "bt-1", status: "succeeded", result: { metrics: {}, trades: [], payload: {} } };
      }
      if (url.startsWith("/strategies/") && options.method === "PUT") {
        return { ok: true, strategy: { key: "new-alpha" } };
      }
      throw new Error("Unexpected API call " + url);
    },
    sleep: async () => {},
    renderStrategyParams() {},
    updateStrategyDescription() {},
    renderStrategyList() {},
    setStrategyButtons() {},
    clearStrategyFeedback() {},
    updateStrategyLines() {},
    showError(id, error) { nodes.get(id).textContent = error.message; },
    errorDetail: (error) => error && error.message || String(error),
    hideError() {},
    renderStrategyErrors() {},
    renderWarnings() {},
    renderStrategyPreview() {},
    renderBacktestResult() {},
    loadHistory: async () => {},
    setLoading() {},
    toast() {},
    backtestBody: (strategy, form) => ({ strategy, form }),
    strategyDraftKey: () => nodes.get("strategy-key").value,
    readStrategyDraft: () => nodes.get("strategy-source").value,
    withButton: async (_button, _label, action) => action(),
    loadStrategies: async () => {},
    strategyParamFields: () => [],
    strategyWeightValues: () => ({}),
    strategyScopeSummary: () => "",
    syncStrategyActions() {},
    strategyLabel: (key) => key,
    strategyUniverseConfig: () => ({ mode: "input" }),
    parseUniverse: (value) => String(value).split(","),
    parseAssetList: (value) => String(value).trim()
      ? String(value).split(",").map((raw) => {
          const token = raw.trim();
          const split = token.indexOf(":");
          const type = split > 0 && ["stock", "index", "etf"].includes(token.slice(0, split)) ? token.slice(0, split) : "stock";
          return { asset_type: type, code: split > 0 ? token.slice(split + 1) : token };
        })
      : [],
    collectParams: () => ({}),
    fmtInt: String,
    fmtMoney: String,
    fmtPct: String,
    renderSummary() {},
    scheduleBacktestPreview() {},
    saveBacktestParamsDraft() {},
    saveBacktestEngineDraft() {},
    activateBacktestEngineDraft() {},
    bindExperimentHistory() {},
    showBacktestTab() {},
    refreshBacktestPreview: async () => {},
    prepareBacktestRunBody: async (body) => Object.assign({}, body, { expected_source_hash: "source-hash" }),
  };
  context.setStrategyButtons = (enabled) => {
    for (const [name, on] of Object.entries(enabled)) {
      const node = nodes.get("strategy-" + name);
      if (node) node.disabled = !on;
    }
  };
  context.normalizeStrategyList = evaluate("normalizeStrategyList", context);
  context.universeDraftKey = evaluate("universeDraftKey", context);
  context.currentStrategy = evaluate("currentStrategy", context);
  context.setStrategyLabel = evaluate("setStrategyLabel", context);
  context.strategyLabelChanged = evaluate("strategyLabelChanged", context);
  context.captureStrategyEditorSnapshot = evaluate("captureStrategyEditorSnapshot", context);
  context.strategyEditorSnapshotMatches = evaluate("strategyEditorSnapshotMatches", context);
  context.strategyValidationBody = evaluate("strategyValidationBody", context);
  context.requestStrategyValidation = evaluate("requestStrategyValidation", context);
  context.applyValidatedStrategy = evaluate("applyValidatedStrategy", context);
  context.submitStrategyClone = evaluate("submitStrategyClone", context);
  context.readJsonParams = evaluate("readJsonParams", context);
  context.strategyParamDefaultValue = evaluate("strategyParamDefaultValue", context);
  context.strategyWeightValues = evaluate("strategyWeightValues", context);
  context.strategyParamFields = evaluate("strategyParamFields", context);
  context.activateBacktestParams = evaluate("activateBacktestParams", context);
  context.compatibleStrategyParams = evaluate("compatibleStrategyParams", context);
  context.collectParams = evaluate("collectParams", context);
  context.strategyItemHtml = evaluate("strategyItemHtml", context);
  context.strategyUniverseConfig = evaluate("strategyUniverseConfig", context);
  context.strategyScopeSummary = evaluate("strategyScopeSummary", context);
  context.universeDefault = evaluate("universeDefault", context);
  context.parseUniverse = evaluate("parseUniverse", context);
  context.backtestUniverse = evaluate("backtestUniverse", context);
  context.newBacktestSubmission = evaluate("newBacktestSubmission", context);
  context.readBacktestSubmission = evaluate("readBacktestSubmission", context);
  context.saveBacktestSubmission = evaluate("saveBacktestSubmission", context);
  context.clearBacktestSubmission = evaluate("clearBacktestSubmission", context);
  context.backtestTaskCancelCode = evaluate("backtestTaskCancelCode", context);
  context.updateBacktestHistoryTaskRow = evaluate("updateBacktestHistoryTaskRow", context);
  context.updateBacktestTaskProgress = evaluate("updateBacktestTaskProgress", context);
  context.waitForBacktestTask = evaluate("waitForBacktestTask", context);
  context.startBacktestTask = evaluate("startBacktestTask", context);
  context.renderBacktestRecord = evaluate("renderBacktestRecord", context);
  context.renderStrategyErrors = evaluate("renderStrategyErrors", context);
  context.applyUniverseMode = evaluate("applyUniverseMode", context);
  context.goToStrategyBacktest = evaluate("goToStrategyBacktest", context);
  context.syncStrategyActions = () => {};
  context.syncStageControls = evaluate("syncStageControls", context);
  context.renderStrategyParams = evaluate("renderStrategyParams", context);
  context.bindBacktest = evaluate("bindBacktest", context);
  assert.deepEqual(Array.from(context.parseUniverse("")), [],
    "an intentionally blank universe is valid for requirements(universe='all_a')");
  assert.equal(context.strategyUniverseConfig({ requirements: { universe: "all_a", assets: [] } }).required, false);
  assert.deepEqual(
    Array.from(context.strategyUniverseConfig({ requirements: { universe: "index", assets: ["index:000905.SH"] } }).assets),
    ["index:000905.SH"],
    "fixed assets come from catalog requirements rather than hard-coded strategy keys",
  );
  context.renderStrategyList = evaluate("renderStrategyList", context);
  context.loadStrategiesCatalog = evaluate("loadStrategiesCatalog", context);
  context.loadStrategies = evaluate("loadStrategies", context);
  await context.loadStrategies();
  assert.deepEqual(
    Array.from(state.strategies, (item) => item.name),
    ["0AMV_multidx", "b1-gate-v5", "future-alpha"],
    "all source catalog entries, including a future valid key, share one editable strategy list",
  );
  assert.equal(state.strategies[0].execution_param_keys, undefined, "strategy metadata no longer exposes hidden engine fields");
  assert.ok(nodes.get("bt-strategy").innerHTML.includes('value="future-alpha"'));
  context.renderStrategyErrors(["invalid syntax (<validation>, line 4)"]);
  assert.ok(nodes.get("strategy-error").innerHTML.includes('data-strategy-error-line="4"'),
    "syntax validation errors expose a direct jump to their source line");

  nodes.get("bt-strategy").value = "0AMV_multidx";
  const weightFields = context.strategyParamFields(
    context.currentStrategy().params, context.currentStrategy().ui, context.currentStrategy(),
  );
  const sleevesField = weightFields.find((field) => field.key === "sleeves");
  assert.equal(sleevesField.paramType, "weights");
  assert.equal(sleevesField.options.length, 3, "weight metadata must not append the raw source string as a fourth index");
  assert.deepEqual(JSON.parse(JSON.stringify(sleevesField.value)), { idx2000: 70, idx500: 20, idx300: 10 });
  context.renderStrategyParams();
  const weightKeys = [...nodes.get("bt-params").innerHTML.matchAll(/data-weight-key="([^"]+)"/g)].map((match) => match[1]);
  assert.deepEqual(weightKeys, ["idx2000", "idx500", "idx300"], "the rendered weight editor has exactly three independent inputs");
  nodes.get("bt-params").controls = [
    { dataset: { param: "sleeves", paramType: "weights", weightKey: "idx2000" }, value: "0" },
    { dataset: { param: "sleeves", paramType: "weights", weightKey: "idx500" }, value: "50" },
    { dataset: { param: "sleeves", paramType: "weights", weightKey: "idx300" }, value: "0" },
  ];
  assert.equal(context.collectParams().sleeves, "idx2000:0,idx500:50,idx300:0",
    "zero weights serialize independently and retain the percentage controls' values");
  nodes.get("bt-params").controls = [];
  nodes.get("bt-strategy").value = "b1-gate-v5";
  const b1Fields = context.strategyParamFields(context.currentStrategy().params, context.currentStrategy().ui, context.currentStrategy());
  assert.equal(b1Fields.find((field) => field.key === "mv_max").value, "",
    "the no-upper-bound sentinel renders as an empty cap field");
  nodes.get("bt-params").controls = [
    { dataset: { param: "mv_min", paramType: "money_yi" }, value: "0" },
    { dataset: { param: "mv_max", paramType: "money_yi" }, value: "" },
  ];
  const scopeParams = context.collectParams();
  assert.equal(scopeParams.mv_min, 0, "explicit zero remains a real lower bound value");
  assert.equal(scopeParams.mv_max, undefined, "an empty upper cap omits the override and preserves the unlimited default");
  nodes.get("bt-params").controls = [];

  nodes.get("bt-asset").value = "etf:512100.SH";
  context.bindBacktest();
  nodes.get("bt-strategy").value = "b1-gate-v5";
  await nodes.get("bt-strategy").trigger("change");
  context.applyUniverseMode();
  assert.equal(nodes.get("bt-asset").value, "",
    "B1 all_a ignores a stale ETF placeholder and defaults to an empty user scope");
  assert.equal(nodes.get("bt-asset").required, false);
  nodes.get("bt-asset").value = "stock:000001.SZ";
  await nodes.get("bt-asset").trigger("input");
  nodes.get("bt-strategy").value = "0AMV_multidx";
  await nodes.get("bt-strategy").trigger("change");
  assert.equal(nodes.get("bt-asset").disabled, true);
  assert.equal(nodes.get("bt-asset").value, "固定组合 · 2 个标的");
  assert.deepEqual(
    Array.from(context.backtestUniverse(context.currentStrategy(), nodes.get("bt-asset").value)),
    ["index:000905.SH", "index:000300.SH"],
    "the compact fixed-scope label still serializes the exact requirements assets",
  );
  nodes.get("bt-strategy").value = "b1-gate-v5";
  await nodes.get("bt-strategy").trigger("change");
  assert.equal(nodes.get("bt-asset").value, "stock:000001.SZ",
    "a user-entered B1 subset survives selecting a different requirements universe");

  nodes.get("bt-params-json").value = '{"max_positions":1}';
  nodes.get("bt-strategy").value = "0AMV_multidx";
  await nodes.get("bt-strategy").trigger("change");
  assert.equal(nodes.get("bt-params-json").value, "", "B1 advanced JSON is not sent with AMV");
  assert.equal(context.collectParams().max_positions, undefined, "AMV params omit the previous B1-only key");
  nodes.get("bt-strategy").value = "b1-gate-v5";
  await nodes.get("bt-strategy").trigger("change");
  assert.deepEqual(JSON.parse(nodes.get("bt-params-json").value), { max_positions: 1 }, "B1 advanced JSON is restored to its own draft");
  assert.equal(context.collectParams().max_positions, 1);

  await evaluate("newStrategy", context)();
  const draft = nodes.get("strategy-source").value;
  assert.match(draft, /from app\.backtest\.strategy import DecisionStrategy/);
  assert.match(draft, /class MyStrategy\(DecisionStrategy\)/);
  assert.doesNotMatch(draft, /PresetStrategy|app\.strategy\.api|class MyStrategy\(Strategy\)/);
  assert.match(draft, /key = "new-alpha"/);
  assert.ok(calls.some((call) => call.url === "/strategies/template/source?key=new-alpha"), "new strategy source comes from the template endpoint");

  await evaluate("saveStrategy", context)();
  const create = calls.find((call) => call.url === "/strategies" && call.options.method === "POST");
  assert.ok(create, "an unsaved source is created through POST /strategies");
  const createValidation = calls.find((call) => call.url === "/strategies/validate" && call.options.body.key === "new-alpha");
  assert.ok(createValidation, "creating an unsaved source first validates its key and label");
  assert.deepEqual(
    JSON.parse(JSON.stringify(createValidation.options.body)),
    { source: draft, key: "new-alpha" },
    "an untouched label is omitted from validation so source edits remain authoritative",
  );
  assert.deepEqual(
    JSON.parse(JSON.stringify(create.options.body)),
    { key: "new-alpha", source: "normalized-source:new-alpha:Source label" },
    "create sends the AST-normalized source returned by validation",
  );
  assert.equal(nodes.get("strategy-label").value, "Source label");
  assert.equal(state.strategyDirty, false);

  await evaluate("selectStrategy", context)("new-alpha");
  assert.ok(calls.some((call) => call.url === "/strategies/new-alpha"));
  assert.equal(nodes.get("strategy-source").readOnly, false);
  assert.equal(nodes.get("strategy-source").value, "source-from-server");

  nodes.get("strategy-source").value = "direct code label source";
  await evaluate("validateStrategy", context)();
  const validation = calls.filter((call) => call.url === "/strategies/validate").at(-1);
  assert.deepEqual(
    JSON.parse(JSON.stringify(validation.options.body)),
    { source: "direct code label source", key: "new-alpha" },
    "editing a source label directly never sends the stale catalog label",
  );
  assert.equal(nodes.get("strategy-source").value, "normalized-source:new-alpha:Direct source label");
  assert.equal(nodes.get("strategy-label").value, "Direct source label");

  nodes.get("strategy-source").value = "edited DecisionStrategy source";
  nodes.get("strategy-label").value = "AMV 中文 \"quoted\"";
  await evaluate("strategyLabelChanged", context)();
  const putStart = calls.length;
  await evaluate("saveStrategy", context)();
  const saveValidation = calls.slice(putStart).find((call) => call.url === "/strategies/validate");
  const put = calls.slice(putStart).find((call) => call.url === "/strategies/new-alpha" && call.options.method === "PUT");
  assert.equal(saveValidation.options.body.label, "AMV 中文 \"quoted\"");
  assert.deepEqual(JSON.parse(JSON.stringify(put.options.body)), {
    source: "normalized-source:new-alpha:AMV 中文 \"quoted\"",
  });
  assert.equal(nodes.get("strategy-label").value, "AMV 中文 \"quoted\"");
  assert.equal(state.strategyDirty, false);
  assert.equal(state.strategyLabelDirty, false);

  state.strategyDirty = true;
  const priorHash = windowObject.location.hash;
  windowObject.confirm = () => false;
  context.goToStrategyBacktest();
  assert.equal(windowObject.location.hash, priorHash, "the navigation guard preserves an unsaved editor draft when declined");
  windowObject.confirm = () => true;
  state.strategyDirty = false;
  context.goToStrategyBacktest();
  assert.equal(windowObject.lastBacktestTab, "run", "the editor action opens the backtest run configuration");
  assert.equal(windowObject.location.hash, "#/backtest");
  assert.equal(nodes.get("bt-strategy").value, "new-alpha", "backtest starts with the selected saved strategy");

  const cloneStrategySource = evaluate("cloneStrategySource", context);
  const bindStrategyCloneDialog = evaluate("bindStrategyCloneDialog", context);
  bindStrategyCloneDialog();
  const cloneCases = [
    {
      sourceKey: "0AMV_multidx", cloneKey: "amv-copy", label: "AMV 中文副本",
      param: "peak_stop", control: "3.1", json: '{"peak_stop":0.032,"initial_cash":9000,"start_date":"20260101","end_date":"20261231","adjust":"qfq"}',
      expected: { peak_stop: 0.031 },
    },
    {
      sourceKey: "b1-gate-v5", cloneKey: "b1-copy", label: "B1 \"quoted\" copy",
      param: "exclude_st", control: "false", json: '{"exclude_st":false,"initial_cash":9000,"start_date":"20260101","end_date":"20261231","adjust":"qfq"}',
      expected: { exclude_st: false },
    },
  ];
  for (const item of cloneCases) {
    nodes.get("bt-strategy").value = item.sourceKey;
    await nodes.get("bt-strategy").trigger("change");
    nodes.get("bt-params").controls = [{ dataset: { param: item.param }, value: item.control }];
    nodes.get("bt-params-json").value = item.json;
    const before = calls.length;
    await cloneStrategySource();
    assert.equal(nodes.get("strategy-save-as-dialog").open, true, "save-as opens one dialog for key and name");
    assert.equal(calls.length, before, "opening save-as makes no API request");
    await nodes.get("strategy-save-as-cancel").trigger("click");
    assert.equal(nodes.get("strategy-save-as-dialog").open, false, "cancel closes the dialog");
    assert.equal(calls.length, before, "cancel makes no API request");

    await cloneStrategySource();
    nodes.get("strategy-save-as-key").value = item.cloneKey;
    nodes.get("strategy-save-as-label").value = item.label;
    await nodes.get("strategy-save-as-form").trigger("submit");
    const validationCall = calls.slice(before).find((call) => call.url === "/strategies/validate");
    const createCall = calls.slice(before).find((call) => call.url === "/strategies" && call.options.method === "POST");
    assert.deepEqual(JSON.parse(JSON.stringify(validationCall.options.body)), {
      source: actualSources[item.sourceKey], key: item.cloneKey, label: item.label, params: item.expected,
    }, "save-as validates the untouched source with both identity fields and current effective params only");
    assert.deepEqual(JSON.parse(JSON.stringify(createCall.options.body)), {
      key: item.cloneKey, source: "normalized-source:" + item.cloneKey + ":" + item.label,
    }, "save-as creates the validation response source");
    assert.equal(nodes.get("strategy-save-as-dialog").open, false, "successful save-as closes the dialog");
    assert.deepEqual(
      JSON.parse(JSON.stringify(state.strategies.find((strategy) => strategy.name === item.cloneKey).params)),
      item.expected,
      "the reloaded catalog exposes the specialized defaults for the new strategy",
    );
    assert.ok(nodes.get("bt-strategy").innerHTML.includes('value="' + item.cloneKey + '"'));
    assert.equal(nodes.get("bt-strategy").value, item.cloneKey);
    assert.deepEqual(JSON.parse(JSON.stringify(context.currentStrategy().params)), item.expected,
      "selecting the new strategy uses its reloaded defaults");
    assert.equal(nodes.get("bt-params-json").value, "", "the clone starts without the previous strategy's JSON override draft");
    assert.equal(state.backtestParamsDrafts[item.cloneKey], undefined);
    assert.equal(state.universeDrafts[item.cloneKey], undefined);
    assert.equal(fs.readFileSync(path.resolve(__dirname, "../strategies/" + item.sourceKey + ".py"), "utf8"), actualSources[item.sourceKey], "cloning leaves the original source bytes unchanged");
  }

  nodes.get("bt-strategy").value = "0AMV_multidx";
  await cloneStrategySource();
  nodes.get("strategy-save-as-key").value = "amv-copy";
  nodes.get("strategy-save-as-label").value = "Retry name";
  const duplicateStart = calls.length;
  await nodes.get("strategy-save-as-form").trigger("submit");
  assert.equal(calls.slice(duplicateStart).some((call) => call.url === "/strategies" && call.options.method === "POST"), false,
    "duplicate keys do not create another strategy");
  assert.equal(nodes.get("strategy-save-as-dialog").open, true);
  assert.equal(nodes.get("strategy-save-as-key").value, "amv-copy");
  assert.equal(nodes.get("strategy-save-as-label").value, "Retry name");

  nodes.get("strategy-save-as-dialog").close();
  requestedCloneKey = "saving-race-alpha";
  evaluate("newStrategy", context)();
  const createPending = new Promise((resolve) => { onCreatePending = resolve; });
  deferredCreateKey = "saving-race-alpha";
  const firstRaceSave = evaluate("saveStrategy", context)();
  await createPending;
  nodes.get("strategy-source").value = "newer draft after create started";
  state.strategyDirty = true;
  deferredCreateKey = null;
  onCreatePending = null;
  completeCreate();
  await firstRaceSave;
  assert.equal(state.strategyLoadedKey, "saving-race-alpha",
    "a successfully created draft records its persisted identity even if its source changed during POST");
  assert.equal(nodes.get("strategy-source").value, "newer draft after create started");
  assert.equal(state.strategyDirty, true, "edits made during the first save remain dirty");
  const secondRaceSaveStart = calls.length;
  await evaluate("saveStrategy", context)();
  assert.ok(calls.slice(secondRaceSaveStart).some((call) => call.url === "/strategies/saving-race-alpha" && call.options.method === "PUT"),
    "the newer draft can be saved with PUT after the original create completes");

  nodes.get("strategy-key").value = "b1-gate-v5";
  nodes.get("strategy-source").value = "accidental duplicate key draft";
  state.strategyLoadedKey = null;
  await evaluate("saveStrategy", context)();
  assert.equal(calls.some((call) => call.url === "/strategies/b1-gate-v5" && call.options.method === "PUT"), false,
    "a new draft whose key collides with a repository strategy cannot silently overwrite that strategy");
  assert.match(nodes.get("strategy-error").textContent, /已存在/);

  process.stdout.write("Strategy label, parameter save-as, and source workflow passed\n");
}

main().catch((error) => {
  process.stderr.write((error && error.stack) || String(error));
  process.exitCode = 1;
});
