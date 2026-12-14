"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function declaration(source, name) {
  const start = source.indexOf("  function " + name + "(");
  assert.ok(start >= 0, "app.js should define " + name);
  const end = source.indexOf("\n  }", start);
  assert.ok(end > start, "could not locate app.js function " + name);
  return source.slice(start, end + 4);
}

const source = fs.readFileSync(path.resolve(__dirname, "../app/web/static/app.js"), "utf8");
const nodes = new Map([
  ["bt-open-positions", { hidden: true }],
  ["bt-open-position-count", { dataset: {}, textContent: "" }],
  ["bt-open-position-summary", { textContent: "" }],
  ["bt-open-positions-body", { innerHTML: "" }],
]);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;",
}[char]));
const renderOpenPositions = vm.runInNewContext(declaration(source, "renderOpenPositions") + "\nrenderOpenPositions", {
  $: (id) => nodes.get(id),
  escapeHtml,
  fmtAsset: (asset) => typeof asset === "string" ? asset : asset.code,
  fmtInt: (value) => Number(value).toLocaleString("en-US"),
  fmtPrice: (value) => Number(value).toFixed(2),
  fmtMoney: (value) => Number(value).toFixed(2),
  isNum: (value) => value !== null && value !== undefined && Number.isFinite(Number(value)),
});
const tradeEmptyText = vm.runInNewContext(declaration(source, "tradeEmptyText") + "\ntradeEmptyText", { fmtInt: (value) => String(value) });
const completedWinRateLabel = vm.runInNewContext(declaration(source, "completedWinRateLabel") + "\ncompletedWinRateLabel", {});

const visibleCount = renderOpenPositions({ open_positions: [
  { asset: "stock:300394.SZ", book_id: "main", quantity: 12, last_price: 15.5, cost_basis: 170, unrealized_pnl: 16 },
] });
assert.equal(visibleCount, 1);
assert.equal(nodes.get("bt-open-positions").hidden, false, "mark-only terminal positions stay visible");
assert.ok(nodes.get("bt-open-positions-body").innerHTML.includes("300394.SZ"));
assert.ok(nodes.get("bt-open-positions-body").innerHTML.includes("16.00"));
assert.match(nodes.get("bt-open-position-summary").textContent, /未实现盈亏合计.*16\.00/);
assert.match(tradeEmptyText(1), /没有成交行；期末仍有 1 个持仓/);
assert.equal(tradeEmptyText([]), "本次回测没有成交。");
assert.equal(completedWinRateLabel({ trade_count: 0, win_rate: 0 }), "—", "no completed round trips means win rate is not applicable");
assert.equal(completedWinRateLabel({ trade_count: 2, win_rate: 0.5 }), "50.0%");

process.stdout.write("Single-engine terminal position result behavior passed\n");

const executionAssumptionText = vm.runInNewContext(
  declaration(source, "executionAssumptionText") + "\nexecutionAssumptionText",
  {},
);
const policy = {
  schema_version: 2,
  model_id: "daily_ohlc_exact",
  model_version: 1,
  settlement: "T1",
  terminal: "mark",
  missing_bar: "wait",
  zero_volume: "block",
  sdk_defaults: { timing: "next_open", tif: "GTC", on_bar: "close" },
  assumptions: { same_bar_simulation: true, intraday_execution: false },
};
const expectedAssumptions = "执行假设：日线开/收盘价成交（研究近似），零滑点，费用单独扣除，T+1，期末保留持仓估值";
assert.equal(executionAssumptionText({ payload: { execution_policy: policy } }), expectedAssumptions);
assert.equal(executionAssumptionText({ request_snapshot: { policy: { value: policy } } }), expectedAssumptions,
  "a history detail can use the policy frozen in the request snapshot");
assert.equal(executionAssumptionText({ request_snapshot: { policy: { value: { schema_version: 1 } } } }), "旧记录未保存执行假设");

const compatibleStrategyParams = vm.runInNewContext(
  declaration(source, "compatibleStrategyParams") + "\ncompatibleStrategyParams",
  {},
);
assert.deepEqual(JSON.parse(JSON.stringify(compatibleStrategyParams(
  { amv_path: "D:/old/amv", calendar_path: "D:/old/calendar", threshold: 2 },
  { params: { threshold: 2 } },
))), { threshold: 2 }, "legacy AMV paths are stripped when old history parameters are reused");
assert.deepEqual(JSON.parse(JSON.stringify(compatibleStrategyParams(
  { amv_path: "declared" },
  { params: { amv_path: "" } },
))), { amv_path: "declared" }, "declared strategy parameters remain reusable");

assert.ok(source.includes("/strategies/template/source?key="), "new strategy drafts load the backend-owned template");
assert.ok(!source.includes("STRATEGY_TEMPLATE"), "the frontend does not embed a second template source");
assert.match(declaration(source, "renderBacktestConfiguration"), /bt-tech-meta[\s\S]*executionAssumptionText\(data\)/);
