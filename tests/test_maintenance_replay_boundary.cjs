"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");

class Element {
  constructor(id) { this.id = id; this.listeners = {}; this.value = ""; this.textContent = ""; this.hidden = false; this.disabled = false; this.checked = false; this.dataset = {}; this.style = {}; }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  async trigger(name) {
    const event = { target: this, preventDefault() {}, stopPropagation() {} };
    for (const handler of this.listeners[name] || []) await handler(event);
    await new Promise((resolve) => setImmediate(resolve));
  }
}

async function main() {
  const ids = [
    "con-screen-plan-refresh", "con-screen-plan-save", "con-screen-plan-load", "con-screen-plan-run",
    "con-screen-plan-send-backtest", "con-screen-history-refresh", "con-screen-history-empty",
    "con-screen-history-table", "con-screen-history-body", "con-maintenance-workflow", "con-maintenance-options",
    "con-maintenance-kind", "con-maintenance-submit", "con-maintenance-refresh", "con-maintenance-status",
    "con-maintenance-error", "con-maintenance-result", "con-maintenance-progress", "con-maintenance-progress-bar",
    "con-maintenance-progress-text", "con-compare-run", "con-replay-check", "con-replay-run",
    "con-replay-target", "con-replay-data-change", "con-replay-source-change", "con-replay-detail", "con-compare-error",
  ];
  const nodes = new Map(ids.map((id) => [id, new Element(id)]));
  nodes.get("con-maintenance-workflow").value = "daily_update";
  nodes.get("con-maintenance-options").value = '{"force":false}';
  nodes.get("con-maintenance-refresh").disabled = false;
  const selected = [{ value: "old-run", checked: true }];
  const calls = [];
  let refreshed = 0;
  const api = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === "/data/maintenance/jobs") return { task_id: "task-maint", maintenance_id: "maint-1", status: "queued" };
    if (url === "/tasks/task-maint") return { task_id: "task-maint", status: "succeeded", progress: { done: 1, total: 1 } };
    if (url === "/data/maintenance/runs/maint-1") return { maintenance_id: "maint-1", status: "success", counts: { completed: 1 } };
    if (url === "/backtests/old-run/replay") {
      const error = new Error("HTTP 410");
      error.status = 410;
      error.detail = { message: "旧引擎精确复现已退役；该历史结果仍可读取。" };
      throw error;
    }
    throw new Error("Unexpected API call " + url);
  };
  global.document = {
    getElementById: (id) => nodes.get(id) || null,
    querySelectorAll: (selector) => selector.includes("history-compare-check") ? selected : [],
  };
  global.window = { setTimeout: () => 1, clearTimeout() {} };
  const source = path.resolve(__dirname, "../app/web/static/consolidation.js");
  delete require.cache[require.resolve(source)];
  require(source);
  window.QBWConsolidation.mount({ api, refreshData: async () => { refreshed += 1; } });

  await nodes.get("con-maintenance-submit").trigger("click");
  const submit = calls.find((call) => call.url === "/data/maintenance/jobs");
  assert.deepEqual(JSON.parse(JSON.stringify(submit.options.body)), {
    kind: "daily", workflow: "daily_update", options: { force: false },
  });
  await nodes.get("con-maintenance-refresh").trigger("click");
  assert.ok(nodes.get("con-maintenance-result").textContent.includes("maint-1"));
  assert.equal(refreshed, 1, "successful maintenance refreshes data management views");

  await nodes.get("con-replay-check").trigger("click");
  assert.match(nodes.get("con-compare-error").textContent, /旧引擎精确复现已退役/);
  assert.equal(calls.some((call) => call.url.endsWith("/replay") && call.options.body && call.options.body.check_only === false), false,
    "a retired replay stays blocked at the backend response and cannot fall through to old execution");
  process.stdout.write("Data maintenance and honest legacy replay boundary passed\n");
}

main().catch((error) => {
  process.stderr.write((error && error.stack) || String(error));
  process.exitCode = 1;
});
