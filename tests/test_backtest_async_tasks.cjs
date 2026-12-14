"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const appPath = path.resolve(__dirname, "../app/web/static/app.js");
const appSource = fs.readFileSync(appPath, "utf8");
const consolidationSource = fs.readFileSync(path.resolve(__dirname, "../app/web/static/consolidation.js"), "utf8");

assert.ok(appSource.includes("async function startBacktestTask("),
  "ordinary runs, editor runs, and replay need one persisted async task waiter");

class Element {
  constructor(id) {
    this.id = id;
    this.hidden = false;
    this.textContent = "";
    this.dataset = {};
    this.style = {};
    this.classList = {
      values: new Set(),
      add(value) { this.values.add(value); },
      remove(value) { this.values.delete(value); },
      contains(value) { return this.values.has(value); },
    };
  }
}

function functionSource(source, name) {
  const plain = source.indexOf("  function " + name + "(");
  const async = source.indexOf("  async function " + name + "(");
  const start = async >= 0 && (plain < 0 || async < plain) ? async : plain;
  assert.ok(start >= 0, "source should define " + name);
  const end = source.indexOf("\n  }", start);
  assert.ok(end > start, "could not locate function " + name);
  return source.slice(start, end + 4);
}

function evaluate(source, name, context) {
  return vm.runInNewContext(functionSource(source, name) + "\n" + name, context);
}

function createHarness(api) {
  const nodes = new Map([
    "bt-task-progress", "bt-task-progress-title", "bt-task-progress-status", "bt-task-progress-bar", "bt-task-progress-value",
    "bt-task-progress-detail", "bt-task-stop", "bt-task-retry", "history-body", "history-empty", "history-table", "history-hint",
  ].map((id) => [id, new Element(id)]));
  const values = new Map();
  let uuidNumber = 1;
  const localStorage = {
    getItem(key) { return values.has(key) ? values.get(key) : null; },
    setItem(key, value) { values.set(key, String(value)); },
    removeItem(key) { values.delete(key); },
  };
  const state = {
    backtestTaskPromise: null, backtestTaskSubmission: null, backtestLatestTask: null,
    backtestCancelRequestPending: false, historyLoaded: false, route: "backtest",
  };
  const context = {
    state,
    window: {
      localStorage,
      crypto: {
        randomUUID() {
          const suffix = String(uuidNumber++).padStart(12, "0");
          return "12345678-1234-4234-8234-" + suffix;
        },
      },
      setTimeout: (_fn) => 1,
      clearTimeout() {},
    },
    $: (id) => nodes.get(id) || null,
    api,
    sleep: async () => {},
    errorDetail: (error) => error && error.message || String(error),
    loadHistory: async () => {},
    fmtInt: (value) => String(value),
    statusBadge: (status) => `<span>${status}</span>`,
    strategyLabel: (value) => value || "—",
    escapeHtml: (value) => String(value ?? ""),
    fmtDate: (value) => String(value || "—"),
    fmtPct: () => "—",
    fmtDateTime: () => "—",
    shortId: (value) => String(value || "").slice(0, 8),
    scopeLabel: () => "—",
    isNum: Number.isFinite,
    statefulToast() {},
    windowQBWConsolidation: {},
  };
  const functions = [
    "newBacktestSubmission", "readBacktestSubmission", "saveBacktestSubmission", "clearBacktestSubmission",
    "backtestTaskCancelCode", "updateBacktestTaskProgress", "waitForBacktestTask", "startBacktestTask", "resumePendingBacktestTask",
    "cancelBacktestTask", "mergeBacktestHistory", "historyTaskStatus", "backtestTaskRow",
    "backtestTaskInputSnapshot", "backtestRecordIsSuccessful", "backtestEntryUsesTaskRow", "backtestRecordRow",
    "backtestTaskRequestSnapshot",
    "updateBacktestHistoryTaskRow", "updateBacktestHistoryStopButton", "showBacktestSubmissionRecovery",
    "retryUnconfirmedBacktestSubmission",
  ];
  for (const name of functions) context[name] = evaluate(appSource, name, context);
  return { context, nodes, localStorage, values, state };
}

function task(taskId, status, progress = {}, refs = {}) {
  return {
    task_id: taskId,
    kind: "backtest",
    status,
    created_at: "2026-12-09T02:00:00Z",
    progress,
    input_snapshot: { strategy_name: "AMV", params: { cost_bps: 0.8 } },
    ...refs,
  };
}

async function testAcceptedTaskPollingAndTransientErrors() {
  const submissionId = "12345678-1234-4234-8234-000000000001";
  const taskId = submissionId.replace(/-/g, "");
  const tasks = [
    task(taskId, "queued", { done: 0, total: null, message: "正在归一化" }),
    task(taskId, "running", { done: 0, total: 4, message: "载入交易日" }),
    task(taskId, "running", { done: 4, total: 4, message: "整理与保存" }),
    task(taskId, "succeeded", { done: 4, total: 4, message: "完成" }, { result_ref: { kind: "backtest", id: "bt-result-1" } }),
  ];
  let postCount = 0;
  let taskReads = 0;
  let recordReads = 0;
  let storageAtPost = null;
  let storageAtRecord = null;
  let bodyAtPost = null;
  const record = {
    backtest_id: "bt-result-1", status: "succeeded", strategy_name: "AMV",
    request_snapshot: { lineage: { source_backtest_id: "bt-source" } },
    result: { backtest_id: "bt-result-1", trades: [], payload: {} },
  };
  const api = async (url, options = {}) => {
    if (url === "/backtest/run" && options.method === "POST") {
      postCount += 1;
      storageAtPost = harness.localStorage.getItem("qbw.backtestSubmission.v1");
      bodyAtPost = options.body;
      return { task_id: taskId, status: "queued" };
    }
    if (url === `/tasks/${taskId}`) {
      taskReads += 1;
      if (taskReads === 1) throw Object.assign(new Error("temporarily offline"), { status: 0 });
      return tasks[Math.min(taskReads - 2, tasks.length - 1)];
    }
    if (url === "/backtests/bt-result-1?workspace=true") {
      recordReads += 1;
      storageAtRecord = harness.localStorage.getItem("qbw.backtestSubmission.v1");
      return record;
    }
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  const progressEvents = [];
  const update = harness.context.updateBacktestTaskProgress;
  harness.context.updateBacktestTaskProgress = (...args) => { progressEvents.push(args); return update(...args); };
  const result = await harness.context.startBacktestTask("/backtest/run", { strategy: { name: "amv" } }, { origin: "backtest", label: "回测" });

  assert.equal(postCount, 1, "a temporary poll error must never submit a second run");
  assert.ok(storageAtPost, "the UUID and derived task ID are persisted before the start request");
  const posted = storageAtRecord;
  assert.ok(posted, "the accepted task stays persisted until its result is loaded");
  const stored = JSON.parse(posted);
  assert.equal(stored.submission_id, submissionId);
  assert.equal(stored.task_id, taskId);
  assert.equal(result.backtest_id, "bt-result-1");
  assert.deepEqual(
    JSON.parse(JSON.stringify((await Promise.resolve(progressEvents[0][1])))),
    JSON.parse(JSON.stringify(stored)),
  );
  assert.equal(taskReads, 5, "the waiter retries the same task after a transient network error");
  assert.equal(recordReads, 1);
  assert.equal(harness.localStorage.getItem("qbw.backtestSubmission.v1"), null, "success clears the pending submission");
  assert.equal(bodyAtPost.background, true);
  assert.equal(bodyAtPost.persist, true);
  assert.equal(bodyAtPost.submission_id, submissionId);
  assert.equal(JSON.parse(storageAtPost).task_id, taskId);
}

async function testResumeNeverPostsAgain() {
  const submission = {
    submission_id: "12345678-1234-4234-8234-000000000009",
    task_id: "12345678123442348234000000000009",
    origin: "editor",
    label: "策略回测",
    started_at: Date.now() - 2500,
  };
  let postCount = 0;
  const calls = [];
  const api = async (url, options = {}) => {
    calls.push({ url, options });
    if (options.method === "POST") { postCount += 1; throw new Error("resume must not POST"); }
    if (url === `/tasks/${submission.task_id}`) {
      return task(submission.task_id, "succeeded", { done: 5, total: 5, message: "完成" }, {
        legacy_ref: { kind: "backtest", id: "bt-resumed" }, result_ref: { kind: "backtest", id: "bt-resumed" },
      });
    }
    if (url === "/backtests/bt-resumed?workspace=true") return { backtest_id: "bt-resumed", status: "succeeded", result: { trades: [] } };
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  harness.localStorage.setItem("qbw.backtestSubmission.v1", JSON.stringify(submission));
  const result = await harness.context.resumePendingBacktestTask();
  assert.equal(postCount, 0, "a page reload resumes with GET /tasks/{id}, never a new POST");
  assert.equal(calls[0].url, `/tasks/${submission.task_id}`);
  assert.equal(result.backtest_id, "bt-resumed");
  assert.equal(harness.localStorage.getItem("qbw.backtestSubmission.v1"), null);
}

async function testTerminalFailureClearsTaskAndAllowsFreshUUID() {
  const terminalStatus = "failed";
  const apiCalls = [];
  let currentStatus = terminalStatus;
  const api = async (url, options = {}) => {
    apiCalls.push({ url, options });
    if (url === "/backtest/run" && options.method === "POST") return { task_id: options.body.submission_id.replace(/-/g, ""), status: "queued" };
    if (url.startsWith("/tasks/")) return task(url.slice("/tasks/".length), currentStatus, {}, { error: { message: "engine failed" } });
    if (url === "/backtests/bt-retry?workspace=true") return { backtest_id: "bt-retry", result: { trades: [] } };
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  await assert.rejects(
    harness.context.startBacktestTask("/backtest/run", { strategy: { name: "amv" } }, { origin: "backtest" }),
    /engine failed/,
  );
  assert.equal(harness.localStorage.getItem("qbw.backtestSubmission.v1"), null, "a failed terminal task is no longer pending");
  const firstId = apiCalls.find((call) => call.url === "/backtest/run").options.body.submission_id;
  currentStatus = "succeeded";
  const retryTaskId = "bt-retry";
  const retryApi = async (url, options = {}) => {
    apiCalls.push({ url, options });
    if (url === "/backtest/run" && options.method === "POST") return { task_id: options.body.submission_id.replace(/-/g, ""), status: "queued" };
    if (url.startsWith("/tasks/")) return task(url.slice("/tasks/".length), "succeeded", {}, { result_ref: { kind: "backtest", id: retryTaskId } });
    if (url === "/backtests/bt-retry?workspace=true") return { backtest_id: retryTaskId, status: "succeeded", result: { trades: [] } };
    throw new Error("Unexpected API " + url);
  };
  harness.context.api = retryApi;
  await harness.context.startBacktestTask("/backtest/run", { strategy: { name: "amv" } }, { origin: "backtest" });
  const ids = apiCalls.filter((call) => call.url === "/backtest/run").map((call) => call.options.body.submission_id);
  assert.equal(ids.length, 2);
  assert.notEqual(ids[1], firstId, "an explicit run after terminal failure uses a fresh submission UUID");
}

function testProgressUsesKnownCountsWithoutPrematureCompletion() {
  const harness = createHarness(async () => { throw new Error("unused"); });
  const submission = { origin: "backtest", label: "回测", started_at: Date.now() - 5000 };
  const update = harness.context.updateBacktestTaskProgress;
  update(task("t", "running", { done: 0, total: null, message: "正在归一化" }), submission);
  assert.equal(harness.nodes.get("bt-task-progress-bar").classList.contains("is-indeterminate"), true);
  assert.match(harness.nodes.get("bt-task-progress-detail").textContent, /正在归一化/);
  update(task("t", "running", { done: 1, total: 4, message: "计算：20240102" }), submission);
  assert.equal(harness.nodes.get("bt-task-progress-bar").style.width, "25.0%");
  assert.equal(harness.nodes.get("bt-task-progress-value").textContent, "交易日进度 25.0%");
  assert.match(harness.nodes.get("bt-task-progress-detail").textContent, /20240102.*1\/4 个交易日/);
  update(task("t", "running", { done: 3, total: 4, message: "计算：20240104" }), submission);
  assert.equal(harness.nodes.get("bt-task-progress-bar").style.width, "75.0%");
  update(task("t", "running", { done: 4, total: 4, message: "整理与保存" }), submission);
  assert.equal(harness.nodes.get("bt-task-progress-bar").style.width, "100.0%");
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "正在整理/保存结果",
    "finishing the last trading day is not presented as task completion");
  update(task("t", "succeeded", { done: 4, total: 4, message: "完成" }), submission);
  assert.match(harness.nodes.get("bt-task-progress-status").textContent, /已完成/);
  update(task("t", "failed", { done: 0, total: null, message: "输入失败" }), submission);
  assert.equal(harness.nodes.get("bt-task-progress-bar").classList.contains("is-indeterminate"), false,
    "a failed preparation must stop the animated progress bar");
}

function testHistoryMergesTaskAndResultReferences() {
  const harness = createHarness(async () => { throw new Error("unused"); });
  const records = [{ backtest_id: "bt-a" }, { backtest_id: "bt-b" }];
  const tasks = [
    task("task-a", "running", {}, { legacy_ref: { kind: "backtest", id: "bt-a" } }),
    task("task-b", "succeeded", {}, { result_ref: { kind: "backtest", id: "bt-b" } }),
    task("task-c", "failed"),
  ];
  const merged = harness.context.mergeBacktestHistory(records, tasks);
  assert.equal(merged.length, 3, "each task/result pair appears once in history");
  assert.deepEqual(JSON.parse(JSON.stringify(merged.slice(0, 2).map((item) => item.task.task_id))), ["task-a", "task-b"]);
  assert.equal(merged[2].task.task_id, "task-c");
  assert.match(harness.context.backtestTaskRow(tasks[0]), /data-task-cancel="task-a"/,
    "an active task in the existing history table has a stop action");
}

function testHistoryTaskRowReadsWrappedSubmissionSnapshot() {
  const harness = createHarness(async () => { throw new Error("unused"); });
  const queued = task("wrapped-task", "running", { done: 2, total: 5 });
  queued.input_snapshot = {
    submission: {
      entry: { method: "POST", path: "/backtest/run" },
      payload: {
        strategy: { name: "b1-gate-v5", params: { peak_stop: 0.11, cost_bps: 5.75 } },
        universe: ["stock:000001.SZ"], start_date: "20200101", end_date: "20261201",
      },
    },
    submission_fingerprint: "opaque",
  };
  const snapshot = harness.context.backtestTaskInputSnapshot(queued);
  assert.equal(snapshot.strategy_name, "b1-gate-v5");
  assert.deepEqual(JSON.parse(JSON.stringify(snapshot.params)), { peak_stop: 0.11, cost_bps: 5.75 });
  const html = harness.context.backtestTaskRow(queued);
  assert.match(html, /b1-gate-v5/);
  assert.doesNotMatch(html, /stock:000001\.SZ|peak_stop|5\.75/);
  assert.equal((html.match(/<td\b/g) || []).length, 10);
}

function testTerminalTaskOnlyRowOffersReuseWithoutAddingColumns() {
  const harness = createHarness(async () => { throw new Error("unused"); });
  const terminalTask = task("task-only-reuse", "failed");
  terminalTask.input_snapshot = {
    request_snapshot: {
      request: { strategy: { name: "amv", params: { peak_stop: 0.04 } }, universe: ["stock:000001.SZ"], initial_cash: 500000 },
      policy: { value: { schema_version: 2, model_id: "daily_ohlc_exact" } },
    },
  };
  const html = harness.context.backtestTaskRow(terminalTask);
  assert.equal((html.match(/<td\b/g) || []).length, 10, "task-only reuse occupies the same columns as result rows");
  assert.match(html, /data-history-task-reuse="task-only-reuse"/);
  assert.doesNotMatch(html, /data-task-cancel=/, "terminal task rows show reuse instead of stop");
}

function testSuccessfulHistorySummaryWithoutResultStaysClickableAndComparable() {
  const harness = createHarness(async () => { throw new Error("unused"); });
  const record = { backtest_id: "bt-summary", status: "success", strategy_name: "B1", total_return: 0.12 };
  const linkedTask = task("summary-task", "succeeded", { done: 4, total: 4 }, {
    result_ref: { kind: "backtest", id: "bt-summary" },
  });
  const entry = harness.context.mergeBacktestHistory([record], [linkedTask])[0];
  assert.equal(entry.record.result, undefined, "the history endpoint returns a summary without result payload");
  assert.equal(harness.context.backtestEntryUsesTaskRow(entry), false,
    "a successful summary is rendered as a result row rather than a task-only row");
  const html = harness.context.backtestRecordRow(entry.record, entry.task);
  assert.match(html, /data-backtest-id="bt-summary"/);
  assert.equal((html.match(/<td\b/g) || []).length, 10);
  assert.match(html, /data-history-note="bt-summary"/);
  assert.match(html, /data-history-star="bt-summary"/);
  assert.doesNotMatch(html, /class="history-compare-check"[^>]*disabled/,
    "successful summaries remain available for compare and replay");
}

function testSubmissionUuidFallsBackToSecureRandomBytes() {
  const harness = createHarness(async () => { throw new Error("unused"); });
  harness.context.window.crypto = {
    getRandomValues(bytes) {
      bytes.set([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]);
      return bytes;
    },
  };
  const submission = harness.context.newBacktestSubmission({ origin: "backtest" });
  assert.match(submission.submission_id, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    "secure getRandomValues fallback creates a canonical version-4 UUID on HTTP origins");
  assert.equal(submission.task_id, submission.submission_id.replace(/-/g, ""));
}

async function testReplayUsesTheSameBackgroundWaiter() {
  const submissionId = "12345678-1234-4234-8234-000000000001";
  const taskId = submissionId.replace(/-/g, "");
  const calls = [];
  const api = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === "/backtests/source-1/replay" && options.method === "POST") return { task_id: taskId, status: "queued" };
    if (url === `/tasks/${taskId}`) return task(taskId, "succeeded", { done: 2, total: 2 }, {
      result_ref: { kind: "backtest", id: "bt-replay" }, legacy_ref: { kind: "backtest", id: "bt-replay" },
    });
    if (url === "/backtests/bt-replay?workspace=true") return {
      backtest_id: "bt-replay", status: "succeeded", result: { trades: [] },
      request_snapshot: { lineage: { source_backtest_id: "source-1", mode: "strict" } },
    };
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  const detail = new Element("con-replay-detail");
  const opened = [];
  const state = {
    replayInspection: { source_backtest_id: "source-1", replayable: true },
    callbacks: {
      runBacktestTask: (endpoint, body, options) => harness.context.startBacktestTask(endpoint, body, options),
      openBacktestRecord: (record) => opened.push(record),
    },
  };
  const replayContext = {
    state,
    selectedBacktestIds: () => ["source-1"],
    selectedReplayPermissions: () => ({ allow_data_change: true, allow_source_change: false }),
    clearError() {},
    showError() {},
    $: (id) => id === "con-replay-detail" ? detail : null,
    JSON,
  };
  replayContext.showReplayLineage = evaluate(consolidationSource, "showReplayLineage", replayContext);
  const executeReplay = evaluate(consolidationSource, "executeReplay", replayContext);
  await executeReplay();
  const start = calls.find((call) => call.url === "/backtests/source-1/replay" && call.options.method === "POST");
  assert.equal(start.options.body.check_only, false, "replay remains on the permission-checked replay endpoint");
  assert.equal(start.options.body.allow_data_change, true);
  assert.equal(start.options.body.allow_source_change, false);
  assert.equal(start.options.body.background, true);
  assert.equal(start.options.body.submission_id, submissionId);
  assert.equal(opened[0].backtest_id, "bt-replay");
  assert.equal(detail.title, "source-1");
  assert.match(detail.textContent, /严格复现 · 来源 source-1/);
}

async function testQueuedCancellationStopsAndClearsOnlyAfterTerminalRead() {
  const submissionId = "12345678-1234-4234-8234-000000000001";
  const taskId = submissionId.replace(/-/g, "");
  const calls = [];
  let finishSleep;
  let signalSleep;
  const sleepStarted = new Promise((resolve) => { signalSleep = resolve; });
  let queuedSeen;
  const queued = new Promise((resolve) => { queuedSeen = resolve; });
  const api = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === "/backtest/run" && options.method === "POST") return { task_id: taskId, status: "queued" };
    if (url === `/tasks/${taskId}` && calls.filter((call) => call.url === url).length === 1) {
      queuedSeen();
      return task(taskId, "queued", { done: 0, total: null, message: "排队中" });
    }
    if (url === `/tasks/${taskId}/cancel` && options.method === "POST") {
      return { task_id: taskId, status: "interrupted", error: { code: "user_cancelled", message: "用户停止" } };
    }
    if (url === `/tasks/${taskId}`) return task(taskId, "interrupted", {}, { error: { code: "user_cancelled", message: "用户停止" } });
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  harness.context.sleep = () => { signalSleep(); return new Promise((resolve) => { finishSleep = resolve; }); };
  const pending = harness.context.startBacktestTask("/backtest/run", { strategy: { name: "amv" } }, { origin: "backtest" });
  const stoppedPromise = assert.rejects(pending, /用户停止|已停止/);
  await queued;
  await sleepStarted;
  const stopped = await harness.context.cancelBacktestTask(taskId);
  assert.equal(stopped.status, "interrupted");
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "已停止");
  assert.ok(calls.some((call) => call.url === `/tasks/${taskId}/cancel` && call.options.method === "POST"));
  finishSleep();
  await stoppedPromise;
  assert.equal(harness.localStorage.getItem("qbw.backtestSubmission.v1"), null);
}

async function testRunningCancellationWaitsForActualTerminalStateAndIgnoresRepeatedClicks() {
  const submissionId = "12345678-1234-4234-8234-000000000001";
  const taskId = submissionId.replace(/-/g, "");
  let releaseSleep;
  let signalSleep;
  const sleepStarted = new Promise((resolve) => { signalSleep = resolve; });
  let sawRunning;
  const runningSeen = new Promise((resolve) => { sawRunning = resolve; });
  let cancelCalls = 0;
  let releaseCancel;
  let signalCancel;
  const cancelStarted = new Promise((resolve) => { signalCancel = resolve; });
  let stopped = false;
  const api = async (url, options = {}) => {
    if (url === "/backtest/run" && options.method === "POST") return { task_id: taskId, status: "queued" };
    if (url === `/tasks/${taskId}/cancel` && options.method === "POST") {
      cancelCalls += 1;
      signalCancel();
      return new Promise((resolve) => { releaseCancel = () => { stopped = true; resolve({ task_id: taskId, status: "running", cancel_requested: true }); }; });
    }
    if (url === `/tasks/${taskId}`) {
      if (!sawRunning.called) { sawRunning.called = true; sawRunning(); }
      return stopped
        ? task(taskId, "interrupted", { done: 3, total: 10, message: "正在停止，等待当前计算步骤结束" }, { error: { code: "user_cancelled", message: "用户停止" } })
        : task(taskId, "running", { done: 3, total: 10, message: "正在计算" });
    }
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  harness.context.sleep = () => { signalSleep(); return new Promise((resolve) => { releaseSleep = resolve; }); };
  const pending = harness.context.startBacktestTask("/backtest/run", { strategy: { name: "amv" } }, { origin: "backtest" });
  const stoppedPromise = assert.rejects(pending, /用户停止|已停止/);
  await runningSeen;
  await sleepStarted;
  const first = harness.context.cancelBacktestTask(taskId);
  await cancelStarted;
  const repeated = harness.context.cancelBacktestTask(taskId);
  assert.equal(cancelCalls, 1, "repeated clicks share one in-flight cancellation request");
  releaseCancel();
  const accepted = await first;
  await repeated;
  assert.equal(accepted.status, "running", "accepted cancellation is not shown as stopped yet");
  const afterAcceptedRepeat = await harness.context.cancelBacktestTask(taskId);
  assert.equal(afterAcceptedRepeat.cancel_requested, true);
  assert.equal(cancelCalls, 1, "a task already stopping is not sent a second cancel request");
  assert.match(harness.nodes.get("bt-task-progress-status").textContent, /正在停止/);
  assert.equal(harness.nodes.get("bt-task-stop").disabled, true);
  releaseSleep();
  await stoppedPromise;
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "已停止");
  assert.match(harness.nodes.get("bt-task-progress-detail").textContent, /用户停止/);
  assert.match(harness.nodes.get("bt-task-progress-detail").textContent, /3\/10 个交易日/);
}

async function testCancellationFailureDoesNotPretendStopped() {
  const submissionId = "12345678-1234-4234-8234-000000000007";
  const taskId = submissionId.replace(/-/g, "");
  const harness = createHarness(async (url, options = {}) => {
    if (url === `/tasks/${taskId}/cancel` && options.method === "POST") {
      throw Object.assign(new Error("cancellation unavailable"), { status: 409 });
    }
    throw new Error("Unexpected API " + url);
  });
  const submission = { submission_id: submissionId, task_id: taskId, origin: "editor", label: "编辑器回测", started_at: Date.now() };
  harness.state.backtestTaskSubmission = submission;
  harness.context.updateBacktestTaskProgress(task(taskId, "running", { done: 2, total: 5, message: "正在计算" }), submission);
  await assert.rejects(harness.context.cancelBacktestTask(taskId), /cancellation unavailable/);
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "运行中");
  assert.notEqual(harness.nodes.get("bt-task-progress-status").textContent, "已停止");
  assert.equal(harness.nodes.get("bt-task-stop").disabled, false);
  assert.equal(submission.cancel_requested, undefined);
}

async function testCompletionRaceWinsOverCancelRequest() {
  const submissionId = "12345678-1234-4234-8234-000000000001";
  const taskId = submissionId.replace(/-/g, "");
  const record = { backtest_id: "bt-race", status: "succeeded", result: { trades: [] } };
  let taskReads = 0;
  let signalRunning;
  const runningSeen = new Promise((resolve) => { signalRunning = resolve; });
  const api = async (url, options = {}) => {
    if (url === "/backtest/run" && options.method === "POST") return { task_id: taskId, status: "queued" };
    if (url === `/tasks/${taskId}/cancel` && options.method === "POST") return { task_id: taskId, status: "succeeded" };
    if (url === `/tasks/${taskId}`) {
      taskReads += 1;
      if (taskReads === 1) { signalRunning(); return task(taskId, "running", { done: 3, total: 3, message: "整理结果" }); }
      return task(taskId, "succeeded", { done: 3, total: 3 }, { result_ref: { kind: "backtest", id: "bt-race" } });
    }
    if (url === "/backtests/bt-race?workspace=true") return record;
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  let releaseSleep;
  harness.context.sleep = () => new Promise((resolve) => { releaseSleep = resolve; });
  const pending = harness.context.startBacktestTask("/backtest/run", { strategy: { name: "amv" } }, { origin: "backtest" });
  await runningSeen;
  const successPromise = pending;
  await new Promise((resolve) => setImmediate(resolve));
  const cancelResult = await harness.context.cancelBacktestTask(taskId);
  releaseSleep();
  const resolved = await successPromise;
  assert.equal(cancelResult.status, "succeeded");
  assert.equal(resolved.backtest_id, "bt-race");
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "已完成");
}

async function testRefreshShowsOwnerInterruptionWithoutRestarting() {
  const submission = {
    submission_id: "12345678-1234-4234-8234-000000000009",
    task_id: "12345678123442348234000000000009",
    origin: "editor", label: "策略编辑器回测", started_at: Date.now() - 2000,
  };
  let posts = 0;
  const api = async (url, options = {}) => {
    if (options.method === "POST") { posts += 1; throw new Error("resume must not POST"); }
    if (url === `/tasks/${submission.task_id}`) {
      return task(submission.task_id, "interrupted", {}, { error: { code: "owner_interrupted", message: "worker restarted" } });
    }
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  harness.localStorage.setItem("qbw.backtestSubmission.v1", JSON.stringify(submission));
  await assert.rejects(harness.context.resumePendingBacktestTask(), /worker restarted/);
  assert.equal(posts, 0);
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "运行被中断");
  assert.equal(harness.localStorage.getItem("qbw.backtestSubmission.v1"), null);
}

async function testHistoryStopUsesTheTaskCancelEndpoint() {
  const calls = [];
  const harness = createHarness(async (url, options = {}) => {
    calls.push({ url, options });
    if (url === "/tasks/history-task/cancel" && options.method === "POST") {
      return { task_id: "history-task", status: "interrupted", error: { code: "user_cancelled", message: "已停止" } };
    }
    throw new Error("Unexpected API " + url);
  });
  const result = await harness.context.cancelBacktestTask("history-task");
  assert.equal(result.status, "interrupted");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/tasks/history-task/cancel");
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "已停止");
}

async function testNewRunCannotAdoptAnotherEntrysActivePromise() {
  let posts = 0;
  const harness = createHarness(async (url, options = {}) => {
    if (options.method === "POST") posts += 1;
    throw new Error("unexpected request");
  });
  const priorRecord = { backtest_id: "bt-existing", result: { trades: [] } };
  harness.state.backtestTaskSubmission = { task_id: "task-existing", label: "编辑器回测" };
  harness.state.backtestTaskPromise = Promise.resolve(priorRecord);
  await assert.rejects(
    harness.context.startBacktestTask("/backtests/source/replay", { check_only: false }, { origin: "replay" }),
    /已有回测任务/,
  );
  assert.equal(posts, 0, "a replay request cannot be reported as another entry's old result");
  assert.equal(await harness.context.startBacktestTask(null, null, { resume: true }), priorRecord,
    "the explicit resume path may join the existing waiter");
}

async function testSuccessCancelReceiptWithoutRefsWaitsForCanonicalResultRef() {
  const submissionId = "12345678-1234-4234-8234-000000000001";
  const taskId = submissionId.replace(/-/g, "");
  let releaseFirstRead;
  let signalFirstRead;
  const firstRead = new Promise((resolve) => { signalFirstRead = resolve; });
  let taskReads = 0;
  const record = { backtest_id: "bt-race-ref", status: "succeeded", result: { trades: [] } };
  const api = async (url, options = {}) => {
    if (url === "/backtest/run" && options.method === "POST") return { task_id: taskId, status: "queued" };
    if (url === `/tasks/${taskId}/cancel` && options.method === "POST") return { task_id: taskId, status: "succeeded" };
    if (url === `/tasks/${taskId}`) {
      taskReads += 1;
      if (taskReads === 1) {
        signalFirstRead();
        return new Promise((resolve) => { releaseFirstRead = resolve; });
      }
      return task(taskId, "succeeded", { done: 3, total: 3 }, { result_ref: { kind: "backtest", id: "bt-race-ref" } });
    }
    if (url === "/backtests/bt-race-ref?workspace=true") return record;
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  const pending = harness.context.startBacktestTask("/backtest/run", { strategy: { name: "amv" } }, { origin: "backtest" });
  await firstRead;
  await harness.context.cancelBacktestTask(taskId);
  releaseFirstRead(task(taskId, "running", { done: 3, total: 3, message: "整理结果" }));
  const result = await pending;
  assert.equal(result.backtest_id, "bt-race-ref");
  assert.equal(taskReads, 2, "a success cancel receipt without refs waits for the task's canonical result reference");
}

async function testUnknownPostOutcomeOffersSameRequestRetryWithoutAutoResubmit() {
  const calls = [];
  let postCount = 0;
  let notify404;
  const saw404 = new Promise((resolve) => { notify404 = resolve; });
  let storageAfterTask = null;
  const taskId = "12345678123442348234000000000001";
  const record = { backtest_id: "bt-retried", status: "succeeded", result: { trades: [] } };
  const api = async (url, options = {}) => {
    calls.push({ url, options });
    if (url === "/backtest/run" && options.method === "POST") {
      postCount += 1;
      if (postCount === 1) throw Object.assign(new Error("connection dropped"), { status: 0 });
      return { task_id: taskId, status: "queued" };
    }
    if (url === `/tasks/${taskId}`) {
      if (postCount === 1) {
        notify404();
        throw Object.assign(new Error("not found yet"), { status: 404 });
      }
      return task(taskId, "succeeded", { done: 3, total: 3 }, { result_ref: { kind: "backtest", id: "bt-retried" } });
    }
    if (url === "/backtests/bt-retried?workspace=true") return record;
    throw new Error("Unexpected API " + url);
  };
  const harness = createHarness(api);
  harness.context.sleep = () => new Promise((resolve) => setImmediate(resolve));
  harness.context.loadHistory = async () => {
    const stored = harness.localStorage.getItem("qbw.backtestSubmission.v1");
    if (stored && storageAfterTask === null) storageAfterTask = stored;
  };
  const originalBody = { strategy: { name: "amv", params: { cost_bps: 0.5 } }, universe: ["stock:000001.SZ"] };
  const pending = harness.context.startBacktestTask("/backtest/run", originalBody, { origin: "backtest" });
  await saw404;
  while (harness.nodes.get("bt-task-retry").hidden) await new Promise((resolve) => setImmediate(resolve));
  assert.equal(postCount, 1, "a missing task lookup never automatically resubmits");
  const persisted = JSON.parse(harness.localStorage.getItem("qbw.backtestSubmission.v1"));
  assert.equal(persisted.request.endpoint, "/backtest/run");
  assert.equal(persisted.request.body.submission_id, persisted.submission_id);
  assert.equal(harness.nodes.get("bt-task-progress-status").textContent, "尚未确认服务端收到本次请求");
  await harness.context.retryUnconfirmedBacktestSubmission();
  const result = await pending;
  const posts = calls.filter((call) => call.url === "/backtest/run" && call.options.method === "POST");
  assert.equal(posts.length, 2);
  assert.deepEqual(JSON.parse(JSON.stringify(posts[1].options.body)), JSON.parse(JSON.stringify(posts[0].options.body)),
    "the explicit retry resends the exact saved request with the same submission ID");
  assert.equal(result.backtest_id, "bt-retried");
  assert.equal(JSON.parse(storageAfterTask).request, undefined,
    "the stored body is removed as soon as GET confirms the task exists");
  assert.equal(harness.localStorage.getItem("qbw.backtestSubmission.v1"), null);
}

let testDeadline = null;

async function main() {
  testDeadline = setTimeout(() => { process.stderr.write("async test timed out after 12 seconds\n"); process.exit(2); }, 12000);
  await testAcceptedTaskPollingAndTransientErrors();
  await testResumeNeverPostsAgain();
  await testTerminalFailureClearsTaskAndAllowsFreshUUID();
  testProgressUsesKnownCountsWithoutPrematureCompletion();
  testHistoryMergesTaskAndResultReferences();
  testHistoryTaskRowReadsWrappedSubmissionSnapshot();
  testTerminalTaskOnlyRowOffersReuseWithoutAddingColumns();
  testSuccessfulHistorySummaryWithoutResultStaysClickableAndComparable();
  testSubmissionUuidFallsBackToSecureRandomBytes();
  await testReplayUsesTheSameBackgroundWaiter();
  await testQueuedCancellationStopsAndClearsOnlyAfterTerminalRead();
  await testRunningCancellationWaitsForActualTerminalStateAndIgnoresRepeatedClicks();
  await testCancellationFailureDoesNotPretendStopped();
  await testCompletionRaceWinsOverCancelRequest();
  await testRefreshShowsOwnerInterruptionWithoutRestarting();
  await testHistoryStopUsesTheTaskCancelEndpoint();
  await testNewRunCannotAdoptAnotherEntrysActivePromise();
  await testSuccessCancelReceiptWithoutRefsWaitsForCanonicalResultRef();
  await testUnknownPostOutcomeOffersSameRequestRetryWithoutAutoResubmit();
  clearTimeout(testDeadline);
  process.stdout.write("Async backtest tasks, progress, recovery, and replay passed\n");
}

main().catch((error) => {
  if (testDeadline) clearTimeout(testDeadline);
  process.stderr.write((error && error.stack) || String(error));
  process.exitCode = 1;
});
