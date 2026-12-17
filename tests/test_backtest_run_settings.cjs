"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const app = fs.readFileSync(path.resolve(__dirname, "../app/web/static/app.js"), "utf8");
const html = fs.readFileSync(path.resolve(__dirname, "../app/web/static/index.html"), "utf8");

function functionSource(name) {
  const plain = app.indexOf("  function " + name + "(");
  const async = app.indexOf("  async function " + name + "(");
  const start = async >= 0 && (plain < 0 || async < plain) ? async : plain;
  assert.ok(start >= 0, "app.js should define " + name);
  const end = app.indexOf("\n  }", start);
  assert.ok(end > start, "could not locate app.js function " + name);
  return app.slice(start, end + 4);
}

function evaluate(name, context = {}) {
  if (name === "setBacktestEngineForm" || name === "renderBacktestPolicySummary") {
    context.updateBacktestEngineBrief = evaluate("updateBacktestEngineBrief", context);
  }
  return vm.runInNewContext(functionSource(name) + "\n" + name, context);
}

async function testEngineProjectionPreservesFalseZeroAndEmptySchedule() {
  const context = {};
  context.normalizeEngineEnvironment = evaluate("normalizeEngineEnvironment", context);
  context.engineEnvironmentFromPolicy = evaluate("engineEnvironmentFromPolicy", context);
  const project = evaluate("engineOverridesFromPolicy", context);
  const policy = {
    schema_version: 2, model_id: "daily_ohlc_exact", model_version: 1,
    cost: { commission_bps: 0, fixed_fee: 5, min_commission: 0, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 1, allow_fractional: false },
    fee_schedule: [], books: [{ book_id: "strategy-owned", weight: 1 }],
    insufficient_cash: "reject", settlement: "T1", missing_bar: "reject",
    zero_volume: "ignore", missing_volume: "block", terminal: "liquidate",
    sdk_defaults: { timing: "next_open" }, assumptions: { frequency: "daily" },
  };
  assert.deepEqual(JSON.parse(JSON.stringify(project(policy))), {
    cost: { commission_bps: 0, fixed_fee: 5, min_commission: 0, stamp_duty_bps: 0, lot_size: 1, allow_fractional: false },
    fee_schedule: [], insufficient_cash: "reject", settlement: "T1", missing_bar: "reject",
    zero_volume: "ignore", missing_volume: "block", terminal: "liquidate",
  });
}

async function testCashConstraintAndEngineSectionNameMatchRunSettings() {
  assert.match(html, /id="bt-initial-cash"[^>]*min="0"[^>]*step="any"/,
    "any positive historical cash amount must pass native form validation");
  assert.match(html, /<strong id="bt-engine-title">引擎设置<\/strong>/,
    "the third settings block is named as the engine section");
  assert.match(html, /id="bt-fixed-fee"/, "backtest environment exposes per-fill fixed fees");
  assert.match(html, /id="settings-env-fixed-fee"/, "global engine defaults expose the same per-fill fixed fee");
  assert.match(html, /id="settings-env-save"/, "global engine defaults have their own save action");
}

async function testFeeScheduleModeCollectsRowsOrExplicitEmptyArray() {
  const row = (date, buy, sell) => ({ querySelector: (selector) => ({
    "[data-fee-date]": { value: date }, "[data-fee-buy]": { value: buy }, "[data-fee-sell]": { value: sell },
  }[selector]) });
  const values = {
    "bt-commission-bps": { value: "0" }, "bt-fixed-fee": { value: "5" }, "bt-min-commission": { value: "0" }, "bt-stamp-duty-bps": { value: "0" }, "bt-lot-size": { value: "100" },
    "bt-allow-fractional": null, "bt-fee-mode": { value: "schedule" }, "bt-fee-schedule-rows": { querySelectorAll: () => [row("20240102", "0", "2.5")] },
    "bt-insufficient-cash": { value: "reject" }, "bt-settlement": { value: "T1" }, "bt-missing-bar": { value: "wait" },
    "bt-zero-volume": { value: "block" }, "bt-missing-volume": { value: "allow" }, "bt-terminal": { value: "mark" },
  };
  values["bt-allow-fractional"] = { checked: false };
  const context = {
    $: (id) => values[id] || null,
    state: { backtestEnvironmentCurrent: {
      model_id: "daily_ohlc_exact", model_version: 1,
      cost: { commission_bps: 0, fixed_fee: 5, min_commission: 0, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 100, allow_fractional: false },
      fee_schedule: [], insufficient_cash: "reject", settlement: "T1", missing_bar: "wait",
      zero_volume: "block", missing_volume: "allow", terminal: "mark",
    } },
  };
  context.normalizeEngineEnvironment = evaluate("normalizeEngineEnvironment", context);
  context.engineEnvironmentFromPolicy = evaluate("engineEnvironmentFromPolicy", context);
  context.engineOverridesFromPolicy = evaluate("engineOverridesFromPolicy", context);
  context.readEngineEnvironmentForm = evaluate("readEngineEnvironmentForm", context);
  const collect = evaluate("engineOverridesFromForm", context);
  const scheduled = collect();
  assert.deepEqual(JSON.parse(JSON.stringify(scheduled.fee_schedule)), [{ effective_date: "20240102", buy_bps: 0, sell_bps: 2.5 }]);
  assert.equal(scheduled.cost.commission_bps, 0);
  assert.equal(scheduled.cost.fixed_fee, 5);
  assert.equal(scheduled.cost.min_commission, 0);
  assert.equal(scheduled.cost.allow_fractional, false);
  values["bt-fee-mode"].value = "basic";
  assert.deepEqual(JSON.parse(JSON.stringify(collect().fee_schedule)), [], "basic mode explicitly clears the dated schedule");
}

async function testExplicitDatedFeeModeSurvivesEmptyPolicyRefresh() {
  const nodes = new Map([
    ["bt-strategy", { value: "zero-amv" }], ["bt-engine-settings", {}], ["bt-engine-status", { textContent: "" }], ["bt-run", { disabled: false }],
    ["bt-fee-mode", { value: "basic" }], ["bt-fee-schedule-rows", { innerHTML: "", querySelectorAll: () => [] }],
    ["bt-fee-schedule-wrap", { hidden: true }],
  ]);
  const state = {
    strategies: [{ name: "zero-amv" }], backtestFeeModeDraft: null,
    backtestEngineTouched: Object.create(null), backtestEngineDraft: null,
    backtestEnvironmentCurrent: {
      model_id: "daily_ohlc_exact", model_version: 1,
      cost: { commission_bps: 0.8, fixed_fee: 5, min_commission: 0, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 100, allow_fractional: false },
      fee_schedule: [], insufficient_cash: "resize", settlement: "T1", missing_bar: "wait",
      zero_volume: "block", missing_volume: "allow", terminal: "mark",
    },
  };
  const context = {
    state, $: (id) => nodes.get(id) || null, escapeHtml: String,
    currentStrategy: () => state.strategies[0],
    engineOverridesFromPolicy: () => ({ cost: {}, fee_schedule: [] }),
    engineEnvironmentFromPolicy: () => state.backtestEnvironmentCurrent,
    mergeEngineOverrides: (_base, draft) => draft,
    engineOverridesFromForm: () => ({ cost: {}, fee_schedule: [] }),
    renderBacktestPolicySummary() {},
    setBacktestEngineForm: null,
  };
  context.engineOverrideFieldFromTarget = evaluate("engineOverrideFieldFromTarget", context);
  context.saveBacktestEngineDraft = evaluate("saveBacktestEngineDraft", context);
  nodes.get("bt-fee-mode").value = "schedule";
  context.saveBacktestEngineDraft(true, null, { id: "bt-fee-mode" });
  assert.equal(state.backtestFeeModeDraft, "schedule", "the user's selected mode is saved independently from fee rows");
  context.updateBacktestFeeScheduleVisibility = evaluate("updateBacktestFeeScheduleVisibility", context);
  context.backtestFeeScheduleRowHtml = evaluate("backtestFeeScheduleRowHtml", context);
  context.renderBacktestFeeScheduleRows = evaluate("renderBacktestFeeScheduleRows", context);
  context.setBacktestEngineForm = evaluate("setBacktestEngineForm", context);
  context.applyPreparedBacktest = evaluate("applyPreparedBacktest", context);
  context.applyPreparedBacktest({ strategy: { source_hash: "hash" }, execution_policy: { fee_schedule: [] } }, { strategyKey: "zero-amv" });
  assert.equal(nodes.get("bt-fee-mode").value, "schedule", "an explicitly selected empty dated table is preserved by prepare");
  assert.equal(nodes.get("bt-fee-schedule-wrap").hidden, false, "the empty dated table and add-row control stay visible");
  assert.equal(nodes.get("bt-fee-schedule-rows").innerHTML, "", "prepare does not invent a fee row");
}

async function testEnginePolicySummaryUsesUserFacingSemantics() {
  const nodes = new Map(["bt-engine-model", "bt-engine-books"].map((id) => [id, { textContent: "", title: "" }]));
  const context = { state: {}, $: (id) => nodes.get(id) || null, SLEEVE_LABELS: {}, fmtPct: String };
  evaluate("renderBacktestPolicySummary", context)({
    model_id: "daily_ohlc_exact", model_version: 1, assumptions: { frequency: "daily" }, books: [],
  });
  assert.equal(nodes.get("bt-engine-model").textContent, "日线开盘/收盘价成交 · 零价格滑点 · 暂不支持真实日内撮合");
  assert.match(nodes.get("bt-engine-model").title, /daily_ohlc_exact v1/,
    "model identifiers remain available as secondary technical detail");
}

async function testOnlyChangedEngineFieldsOverrideNewPolicyDefaults() {
  const helpers = {};
  const subset = helpers.engineOverridesForTouchedFields = evaluate("engineOverridesForTouchedFields", helpers);
  const merge = evaluate("mergeEngineOverrides", helpers);
  const base = {
    cost: { commission_bps: 1, fixed_fee: 5, min_commission: 8, stamp_duty_bps: 2, lot_size: 100, allow_fractional: false },
    fee_schedule: [{ effective_date: "20260101", buy_bps: 1, sell_bps: 3 }],
    insufficient_cash: "resize", settlement: "T0", missing_bar: "wait", zero_volume: "block", missing_volume: "allow", terminal: "mark",
  };
  const draft = {
    cost: { commission_bps: 0, fixed_fee: 0, min_commission: 5, stamp_duty_bps: 0, lot_size: 100, allow_fractional: false },
    fee_schedule: [], insufficient_cash: "reject", settlement: "T1", missing_bar: "reject", zero_volume: "ignore", missing_volume: "block", terminal: "liquidate",
  };
  const touched = { "cost.commission_bps": true, "cost.fixed_fee": true, terminal: true };
  assert.deepEqual(JSON.parse(JSON.stringify(subset(draft, touched))), {
    cost: { commission_bps: 0, fixed_fee: 0 }, terminal: "liquidate",
  });
  assert.deepEqual(JSON.parse(JSON.stringify(merge(base, draft, touched))), {
    ...base, cost: { ...base.cost, commission_bps: 0, fixed_fee: 0 }, terminal: "liquidate",
  }, "unchanged fields take newly prepared defaults while custom fields remain");
}

async function testEngineDraftDoesNotDependOnSelectedStrategy() {
  const nodes = new Map([
    ["bt-engine-settings", {}], ["bt-strategy", { value: "0AMV_multidx" }],
    ["bt-fixed-fee", { value: "0" }], ["bt-fee-mode", { value: "basic" }], ["bt-fee-schedule-rows", { querySelectorAll: () => [] }],
  ]);
  const state = {
    strategies: [{ name: "0AMV_multidx" }, { name: "b1-gate-v5" }],
    backtestEnvironmentCurrent: {
      model_id: "daily_ohlc_exact", model_version: 1,
      cost: { commission_bps: 0.8, fixed_fee: 5, min_commission: 0, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 100, allow_fractional: false },
      fee_schedule: [], insufficient_cash: "resize", settlement: "T1", missing_bar: "wait",
      zero_volume: "block", missing_volume: "allow", terminal: "mark",
    },
  };
  const context = {
    state, $: (id) => nodes.get(id) || null, currentStrategy: () => state.strategies.find((item) => item.name === nodes.get("bt-strategy").value),
    engineOverridesFromForm: () => ({ cost: { fixed_fee: 0 }, fee_schedule: [] }),
  };
  context.engineOverrideFieldFromTarget = evaluate("engineOverrideFieldFromTarget", context);
  context.saveBacktestEngineDraft = evaluate("saveBacktestEngineDraft", context);
  context.saveBacktestEngineDraft(true, null, { id: "bt-fixed-fee" });
  nodes.get("bt-strategy").value = "b1-gate-v5";
  context.saveBacktestEngineDraft(false);
  assert.deepEqual(JSON.parse(JSON.stringify(state.backtestEngineDraft)), { cost: { fixed_fee: 0 }, fee_schedule: [] },
    "strategy selection keeps one shared environment draft");
  assert.equal(state.backtestEngineDrafts, undefined, "engine drafts are not keyed by strategy");
  assert.equal(state.backtestEngineDraft.cost.fixed_fee, 0, "the single run environment keeps its fixed fee edit across strategies");
  assert.deepEqual(JSON.parse(JSON.stringify(state.backtestEngineTouched)), { "cost.fixed_fee": true });
}

async function testLegacyPolicyWithoutFixedFeeProjectsZero() {
  const context = {};
  context.normalizeEngineEnvironment = evaluate("normalizeEngineEnvironment", context);
  context.engineEnvironmentFromPolicy = evaluate("engineEnvironmentFromPolicy", context);
  const project = evaluate("engineOverridesFromPolicy", context);
  const policy = {
    schema_version: 2, model_id: "daily_ohlc_exact", model_version: 1,
    cost: { commission_bps: 0.8, min_commission: 5, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 100, allow_fractional: false },
    fee_schedule: [], books: [{ book_id: "main", weight: 1 }],
    insufficient_cash: "resize", settlement: "T1", missing_bar: "wait", zero_volume: "block", missing_volume: "allow", terminal: "mark",
  };
  assert.equal(project(policy).cost.fixed_fee, 0, "legacy schema-v2 policy must retain its historical zero fixed fee");
}

async function testSettingsEnvironmentGetPutUsesSharedProjectionAndDoesNotTouchRunDraft() {
  const environment = {
    cost: { commission_bps: 0.8, fixed_fee: 5, min_commission: 0, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 100, allow_fractional: false },
    fee_schedule: [], model_id: "daily_ohlc_exact", model_version: 1,
    insufficient_cash: "resize", settlement: "T1", missing_bar: "wait",
    zero_volume: "block", missing_volume: "allow", terminal: "mark",
  };
  const ids = [
    "settings-env-status", "settings-env-save", "settings-env-error", "settings-env-form",
    "settings-env-commission-bps", "settings-env-fixed-fee", "settings-env-min-commission",
    "settings-env-stamp-duty-bps", "settings-env-lot-size", "settings-env-allow-fractional",
    "settings-env-fee-mode", "settings-env-fee-schedule-rows", "settings-env-fee-schedule-wrap",
    "settings-env-insufficient-cash", "settings-env-settlement", "settings-env-missing-bar",
    "settings-env-zero-volume", "settings-env-missing-volume", "settings-env-terminal",
  ];
  const nodes = new Map(ids.map((id) => [id, { id, value: "", checked: false, hidden: false, disabled: false, innerHTML: "", querySelectorAll: () => [] }]));
  const calls = [];
  const state = { backtestEnvironmentCurrent: { marker: "unchanged" } };
  const context = {
    state, $: (id) => nodes.get(id) || null, hideError() {}, toast() {},
    showError(_id, error) { throw error; },
    api: async (url, options = {}) => {
      calls.push({ url, options });
      return options.method === "PUT" ? { environment: options.body.environment, source: "stored" } : { environment, source: "factory" };
    },
  };
  context.normalizeEngineEnvironment = evaluate("normalizeEngineEnvironment", context);
  context.serializeEngineEnvironment = evaluate("serializeEngineEnvironment", context);
  context.updateBacktestFeeScheduleVisibility = evaluate("updateBacktestFeeScheduleVisibility", context);
  context.backtestFeeScheduleRowHtml = evaluate("backtestFeeScheduleRowHtml", { escapeHtml: String });
  context.renderBacktestFeeScheduleRows = evaluate("renderBacktestFeeScheduleRows", context);
  context.setBacktestEngineForm = evaluate("setBacktestEngineForm", context);
  context.readEngineEnvironmentForm = evaluate("readEngineEnvironmentForm", context);
  context.loadSettingsEngineEnvironment = evaluate("loadSettingsEngineEnvironment", context);
  context.saveSettingsEngineEnvironment = evaluate("saveSettingsEngineEnvironment", context);
  await context.loadSettingsEngineEnvironment();
  assert.equal(nodes.get("settings-env-fixed-fee").value, "5");
  nodes.get("settings-env-fixed-fee").value = "0";
  nodes.get("settings-env-min-commission").value = "3";
  const saved = await context.saveSettingsEngineEnvironment();
  assert.equal(calls[0].url, "/settings/engine-environment");
  assert.equal(calls[1].url, "/settings/engine-environment");
  assert.equal(calls[1].options.method, "PUT");
  assert.equal(calls[1].options.body.environment.cost.fixed_fee, 0);
  assert.equal(calls[1].options.body.environment.cost.min_commission, 3);
  assert.equal(saved.cost.fixed_fee, 0);
  assert.deepEqual(JSON.parse(JSON.stringify(state.backtestEnvironmentCurrent)), { marker: "unchanged" },
    "saving global defaults does not replace the current run environment draft");
}

async function testHistoryFeeCleanupUsesFullExplicitPolicyBeforeNormalPreview() {
  const policy = {
    schema_version: 2, model_id: "daily_ohlc_exact", model_version: 1,
    cost: { commission_bps: 0.8, min_commission: 5, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 100, allow_fractional: false },
    fee_schedule: [], books: [{ book_id: "main", weight: 1 }],
    insufficient_cash: "resize", settlement: "T1", missing_bar: "wait", zero_volume: "block", missing_volume: "allow", terminal: "mark",
  };
  const nodes = new Map([
    ["bt-strategy", { value: "b1-gate-v5" }], ["bt-engine-settings", {}], ["bt-engine-status", { textContent: "" }],
    ["bt-run", { disabled: true }], ["bt-params-json", { value: "{\"cost_bps\":0.8,\"peak_stop\":0.04}" }],
  ]);
  const state = {
    backtestPreviewRequestId: 0, backtestEngineTouched: { "*": true }, backtestEngineEnvironmentInvalid: false,
    backtestHistoryPolicyForMigration: { strategyKey: "b1-gate-v5", policy },
    strategies: [{ name: "b1-gate-v5", params: { peak_stop: 0.03 } }],
  };
  let requestBody;
  const context = {
    state, $: (id) => nodes.get(id) || null,
    currentBacktestBody: () => ({ strategy: { name: "b1-gate-v5", params: { cost_bps: 0.8, peak_stop: 0.04 } }, universe: [] }),
    engineOverridesFromForm() { throw new Error("legacy environment must use its full saved policy for the migration prepare"); },
    engineOverridesForTouchedFields: evaluate("engineOverridesForTouchedFields"),
    engineOverridesFromPolicy: () => ({}), renderBacktestPolicySummary() {},
    setBacktestEngineForm() {}, errorDetail: (error) => error.message,
    strategyParamFields: () => [{ key: "peak_stop" }], renderStrategyParams() {},
    api: async (_url, options) => {
      requestBody = options.body;
      return {
        request: { strategy: { params: { peak_stop: 0.04 } } },
        strategy: { source_hash: "hash" }, execution_policy: policy,
        notices: [{ code: "legacy_execution_params_removed", fields: ["cost_bps"], message: "旧费用参数已迁移" }],
      };
    },
  };
  context.prepareBacktestRunBody = evaluate("prepareBacktestRunBody", context);
  context.applyPreparedBacktest = (prepared) => { state.backtestPreviewHash = prepared.strategy.source_hash; };
  context.refreshBacktestPreview = evaluate("refreshBacktestPreview", context);
  await context.refreshBacktestPreview();
  assert.deepEqual(JSON.parse(JSON.stringify(requestBody.execution_policy)), policy);
  assert.equal(requestBody.engine_overrides, undefined, "explicit policy and engine overrides are mutually exclusive");
  assert.deepEqual(JSON.parse(nodes.get("bt-params-json").value), {},
    "the backend response supplies the clean parameter object after the legacy fee migration");
  assert.deepEqual(JSON.parse(JSON.stringify(state.backtestParamValuesDrafts["b1-gate-v5"])), { peak_stop: 0.04 });
  assert.equal(state.backtestHistoryPolicyForMigration, null,
    "after migration, later previews recompose strategy books from its current business params");
  assert.equal(state.backtestPreviewHash, "hash");
}

async function testLoadingDefaultClearsHistoricalBasicFeeModeAndAdoptsDefaultSchedule() {
  const environment = {
    cost: { commission_bps: 0.8, fixed_fee: 5, min_commission: 0, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 100, allow_fractional: false },
    fee_schedule: [{ effective_date: "20260101", buy_bps: 0.5, sell_bps: 1.5 }],
    model_id: "daily_ohlc_exact", model_version: 1,
    insufficient_cash: "resize", settlement: "T1", missing_bar: "wait",
    zero_volume: "block", missing_volume: "allow", terminal: "mark",
  };
  const policy = { ...environment, schema_version: 2, books: [{ book_id: "main", weight: 1 }] };
  const nodeIds = [
    "bt-engine-settings", "bt-engine-status", "bt-engine-model", "bt-engine-books", "bt-run", "bt-strategy",
    "bt-commission-bps", "bt-fixed-fee", "bt-min-commission", "bt-stamp-duty-bps", "bt-lot-size", "bt-allow-fractional",
    "bt-fee-mode", "bt-fee-schedule-rows", "bt-fee-schedule-wrap", "bt-insufficient-cash", "bt-settlement",
    "bt-missing-bar", "bt-zero-volume", "bt-missing-volume", "bt-terminal",
  ];
  const nodes = new Map(nodeIds.map((id) => [id, { id, value: "", checked: false, hidden: false, disabled: false, textContent: "", title: "", innerHTML: "", options: [], querySelectorAll: () => [] }]));
  nodes.get("bt-strategy").value = "b1-gate-v5";
  const state = {
    backtestPreviewRequestId: 0, backtestEngineTouched: { "*": true },
    backtestEngineDraft: { cost: { fixed_fee: 0 }, fee_schedule: [] }, backtestFeeModeDraft: "basic",
    backtestEnvironmentCurrent: { ...environment, fee_schedule: [] }, backtestEngineEnvironmentInvalid: false,
  };
  const calls = [];
  const context = {
    state, $: (id) => nodes.get(id) || null,
    api: async (url, options = {}) => {
      calls.push({ url, options });
      if (url === "/settings/engine-environment") return { environment, source: "stored" };
      if (url === "/backtest/prepare") return {
        request: { strategy: { name: "b1-gate-v5", params: {} } },
        strategy: { source_hash: "default-hash" }, execution_policy: policy,
      };
      throw new Error("unexpected endpoint " + url);
    },
    currentBacktestBody: () => ({ strategy: { name: "b1-gate-v5", params: {} }, universe: [] }),
    escapeHtml: String,
    engineOverridesFromForm() { throw new Error("default refresh should not submit an override"); },
    engineOverridesForTouchedFields: evaluate("engineOverridesForTouchedFields"),
    normalizeEngineEnvironment: evaluate("normalizeEngineEnvironment"),
    serializeEngineEnvironment: null, engineEnvironmentFromPolicy: null, engineOverridesFromPolicy: null,
    mergeEngineOverrides: null, renderBacktestPolicySummary() {},
    renderBacktestFeeScheduleRows: null, backtestFeeScheduleRowHtml: null, updateBacktestFeeScheduleVisibility: null,
    fmtPct: String, SLEEVE_LABELS: {}, errorDetail: (error) => error.message,
  };
  context.serializeEngineEnvironment = evaluate("serializeEngineEnvironment", context);
  context.engineEnvironmentFromPolicy = evaluate("engineEnvironmentFromPolicy", context);
  context.engineOverridesFromPolicy = evaluate("engineOverridesFromPolicy", context);
  context.mergeEngineOverrides = evaluate("mergeEngineOverrides", {
    engineOverridesForTouchedFields: context.engineOverridesForTouchedFields,
  });
  context.backtestFeeScheduleRowHtml = evaluate("backtestFeeScheduleRowHtml", { escapeHtml: String });
  context.renderBacktestFeeScheduleRows = evaluate("renderBacktestFeeScheduleRows", context);
  context.updateBacktestFeeScheduleVisibility = evaluate("updateBacktestFeeScheduleVisibility", context);
  context.setBacktestEngineForm = evaluate("setBacktestEngineForm", context);
  context.engineOverridesFromForm = () => { throw new Error("default refresh should not submit an override"); };
  context.prepareBacktestRunBody = evaluate("prepareBacktestRunBody", context);
  context.applyPreparedBacktest = evaluate("applyPreparedBacktest", context);
  context.refreshBacktestPreview = evaluate("refreshBacktestPreview", context);
  context.loadBacktestDefaultEnvironment = evaluate("loadBacktestDefaultEnvironment", context);
  await context.loadBacktestDefaultEnvironment();
  assert.equal(state.backtestFeeModeDraft, null, "loading the common default clears any historical fee-mode override");
  assert.deepEqual(JSON.parse(JSON.stringify(state.backtestEngineTouched)), {});
  assert.equal(nodes.get("bt-fee-mode").value, "schedule",
    "the prepared default fee schedule replaces a previously selected historical basic mode");
  assert.equal(nodes.get("bt-fee-schedule-rows").innerHTML.includes("20260101"), true);
  const prepared = calls.find((call) => call.url === "/backtest/prepare");
  assert.equal(prepared.options.body.engine_overrides, undefined);
  assert.equal(state.backtestPreviewHash, "default-hash");
}

async function testUndeclaredBusinessParamsRemainForBackendValidation() {
  const nodes = new Map([
    ["bt-strategy", { value: "custom" }], ["bt-params-json", { value: "{\"custom_rule\":9}" }],
    ["bt-params", { querySelectorAll: () => [{ dataset: { param: "threshold" }, value: "0" }] }],
  ]);
  const context = {
    state: { strategies: [{ name: "custom", params: { threshold: 7 } }] },
    $: (id) => nodes.get(id) || null, GLOBAL_PARAM_KEYS: new Set(),
  };
  for (const name of ["currentStrategy", "readJsonParams", "compatibleStrategyParams", "strategyParamDefaultValue", "collectParams"])
    context[name] = evaluate(name, context);
  assert.deepEqual(JSON.parse(JSON.stringify(context.collectParams())), { threshold: 0, custom_rule: 9 },
    "unknown business parameters remain visible to backend validation instead of being silently discarded");
}

async function testPrepareAndRunUseOneCompleteSettingsDraft() {
  const calls = [];
  const overrides = {
    cost: { commission_bps: 0, min_commission: 0, stamp_duty_bps: 0, lot_size: 100, allow_fractional: false },
    fee_schedule: [], insufficient_cash: "reject", settlement: "T1", missing_bar: "wait",
    zero_volume: "block", missing_volume: "allow", terminal: "mark",
  };
  const prepareRunBody = evaluate("prepareBacktestRunBody", {
    state: { backtestPreviewRequestId: 0 },
    api: async (url, options) => {
      calls.push({ url, options });
      return {
        request: { strategy: { key: "amv", name: "amv", params: { cost_bps: 0.8, peak_stop: 0.05, effective_only: 3 } }, universe: ["stock:000001.SZ"] },
        strategy: { key: "amv", source_hash: "abc123" },
        execution_policy: { schema_version: 2 },
      };
    },
    engineOverridesFromForm: () => overrides,
    applyPreparedBacktest: () => {},
  });
  const input = {
    strategy: { name: "amv", params: { peak_stop: 0.05, cost_bps: 0.8 } },
    universe: ["stock:000001.SZ"], start_date: "20200101", end_date: "20241231",
    initial_cash: 0, adjust: "none",
  };
  const prepared = await prepareRunBody(input);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/backtest/prepare");
  assert.equal(calls[0].options.body.initial_cash, 0);
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0].options.body.engine_overrides)), overrides);
  assert.equal(prepared.expected_source_hash, "abc123");
  assert.deepEqual(JSON.parse(JSON.stringify(prepared.engine_overrides)), overrides);
  assert.deepEqual(JSON.parse(JSON.stringify(prepared.strategy.params)), { peak_stop: 0.05, cost_bps: 0.8, effective_only: 3 });
}

async function testSaveAndRunSubmitsThePreparedThreeBlockSnapshotOnce() {
  const calls = [];
  const overrides = {
    cost: { commission_bps: 0, min_commission: 0, stamp_duty_bps: 0, lot_size: 100, allow_fractional: false },
    fee_schedule: [], insufficient_cash: "reject", settlement: "T1", missing_bar: "wait",
    zero_volume: "block", missing_volume: "allow", terminal: "mark",
  };
  const nodes = new Map([
    ["bt-run", { textContent: "保存配置并运行", disabled: false }], ["bt-loading", { hidden: true }],
    ["bt-strategy", { value: "amv" }], ["bt-engine-status", { textContent: "执行设置已预览" }],
  ]);
  const state = { backtestPreviewHash: "abc123" };
  const context = {
    state, $: (id) => nodes.get(id) || null, hideError() {}, setLoading() {},
    withButton: async (_button, _label, action) => action(), currentBacktestBody: () => ({
      strategy: { name: "amv", params: { peak_stop: 0.05 } }, universe: ["stock:000001.SZ"],
      start_date: "20200101", end_date: "20241231", initial_cash: 500000, adjust: "hfq",
    }),
    engineOverridesFromForm: () => overrides,
    api: async (url, options) => {
      calls.push({ url, options });
      return {
        request: { strategy: { params: { peak_stop: 0.05, cost_bps: 0.8 } } },
        strategy: { source_hash: "abc123" }, execution_policy: { schema_version: 2 },
      };
    },
    startBacktestTask: async (endpoint, body) => { calls.push({ endpoint, body }); return { result: { trades: [] } }; },
    renderBacktestRecord() {}, toast() {}, showBacktestTaskError(_id, error) { throw error; },
  };
  context.prepareBacktestRunBody = evaluate("prepareBacktestRunBody", context);
  context.backtestErrorCode = evaluate("backtestErrorCode", context);
  context.runBacktest = evaluate("runBacktest", context);
  await context.runBacktest();
  assert.equal(calls.filter((call) => call.url === "/backtest/prepare").length, 1);
  assert.equal(calls.filter((call) => call.endpoint === "/backtest/run").length, 1);
  const run = calls.find((call) => call.endpoint === "/backtest/run");
  assert.equal(run.body.expected_source_hash, "abc123");
  assert.deepEqual(JSON.parse(JSON.stringify(run.body.engine_overrides)), overrides);
  assert.deepEqual(JSON.parse(JSON.stringify(run.body.strategy.params)), { peak_stop: 0.05, cost_bps: 0.8 });
  assert.deepEqual(JSON.parse(JSON.stringify(run.body.universe)), ["stock:000001.SZ"]);
  assert.equal(run.body.initial_cash, 500000);
  assert.equal(run.body.adjust, "hfq");
}

async function testChangedSourcePreviewStopsBeforeRunSubmission() {
  const calls = [];
  const shown = [];
  const state = { backtestPreviewHash: "old-hash" };
  const nodes = new Map([
    ["bt-run", { textContent: "保存配置并运行", disabled: false }], ["bt-loading", { hidden: true }],
    ["bt-strategy", { value: "amv" }], ["bt-engine-status", { textContent: "执行设置已预览" }],
  ]);
  const context = {
    state, $: (id) => nodes.get(id) || null, hideError() {}, setLoading() {},
    withButton: async (_button, _label, action) => action(),
    currentBacktestBody: () => ({ strategy: { name: "amv", params: {} }, universe: [] }),
    engineOverridesFromForm: () => ({}),
    api: async () => ({ request: { strategy: { params: {} } }, strategy: { source_hash: "new-hash" }, execution_policy: {} }),
    startBacktestTask: async (...args) => calls.push(args),
    applyPreparedBacktest: (response) => { state.backtestPreviewHash = response.strategy.source_hash; },
    renderBacktestRecord() {}, toast() {}, showError(_id, error) { shown.push(error.message); },
    showBacktestTaskError(_id, error) { shown.push(error.message); },
  };
  context.prepareBacktestRunBody = evaluate("prepareBacktestRunBody", context);
  context.backtestErrorCode = evaluate("backtestErrorCode", context);
  context.runBacktest = evaluate("runBacktest", context);
  await context.runBacktest();
  assert.equal(calls.length, 0, "a changed source is previewed but never automatically submitted");
  assert.equal(state.backtestPreviewHash, "new-hash");
  assert.match(nodes.get("bt-engine-status").textContent, /源码已变化/);
  assert.match(shown[0], /本次没有提交运行/);
}

async function testHistorySnapshotPolicyIsPreferredOverLegacyLocations() {
  const policy = evaluate("backtestSnapshotPolicy");
  const fromSnapshot = { schema_version: 2, model_id: "daily_ohlc_exact", fee_schedule: [] };
  const fromRequest = { schema_version: 2, model_id: "old-model" };
  const record = {
    request_snapshot: { request: { execution_policy: fromRequest }, policy: { value: fromSnapshot } },
    result: { payload: { execution_policy: { schema_version: 1 } } },
  };
  assert.deepEqual(JSON.parse(JSON.stringify(policy(record))), fromSnapshot);
  assert.deepEqual(JSON.parse(JSON.stringify(policy({ request_snapshot: { request: { execution_policy: fromRequest } } }))), fromRequest);
}

async function testHistoryReuseWaitsForStrategyCatalogInitialization() {
  let releaseCatalog;
  let recordRequested = false;
  let rehydrated = false;
  const catalogReady = new Promise((resolve) => { releaseCatalog = resolve; });
  const state = { strategiesLoaded: false };
  const context = {
    state, hideError() {}, shortId: (value) => value,
    loadStrategies: async () => { await catalogReady; state.strategiesLoaded = true; },
    api: async () => { recordRequested = true; return { request_snapshot: {} }; },
    rehydrateBacktestSnapshot: () => { assert.equal(state.strategiesLoaded, true); rehydrated = true; },
    showError(_id, error) { throw error; },
  };
  const reuse = evaluate("reuseHistoryRecord", context);
  const pending = reuse("bt-b1");
  await Promise.resolve();
  assert.equal(recordRequested, false, "history reuse waits until the initial strategy catalog is ready");
  releaseCatalog();
  await pending;
  assert.equal(recordRequested, true);
  assert.equal(rehydrated, true);
}

async function testConcurrentStrategyCatalogLoadsShareOneRequest() {
  let release;
  let requestCount = 0;
  const gate = new Promise((resolve) => { release = resolve; });
  const context = {
    state: { strategiesLoadingPromise: null },
    loadStrategiesCatalog: () => { requestCount += 1; return gate; },
  };
  const load = evaluate("loadStrategies", context);
  const first = load();
  const second = load();
  assert.equal(requestCount, 1, "initial route and preload calls share one in-flight strategy request");
  release();
  await Promise.all([first, second]);
  assert.equal(context.state.strategiesLoadingPromise, null, "the shared request slot clears when loading finishes");
}

async function testFeeRowsKeepFocusWhenPrepareReturnsTheSameValues() {
  const inputs = {
    date: { value: "20261201" }, buy: { value: "1.5" }, sell: { value: "5" },
  };
  const row = { querySelector: (selector) => ({
    "[data-fee-date]": inputs.date, "[data-fee-buy]": inputs.buy, "[data-fee-sell]": inputs.sell,
  }[selector]) };
  let writes = 0;
  const rows = {
    querySelectorAll: () => [row],
    set innerHTML(_value) { writes += 1; },
  };
  const context = {
    escapeHtml: String,
    backtestFeeScheduleRowHtml: (entry) => JSON.stringify(entry),
  };
  const renderRows = evaluate("renderBacktestFeeScheduleRows", context);
  renderRows(rows, [{ effective_date: "20261201", buy_bps: 1.5, sell_bps: 5 }]);
  assert.equal(writes, 0, "prepare with unchanged fee values leaves the active input DOM intact");
  assert.strictEqual(row.querySelector("[data-fee-buy]"), inputs.buy);
  renderRows(rows, [{ effective_date: "20261201", buy_bps: 1.5, sell_bps: 6 }]);
  assert.equal(writes, 0, "a changed value updates its input without replacing the table row");
  assert.equal(inputs.sell.value, "6");
  assert.strictEqual(row.querySelector("[data-fee-buy]"), inputs.buy);
}

async function testHistoryRehydratesVisibleParamsAndLegacyPolicyDefaults() {
  class Element {
    constructor(value = "") { this.value = value; this.checked = false; this.hidden = false; this.dataset = {}; this.controls = []; this.options = []; this.innerHTML = ""; }
    querySelectorAll() { return this.controls; }
    getAttribute() { return ""; }
  }
  const ids = [
    "bt-strategy", "bt-params-json", "bt-asset", "bt-start", "bt-end", "bt-initial-cash", "bt-adjust", "bt-params",
    "bt-engine-settings", "bt-run", "bt-engine-status", "bt-commission-bps", "bt-fixed-fee", "bt-min-commission", "bt-stamp-duty-bps", "bt-lot-size", "bt-allow-fractional",
    "bt-fee-mode", "bt-fee-schedule-rows", "bt-fee-schedule-wrap", "bt-insufficient-cash", "bt-settlement",
    "bt-missing-bar", "bt-zero-volume", "bt-missing-volume", "bt-terminal", "bt-engine-model", "bt-engine-books", "bt-engine-status",
  ];
  const nodes = new Map(ids.map((id) => [id, new Element()]));
  const strategy = {
    name: "0AMV_multidx", label: "0AMV", params: { peak_stop: 0.03 },
    requirements: { universe: "explicit" }, ui: {},
  };
  const state = {
    strategies: [strategy], universeDrafts: Object.create(null), backtestParamsDrafts: Object.create(null),
    backtestParamsActiveKey: "0AMV_multidx", backtestParamValuesDrafts: Object.create(null),
    backtestEngineDraft: null, backtestEngineTouched: Object.create(null), universeActiveKey: "0AMV_multidx",
  };
  const context = {
    state, $: (id) => nodes.get(id) || null,
    GLOBAL_PARAM_KEYS: new Set(["initial_cash", "start_date", "end_date", "adjust"]), PARAM_LABELS: {}, SLEEVE_LABELS: {},
    escapeHtml: String, fmtPct: String, shortId: String, toast: (message) => { state.toastMessage = message; },
    hideError() {}, renderStrategyParams() {
      const values = state.backtestParamValuesDrafts["0AMV_multidx"] || {};
      nodes.get("bt-params").controls = [{ dataset: { param: "peak_stop" }, value: String(values.peak_stop) }];
    }, applyUniverseMode() {}, updateStrategyDescription() {},
    refreshBacktestPreview: async (options) => { state.previewOptions = options; },
  };
  for (const name of [
    "currentStrategy", "universeDraftKey", "compatibleStrategyParams", "strategyParamDefaultValue", "strategyParamFields", "readJsonParams",
    "collectParams", "saveBacktestParamsDraft", "saveBacktestEngineDraft", "activateBacktestParams",
    "normalizeEngineEnvironment", "engineEnvironmentFromPolicy", "engineOverridesFromPolicy", "engineOverridesFromForm", "setBacktestEngineForm", "activateBacktestEngineDraft", "updateBacktestFeeScheduleVisibility", "backtestFeeScheduleRowHtml", "renderBacktestFeeScheduleRows",
    "backtestSnapshotPolicy", "backtestPolicyIsSupported", "rehydrateBacktestSnapshot",
  ]) context[name] = evaluate(name, context);
  context.readEngineEnvironmentForm = evaluate("readEngineEnvironmentForm", context);
  context.clearEngineEnvironmentForm = evaluate("clearEngineEnvironmentForm", context);

  const policy = {
    schema_version: 2, model_id: "daily_ohlc_exact", model_version: 1,
    cost: { commission_bps: 0, min_commission: 0, stamp_duty_bps: 0, slippage_bps: 0, lot_size: 1, allow_fractional: false },
    fee_schedule: [], books: [{ book_id: "strategy-book", weight: 1 }],
    insufficient_cash: "reject", settlement: "T1", missing_bar: "reject", zero_volume: "ignore", missing_volume: "block", terminal: "liquidate",
  };
  const request = {
    strategy: { name: "0AMV_multidx", params: { peak_stop: 0.04, cost_bps: 0.8 } },
    universe: ["stock:000001.SZ"], start_date: "20200101", end_date: "20241231", initial_cash: 500000, adjust: "none",
  };
  context.rehydrateBacktestSnapshot({ request_snapshot: { strategy: { source_hash: "old-hash" }, request, policy: { value: policy } } }, "run-1");
  assert.equal(nodes.get("bt-start").value, "20200101");
  assert.equal(nodes.get("bt-end").value, "20241231");
  assert.equal(nodes.get("bt-initial-cash").value, 500000);
  assert.equal(nodes.get("bt-adjust").value, "none");
  assert.equal(nodes.get("bt-params").controls[0].value, "0.04", "history params return to the visible parameter control");
  assert.deepEqual(JSON.parse(nodes.get("bt-params-json").value), { cost_bps: 0.8 },
    "legacy cost params remain visible to the backend migration path instead of being hidden by the UI");
  assert.deepEqual(JSON.parse(JSON.stringify(context.collectParams())), { peak_stop: 0.04, cost_bps: 0.8 });
  assert.equal(state.backtestEngineDraft.cost.fixed_fee, 0,
    "a historical schema-v2 environment without fixed_fee is restored with zero, independent of the current default");
  assert.equal(state.backtestFeeModeDraft, "basic", "history with an empty fee schedule restores basic mode");
  assert.equal(state.backtestHistoryPolicyForMigration.policy, policy,
    "legacy fee params are prepared with the complete historical policy");
  assert.equal(state.previewOptions.savedSourceHash, "old-hash");

  context.rehydrateBacktestSnapshot({ request_snapshot: { request } }, "legacy-run");
  assert.equal(state.backtestEngineDraft, null, "a legacy row without policy cannot inherit the previous engine draft");
  assert.equal(state.backtestEngineEnvironmentInvalid, true);
  assert.equal(nodes.get("bt-run").disabled, true, "history without a full environment must not prepare with the global default");
  assert.equal(nodes.get("bt-fixed-fee").value, "", "incomplete history clears stale fields instead of substituting global defaults");
  assert.match(state.toastMessage, /未保存完整执行环境/);
}

async function testOlderPreviewCannotReplaceNewStrategySelection() {
  let resolveOld;
  const nodes = new Map(["bt-strategy", "bt-engine-settings", "bt-engine-status", "bt-run"].map((id) => [id, { value: "amv", textContent: "", disabled: false }]));
  const state = { backtestPreviewRequestId: 0, backtestEngineDirty: Object.create(null) };
  const results = [];
  const context = {
    state, $: (id) => nodes.get(id) || null, errorDetail: (error) => error.message,
    currentBacktestBody: () => ({ strategy: { name: nodes.get("bt-strategy").value } }),
    engineOverridesFromForm: () => ({}),
    api: async (_url, options) => {
      if (options.body.strategy.name === "amv") return new Promise((resolve) => { resolveOld = resolve; });
      return { request: {}, strategy: { source_hash: "new-hash" }, execution_policy: { model_id: "daily_ohlc_exact" } };
    },
    renderBacktestPolicySummary() {}, setBacktestEngineForm() {}, engineOverridesFromPolicy: () => ({}),
    engineOverridesForTouchedFields: evaluate("engineOverridesForTouchedFields"),
    mergeEngineOverrides: evaluate("mergeEngineOverrides", { engineOverridesForTouchedFields: evaluate("engineOverridesForTouchedFields") }),
    engineOverridesFromForm: () => ({}),
  };
  context.applyPreparedBacktest = (response, options) => {
    results.push(response.strategy.source_hash);
    state.backtestPreviewHash = response.strategy.source_hash;
  };
  context.prepareBacktestRunBody = evaluate("prepareBacktestRunBody", context);
  context.refreshBacktestPreview = evaluate("refreshBacktestPreview", context);
  const oldRequest = context.refreshBacktestPreview();
  nodes.get("bt-strategy").value = "b1";
  await context.refreshBacktestPreview();
  resolveOld({ request: {}, strategy: { source_hash: "old-hash" }, execution_policy: { model_id: "daily_ohlc_exact" } });
  await oldRequest;
  assert.deepEqual(results, ["new-hash"], "an older response cannot overwrite the newly selected strategy preview");
  assert.equal(state.backtestPreviewHash, "new-hash");
}

async function testStrategySwitchKeepsOnlyDeclaredAndAdvancedParams() {
  const nodes = new Map([
    ["bt-strategy", { value: "b1" }], ["bt-params-json", { value: "{\"extra\":1}" }],
    ["bt-params", { querySelectorAll: () => [{ dataset: { param: "peak_stop" }, value: "0.03" }] }],
  ]);
  const state = {
    strategies: [
      { name: "amv", params: { peak_stop: 0.1 } },
      { name: "b1", params: { threshold: 2 } },
    ],
    backtestParamsActiveKey: "amv", backtestParamValuesDrafts: Object.create(null), backtestParamsDrafts: Object.create(null),
  };
  const context = {
    state, $: (id) => nodes.get(id) || null, GLOBAL_PARAM_KEYS: new Set(),
  };
  for (const name of ["currentStrategy", "readJsonParams", "compatibleStrategyParams", "strategyParamDefaultValue", "collectParams", "saveBacktestParamsDraft"])
    context[name] = evaluate(name, context);
  context.saveBacktestParamsDraft("amv");
  assert.equal(state.backtestParamValuesDrafts.amv.peak_stop, 0.03);
  assert.deepEqual(JSON.parse(state.backtestParamsDrafts.amv), { peak_stop: 0.03, extra: 1 });
  assert.equal(state.backtestParamValuesDrafts.b1, undefined, "a select change cannot assign the old controls to the new strategy");
}

async function testEmptyVisibleParamCannotBeReintroducedByStaleJson() {
  const nodes = new Map([
    ["bt-strategy", { value: "amv" }], ["bt-params-json", { value: "{\"peak_stop\":0.07}" }],
    ["bt-params", { querySelectorAll: () => [{ dataset: { param: "peak_stop" }, value: "" }] }],
  ]);
  const context = {
    state: { strategies: [{ name: "amv", params: { peak_stop: 0.1 } }] },
    $: (id) => nodes.get(id) || null, GLOBAL_PARAM_KEYS: new Set(),
  };
  for (const name of ["currentStrategy", "readJsonParams", "compatibleStrategyParams", "strategyParamDefaultValue", "collectParams"])
    context[name] = evaluate(name, context);
  assert.deepEqual(JSON.parse(JSON.stringify(context.collectParams())), {});
}

async function testApplyingAdvancedJsonKeepsOrdinaryParams() {
  const visible = { dataset: { param: "peak_stop" }, value: "0.1" };
  const nodes = new Map([
    ["bt-strategy", { value: "amv" }], ["bt-params-json", { value: "{\"peak_stop\":0.03,\"custom_rule\":2}" }],
    ["bt-params", { querySelectorAll: () => [visible] }],
  ]);
  const strategy = { name: "amv", params: { peak_stop: 0.1 } };
  const context = {
    state: { strategies: [strategy], backtestParamValuesDrafts: { amv: { peak_stop: 0.04 } }, backtestParamsDrafts: Object.create(null), backtestParamsActiveKey: "amv" },
    $: (id) => nodes.get(id) || null, GLOBAL_PARAM_KEYS: new Set(), scheduleBacktestPreview() {},
  };
  context.PARAM_LABELS = {};
  for (const name of ["currentStrategy", "readJsonParams", "compatibleStrategyParams", "strategyParamDefaultValue", "strategyParamFields", "setStrategyParamControlValue", "collectParams", "saveBacktestParamsDraft", "syncStageControls", "applyBacktestJsonParams"])
    context[name] = evaluate(name, context);
  context.applyBacktestJsonParams();
  assert.equal(visible.value, "0.03", "applying JSON writes the value into the visible strategy control");
  assert.deepEqual(JSON.parse(JSON.stringify(context.collectParams())), { peak_stop: 0.03, custom_rule: 2 });
  assert.deepEqual(JSON.parse(nodes.get("bt-params-json").value), { custom_rule: 2 });
}

async function testApiErrorTopLevelSourceChangedCodeIsRecognized() {
  const getCode = evaluate("backtestErrorCode");
  assert.equal(getCode({ status: 409, payload: { code: "strategy_source_changed", detail: "The strategy source changed" } }), "strategy_source_changed");
}

async function testPendingPreviewDisablesRunAndInvalidatesPriorHash() {
  let timerCallback;
  const nodes = new Map(["bt-engine-settings", "bt-run"].map((id) => [id, { disabled: false }]));
  const state = { backtestPreviewHash: "old-hash", backtestPreviewRequestId: 3 };
  const context = {
    state, $: (id) => nodes.get(id) || null,
    window: { setTimeout(callback) { timerCallback = callback; return 9; }, clearTimeout() {} },
  };
  const schedule = evaluate("scheduleBacktestPreview", context);
  schedule();
  assert.equal(nodes.get("bt-run").disabled, true, "the run button stays disabled while the new draft preview is pending");
  assert.equal(state.backtestPreviewHash, null, "a hash from an older draft cannot authorize a run");
  assert.ok(state.backtestPreviewRequestId > 3, "pending edits invalidate any older prepare response");
  assert.equal(typeof timerCallback, "function");
}

async function main() {
  await testEngineProjectionPreservesFalseZeroAndEmptySchedule();
  await testCashConstraintAndEngineSectionNameMatchRunSettings();
  await testFeeScheduleModeCollectsRowsOrExplicitEmptyArray();
  await testExplicitDatedFeeModeSurvivesEmptyPolicyRefresh();
  await testEnginePolicySummaryUsesUserFacingSemantics();
  await testOnlyChangedEngineFieldsOverrideNewPolicyDefaults();
  await testEngineDraftDoesNotDependOnSelectedStrategy();
  await testLegacyPolicyWithoutFixedFeeProjectsZero();
  await testSettingsEnvironmentGetPutUsesSharedProjectionAndDoesNotTouchRunDraft();
  await testHistoryFeeCleanupUsesFullExplicitPolicyBeforeNormalPreview();
  await testLoadingDefaultClearsHistoricalBasicFeeModeAndAdoptsDefaultSchedule();
  await testUndeclaredBusinessParamsRemainForBackendValidation();
  await testPrepareAndRunUseOneCompleteSettingsDraft();
  await testSaveAndRunSubmitsThePreparedThreeBlockSnapshotOnce();
  await testChangedSourcePreviewStopsBeforeRunSubmission();
  await testHistorySnapshotPolicyIsPreferredOverLegacyLocations();
  await testHistoryReuseWaitsForStrategyCatalogInitialization();
  await testConcurrentStrategyCatalogLoadsShareOneRequest();
  await testFeeRowsKeepFocusWhenPrepareReturnsTheSameValues();
  await testHistoryRehydratesVisibleParamsAndLegacyPolicyDefaults();
  await testOlderPreviewCannotReplaceNewStrategySelection();
  await testStrategySwitchKeepsOnlyDeclaredAndAdvancedParams();
  await testApiErrorTopLevelSourceChangedCodeIsRecognized();
  await testEmptyVisibleParamCannotBeReintroducedByStaleJson();
  await testApplyingAdvancedJsonKeepsOrdinaryParams();
  await testPendingPreviewDisablesRunAndInvalidatesPriorHash();
  process.stdout.write("Backtest run settings passed\n");
}

main().catch((error) => {
  process.stderr.write((error && error.stack) || String(error));
  process.exitCode = 1;
});
