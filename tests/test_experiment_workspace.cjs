"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const read = file => fs.readFileSync(path.join(__dirname, "../app/web/static", file), "utf8");
const app = read("app.js");
const compare = read("consolidation.js");
const nodes = new Map();
const state = { callbacks: {
  strategyLabel: key => key,
  strategyParameters: () => ({ threshold: { label: "止损", type: "percent", scale: 100, unit: "%" } }),
}};
const context = vm.createContext({
  state, $: id => {
    if (!nodes.has(id)) nodes.set(id, {});
    return nodes.get(id);
  },
  escapeHtml: String, fmtInt: value => value.toLocaleString("en-US"), fmtAsset: String,
});
const extract = (source, name) => {
  const start = source.indexOf("  function " + name + "(");
  assert.ok(start >= 0);
  vm.runInContext(source.slice(start, source.indexOf("\n  }", start) + 4), context);
};
extract(app, "resultAssets");
for (const name of ["configValueText", "strategyWeightValues", "formatStrategyConfigParam"]) extract(app, name);
state.callbacks.formatStrategyConfigParam = context.formatStrategyConfigParam;
const weightMeta = {type: "weights", options: [{ value: "one", label: "指数一" }, { value: "two", label: "指数二" }]};
for (const weights of ["one:0.7,two:0.3", "one:70,two:30"]) {
  assert.equal(context.formatStrategyConfigParam(weights, weightMeta), "指数一 70%、指数二 30%");
}
const assets = Array.from({ length: 5564 }, (_, i) => "stock:" + i);
const summary = context.resultAssets({ scope: { assets }, request_snapshot: { request: { universe: assets } } });
assert.equal(summary.count, 5564);
assert.match(summary.label, /5,564/);
assert.doesNotMatch(summary.label, /stock:/);
assert.ok(summary.label.length < 30);
const small = ["index:1", "index:2"];
assert.match(context.resultAssets({ scope: { assets: small }, request_snapshot: { request: { universe: small } } }).label, /index:1.*index:2/);

vm.runInContext(compare.slice(compare.indexOf("  const compareColors"), compare.indexOf("  function renderCompareChart")), context);
const runs = [0.03, 0.04].map(threshold => ({
  strategy_name: "demo",
  configuration: {
    general: { initial_cash: 100000, end_date: "20261211" },
    strategy: { key: "demo", params: { threshold, enabled: false } },
    engine: { cost: { fixed_fee: 0 }, settlement: "T1" },
  },
}));
context.renderConfigurationComparison(runs);
const body = nodes.get("con-settings-body");
assert.match(body.innerHTML, /止损.*3 %.*4 %/);
assert.doesNotMatch(body.innerHTML, /固定费用|初始资金/);
nodes.get("con-show-all").checked = true;
context.renderConfigurationComparison(runs);
assert.match(body.innerHTML, /固定费用.*<td>0<\/td>/);
assert.match(body.innerHTML, /初始资金.*100,000/);
assert.match(body.innerHTML, /2026-12-11/);
assert.match(body.innerHTML, /T\+1/);
assert.match(body.innerHTML, /<td>否<\/td>/);
assert.equal(context.compareValue(null, "initial_cash"), "未记录");
console.log("Full-market summaries and three-group configuration comparisons passed");
