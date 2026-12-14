"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

const source = fs.readFileSync(path.join(__dirname, "../app/web/static/app.js"), "utf8");
const state = { customIndicators: [] };
const api = vm.createContext({ state, OVERLAY_COLORS: ["#fab"] });
for (const name of ["isNum", "num", "toTime"]) {
  const start = source.indexOf("  function " + name + "(");
  assert.ok(start > 0);
  vm.runInContext(source.slice(start, source.indexOf("\n  }", start) + 4), api);
}
vm.runInContext(source.slice(source.indexOf("  const MARKET_LAYOUT_KEY"), source.indexOf("  function renderTrades(")), api);

test("show zero to all panes, remember hidden slots, keep edits local to one slot", () => {
  const choices = api.marketPaneChoices();
  const layout = api.marketLayoutFor(choices);
  assert.equal(layout.count, 4);
  assert.deepEqual([...layout.slots], ["volume", "macd", "kdj", "amv"]);
  layout.slots[0] = "amount";
  layout.count = 0;
  const hidden = api.marketLayoutFor(choices, layout);
  assert.equal(hidden.count, 0);
  const restored = api.marketLayoutFor(choices, { ...hidden, count: 5 });
  assert.deepEqual([...restored.slots], ["amount", "macd", "kdj", "amv", "volume"]);
});

test("only pane expressions are selectable, deleted expressions free their slots", () => {
  state.customIndicators = [
    { key: "roc", label: "ROC", location: "pane" },
    { key: "overlay", label: "均线", location: "overlay" },
  ];
  const choices = api.marketPaneChoices();
  assert.equal(choices.get("custom:roc"), "ROC");
  assert.equal(choices.has("custom:overlay"), false);
  const layout = api.marketLayoutFor(choices, { count: 3, slots: ["kdj", "custom:roc", "macd"] });
  assert.equal(layout.slots[1], "custom:roc");
  state.customIndicators = [];
  const next = api.marketLayoutFor(api.marketPaneChoices(), layout);
  assert.deepEqual([...next.slots], ["kdj", "volume", "macd"]);
});

const bar = { open: 6, close: 7, high: 8, low: 5, volume: 0, amount: 123 };
const days = api.marketTimeline([
  { ...bar, trade_date: "20261208" }, { ...bar, trade_date: "20261203" },
  { ...bar, trade_date: "20261204", high: null }, { ...bar, trade_date: "2026-12-08", amount: null },
  { ...bar, trade_date: "20261207" },
]);
const times = points => Array.from(points, point => point.time);

test("only valid, unique K-line dates are used, late and missing indicator dates never shift", () => {
  assert.deepEqual(times(days), ["2026-12-03", "2026-12-07", "2026-12-08"]);
  const [line] = api.indicatorSeries(days, [{ type: "line", points: [
    { trade_date: "20261202", value: 999 }, { trade_date: "20261204", value: 1 },
    { trade_date: "20261208", value: 0 }, { trade_date: "20261207", value: null },
  ] }]);
  assert.deepEqual(times(line.data), ["2026-12-08"]);
  assert.equal(line.data[0].value, 0);
  assert.deepEqual(times(api.marketVolumeSeries(days, "volume")[0].data), times(days));
  assert.deepEqual(times(api.marketVolumeSeries(days, "amount")[0].data), times(days).slice(0, 2));
});

test("0AMV preserves previous market close across a suspension without adding a date to the chart", () => {
  const [candles, ma] = api.marketAmvSeries(days, { points: [
    { trade_date: "20261203", value: 1e12 }, { trade_date: "20261204", value: 2e12, ma: 1e12 },
    { trade_date: "20261207", value: 3e12, ma: 2e12 },
  ] });
  assert.deepEqual(times(candles.data), ["2026-12-03", "2026-12-07"]);
  assert.equal(candles.data[1].open, 2);
  assert.deepEqual(times(ma.data), ["2026-12-07"]);
});
