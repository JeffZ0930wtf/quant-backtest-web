"use strict";

/* Small workflows that sit beside the six primary workspaces. */
(() => {
  const state = {
    mounted: false,
    api: null,
    callbacks: {},
    plans: [],
    planVersions: [],
    currentPlan: null,
    currentScreenAssets: [],
    screenResultGeneration: 0,
    maintenance: null,
    maintenanceTimer: null,
    replayInspection: null,
    compareChart: null,
  };
  const $ = (id) => document.getElementById(id);
  const escapeHtml = (value) => String(value ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const setText = (id, value) => { const node = $(id); if (node) node.textContent = String(value ?? ""); };

  function errorText(error) {
    const detail = error && error.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object") {
      if (typeof detail.message === "string") return detail.message;
      if (typeof detail.detail === "string") return detail.detail;
      return JSON.stringify(detail);
    }
    return error && error.message ? error.message : String(error || "未知错误");
  }

  function showError(id, error, prefix = "") {
    const box = $(id);
    if (!box) return;
    box.hidden = false;
    box.textContent = [prefix, errorText(error)].filter(Boolean).join("：");
  }

  function clearError(id) {
    const box = $(id);
    if (box) { box.hidden = true; box.textContent = ""; }
  }

  function bind(id, eventName, action, errorId) {
    const node = $(id);
    if (!node || node.dataset.consolidationBound === "1") return;
    node.dataset.consolidationBound = "1";
    node.addEventListener(eventName, (event) => {
      if (eventName === "submit" && event && event.preventDefault) event.preventDefault();
      const result = action(event);
      if (result && typeof result.catch === "function") {
        result.catch((error) => errorId ? showError(errorId, error) : console.warn(errorText(error)));
      }
    });
  }

  function setOptions(select, rows, valueOf, labelOf, placeholder) {
    if (!select) return;
    const previous = select.value;
    select.innerHTML = `<option value="">${escapeHtml(placeholder)}</option>` + rows.map((row) =>
      `<option value="${escapeHtml(valueOf(row))}">${escapeHtml(labelOf(row))}</option>`).join("");
    if (rows.some((row) => valueOf(row) === previous)) select.value = previous;
  }

  function screenPlansChanged() {
    const select = $("con-screen-plan");
    const previous = select ? select.value : "";
    const plans = state.plans.filter((plan) => plan && plan.mode === "expression");
    if (select) {
      setOptions(select, plans, (plan) => plan.plan_id,
        (plan) => `${plan.name || plan.plan_id} · ${String(plan.revision || "").slice(0, 10)}`,
        "新建表达式方案");
      if (plans.some((plan) => plan.plan_id === previous)) select.value = previous;
    }
    return plans;
  }

  function selectScreenTab(name) {
    const tabs = Array.from(document.querySelectorAll("[data-screen-tab]"));
    const panels = Array.from(document.querySelectorAll("[data-screen-panel]"));
    if (!tabs.some((tab) => tab.dataset.screenTab === name)) return;
    for (const tab of tabs) {
      const selected = tab.dataset.screenTab === name;
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
    }
    for (const panel of panels) panel.hidden = panel.dataset.screenPanel !== name;
    if (name === "plans" && !state.plans.length) loadScreenPlans().catch((error) => showError("con-screen-plan-error", error));
    if (name === "history") loadScreenHistory().catch((error) => showError("con-screen-plan-error", error));
  }

  async function loadScreenPlans() {
    const data = await state.api("/screen/plans");
    state.plans = Array.isArray(data && data.plans) ? data.plans : [];
    screenPlansChanged();
    return state.plans;
  }

  async function loadScreenPlanVersions() {
    const planId = String(($("con-screen-plan") || {}).value || "");
    const select = $("con-screen-revision");
    if (!planId) {
      state.planVersions = [];
      if (select) { select.innerHTML = '<option value="">选择方案后加载</option>'; select.disabled = true; }
      return [];
    }
    const data = await state.api(`/screen/plans/${encodeURIComponent(planId)}/versions`);
    state.planVersions = Array.isArray(data && data.versions) ? data.versions : [];
    setOptions(select, state.planVersions, (item) => item.revision,
      (item) => `${item.revision || ""} · ${item.created_at || ""}`, "选择方案修订");
    if (select) select.disabled = state.planVersions.length === 0;
    return state.planVersions;
  }

  function screenFormRequest() {
    if (!state.callbacks.getScreenRequest) throw new Error("选股表单暂不可用");
    const request = state.callbacks.getScreenRequest();
    if (!request || typeof request !== "object" || !String(request.expression || "").trim()) {
      throw new Error("请先填写选股表达式");
    }
    return request;
  }

  async function saveScreenPlan() {
    clearError("con-screen-plan-error");
    const name = String(($("con-screen-plan-name") || {}).value || "").trim();
    if (!name) throw new Error("请填写方案名称");
    const selectedPlanId = String(($("con-screen-plan") || {}).value || "");
    const body = { name, mode: "expression", request: screenFormRequest() };
    if (state.currentPlan && state.currentPlan.plan_id === selectedPlanId) body.plan_id = selectedPlanId;
    const result = await state.api("/screen/plans", { method: "POST", body });
    const plan = result && result.plan;
    if (!plan || plan.mode !== "expression") throw new Error("方案保存接口没有返回表达式方案");
    state.currentPlan = plan;
    await loadScreenPlans();
    if ($("con-screen-plan")) $("con-screen-plan").value = plan.plan_id;
    await loadScreenPlanVersions();
    if ($("con-screen-revision")) $("con-screen-revision").value = plan.revision || "";
    setText("con-screen-plan-status", `已保存 ${plan.name || name} · 修订 ${plan.revision || "—"}`);
  }

  function applyScreenPlanRequest(request) {
    const expression = $("screen-expression");
    if (expression) expression.value = request.expression || "";
    const asOf = $("screen-asof");
    if (asOf) asOf.value = request.as_of || "";
    const order = $("screen-order");
    const customOrder = $("screen-order-custom");
    if (order) {
      const savedOrder = request.order_by || "score desc";
      const known = Array.from(order.options).some((option) => option.value === savedOrder);
      order.value = known ? savedOrder : "custom";
      if (!known && customOrder) customOrder.value = savedOrder;
      order.dispatchEvent(new Event("change", { bubbles: true }));
    }
    const universe = $("screen-universe");
    if (universe) {
      const value = Array.isArray(request.universe) ? "custom" : request.universe || "all_a";
      universe.value = value;
      universe.dispatchEvent(new Event("change", { bubbles: true }));
    }
    if (Array.isArray(request.universe) && $("screen-custom")) $("screen-custom").value = request.universe.join(",");
    for (const [field, value] of [
      ["screen-exclude-st", request.exclude_st],
      ["screen-exclude-suspended", request.exclude_suspended],
      ["screen-tradable", request.tradable],
      ["screen-board-main", (request.boards || []).includes("main")],
      ["screen-board-chinext", (request.boards || []).includes("chinext")],
      ["screen-board-star", (request.boards || []).includes("star")],
      ["screen-board-bse", (request.boards || []).includes("bse")],
    ]) if ($(field) && value !== undefined) $(field).checked = value;
  }

  async function loadScreenPlan() {
    const planId = String(($("con-screen-plan") || {}).value || "");
    if (!planId) throw new Error("先选择保存的表达式方案");
    const revision = String(($("con-screen-revision") || {}).value || "");
    const query = revision ? `?revision=${encodeURIComponent(revision)}` : "";
    const data = await state.api(`/screen/plans/${encodeURIComponent(planId)}${query}`);
    const plan = data && data.plan;
    if (!plan || plan.mode !== "expression") throw new Error("选中的方案不是可运行的表达式方案");
    state.currentPlan = plan;
    if ($("con-screen-plan-name")) $("con-screen-plan-name").value = plan.name || "";
    applyScreenPlanRequest(plan.request || {});
    setText("con-screen-plan-status", `已加载 ${plan.name || plan.plan_id} · ${plan.revision || "—"}`);
    selectScreenTab("expression");
  }

  function screenRows(outcome) {
    const payload = outcome && outcome.payload && typeof outcome.payload === "object" ? outcome.payload : outcome || {};
    const rows = Array.isArray(payload.rows) ? payload.rows : Array.isArray(payload.results) ? payload.results : [];
    return { payload, rows };
  }

  function stockAsset(value) {
    const raw = String(value || "").trim();
    if (!raw) return "";
    if (/^(stock|etf|index):/i.test(raw)) return raw;
    return `stock:${raw}`;
  }

  function renderScreenOutcome(outcome) {
    const { payload, rows } = screenRows(outcome);
    const selection = outcome && outcome.selection_snapshot && Array.isArray(outcome.selection_snapshot.assets)
      ? outcome.selection_snapshot.assets
      : rows.map((row) => row.code || row.asset || row.symbol);
    state.currentScreenAssets = Array.from(new Set(selection.map(stockAsset).filter(Boolean)));
    const button = $("con-screen-plan-send-backtest");
    if (button) button.disabled = state.currentScreenAssets.length === 0;

    const summary = $("con-screen-plan-summary");
    if (summary) {
      summary.hidden = false;
      summary.textContent = `结果 ${outcome && outcome.screen_id || "历史记录"} · ${outcome && outcome.as_of || payload.as_of || "日期未知"} · ${rows.length} 条候选`;
    }
    const head = $("con-screen-plan-head");
    const body = $("con-screen-plan-body");
    const table = $("con-screen-plan-results");
    if (head) head.innerHTML = "<tr><th>排名</th><th>代码</th><th>名称</th><th>分数</th><th>收盘</th></tr>";
    if (body) body.innerHTML = rows.map((row, index) => {
      const code = row.code || row.asset || row.symbol || "—";
      return `<tr><td>${escapeHtml(row.rank ?? index + 1)}</td><td><code>${escapeHtml(code)}</code></td><td>${escapeHtml(row.name || "—")}</td><td>${escapeHtml(row.score ?? "—")}</td><td>${escapeHtml(row.close ?? "—")}</td></tr>`;
    }).join("");
    if (table) table.hidden = rows.length === 0;
    const warnings = $("con-screen-plan-warnings");
    if (warnings) {
      const items = Array.isArray(payload.warnings) ? payload.warnings : [];
      warnings.hidden = items.length === 0;
      warnings.textContent = items.map((item) => item.message || item).join("\n");
    }
    setText("con-screen-plan-status", state.currentScreenAssets.length
      ? `选股完成 · ${outcome && outcome.screen_id || "结果已载入"} · 可送往回测`
      : "筛选完成但没有候选标的；可调整表达式后重新运行。");
  }

  async function openScreenResult(screenId) {
    const generation = ++state.screenResultGeneration;
    const outcome = await state.api(`/screen/results/${encodeURIComponent(screenId)}`);
    if (generation !== state.screenResultGeneration) return;
    if (outcome && outcome.screen_id && outcome.screen_id !== screenId) {
      throw new Error("保存的选股结果与所选历史记录不一致");
    }
    state.currentPlan = null;
    renderScreenOutcome(outcome);
    selectScreenTab("plans");
  }

  function renderScreenHistory(tasks) {
    const body = $("con-screen-history-body");
    const table = $("con-screen-history-table");
    const empty = $("con-screen-history-empty");
    if (!body || !table || !empty) return;
    const rows = (Array.isArray(tasks) ? tasks : []).filter((task) => task && task.kind === "screen");
    body.innerHTML = rows.map((task) => {
      const result = task.result_ref && task.result_ref.kind === "screen" ? task.result_ref.id :
        task.legacy_ref && task.legacy_ref.kind === "screen" ? task.legacy_ref.id : "";
      const snapshot = task.input_snapshot || {};
      const asOf = snapshot.as_of || snapshot.request && snapshot.request.as_of || "—";
      const action = result
        ? `<button class="btn btn-ghost btn-sm" type="button" data-screen-result="${escapeHtml(result)}">查看结果</button>`
        : "结果不可用";
      return `<tr><td>${escapeHtml(asOf)}</td><td>${escapeHtml(task.status || "unknown")}</td><td>${escapeHtml(task.task_id || "")}</td><td>${action}</td></tr>`;
    }).join("");
    table.hidden = rows.length === 0;
    empty.hidden = rows.length > 0;
    empty.textContent = rows.length ? "" : "暂无选股运行历史";
  }

  async function loadScreenHistory() {
    const data = await state.api("/tasks?kind=screen&limit=100");
    renderScreenHistory(data && data.tasks);
  }

  async function screenHistoryClick(event) {
    const button = event.target.closest("[data-screen-result]");
    if (!button) return;
    try { await openScreenResult(button.dataset.screenResult); }
    catch (error) { showError("con-screen-plan-error", error, "读取选股历史失败"); }
  }

  async function pollTask(taskId, onProgress) {
    const started = Date.now();
    for (;;) {
      const task = await state.api(`/tasks/${encodeURIComponent(taskId)}`);
      if (onProgress) onProgress(task);
      if (["succeeded", "failed", "interrupted"].includes(task && task.status)) return task;
      if (Date.now() - started > 600000) throw new Error("任务等待超过 10 分钟；可在数据/选股历史中刷新状态。");
      await new Promise((resolve) => window.setTimeout(resolve, 500));
    }
  }

  function updateScreenProgress(task) {
    const progress = task && task.progress || {};
    const node = $("con-screen-plan-progress");
    if (node) node.hidden = false;
    const bar = $("con-screen-plan-progress-bar");
    const total = Number(progress.total);
    const done = Number(progress.done);
    if (bar) bar.style.width = Number.isFinite(total) && total > 0 ? `${Math.min(100, Math.max(0, done / total * 100))}%` : "0%";
    setText("con-screen-plan-progress-text", `${task && task.status || "排队"}${progress.message ? ` · ${progress.message}` : ""}`);
  }

  async function runScreenPlan() {
    clearError("con-screen-plan-error");
    const planId = String(($("con-screen-plan") || {}).value || "");
    if (!planId) throw new Error("先保存或选择表达式方案");
    const body = {};
    const revision = String(($("con-screen-revision") || {}).value || "");
    const latestNode = $("screen-latest-date");
    const latest = String(latestNode && latestNode.dataset ? latestNode.dataset.date || "" : "").trim();
    const asOf = String(($("con-screen-run-date") || {}).value || "").trim() || latest;
    if (!asOf) throw new Error("本地没有可用的最新交易日，请先更新行情数据");
    if (revision) body.revision = revision;
    if (asOf) body.as_of = asOf.replace(/-/g, "");
    const accepted = await state.api(`/screen/plans/${encodeURIComponent(planId)}/run`, { method: "POST", body });
    if (!accepted || !accepted.task_id || !accepted.screen_id) throw new Error("方案运行没有返回选股任务引用");
    setText("con-screen-plan-status", `任务 ${accepted.task_id} 已排队，读取真实进度…`);
    const task = await pollTask(accepted.task_id, updateScreenProgress);
    if (task.status !== "succeeded") throw new Error(task.error && task.error.message || `选股任务状态：${task.status}`);
    const result = await state.api(`/screen/results/${encodeURIComponent(accepted.screen_id)}`);
    renderScreenOutcome(result);
    const progress = $("con-screen-plan-progress");
    if (progress) progress.hidden = true;
    await loadScreenHistory();
  }

  function sendScreenResult() {
    if (!state.currentScreenAssets.length) throw new Error("当前结果没有可送往回测的标的");
    if (state.callbacks.sendScreenCandidatesToBacktest) {
      state.callbacks.sendScreenCandidatesToBacktest(state.currentScreenAssets.slice());
    }
  }

  function selectedBacktestIds() {
    if (state.callbacks.selectedBacktests) return state.callbacks.selectedBacktests();
    return Array.from(document.querySelectorAll("#history-body .history-compare-check:checked"))
      .map((input) => String(input.value || "")).filter(Boolean);
  }

  function selectedReplayPermissions() {
    return {
      allow_data_change: Boolean(($("con-replay-data-change") || {}).checked),
      allow_source_change: Boolean(($("con-replay-source-change") || {}).checked),
    };
  }

  function updateCompareControls() {
    const ids = selectedBacktestIds();
    const compare = $("con-compare-run");
    const inspect = $("con-replay-check");
    const run = $("con-replay-run");
    const selection = ids.join(",");
    if (selection !== state.compareSelection) {
      state.compareSelection = selection;
      state.comparisonRuns = null;
      state.replayInspection = null;
      state.compareChart?.remove();
      state.compareChart = null;
      clearError("con-compare-error");
      for (const id of ["con-compare-output", "con-compare-summary", "con-replay-detail"]) {
        if ($(id)) $(id).hidden = true;
      }
      for (const id of ["con-replay-data-change", "con-replay-source-change", "con-show-all"]) {
        if ($(id)) $(id).checked = false;
      }
    }
    if ($("con-replay-controls")) $("con-replay-controls").hidden = ids.length !== 1;
    if (compare) {
      compare.hidden = ids.length === 1;
      compare.disabled = ids.length < 2 || ids.length > 5;
    }
    if (inspect) inspect.disabled = ids.length !== 1;
    setText("con-replay-target", !ids.length ? "到历史记录勾选 2–5 条实验进行对比，选择 1 条可检查复现条件。" :
      (ids.length === 1 ? "复现目标 " : "已选择 ") + ids.map(id => id.slice(0, 8)).join(" · "));
    const inspection = state.replayInspection;
    if (run) run.disabled = ids.length !== 1 || !inspection || inspection.source_backtest_id !== ids[0] || inspection.replayable !== true;
    const required = inspection && Array.isArray(inspection.required_permissions) ? inspection.required_permissions : [];
    const permissions = selectedReplayPermissions();
    if (run && (required.includes("allow_data_change") && !permissions.allow_data_change ||
        required.includes("allow_source_change") && !permissions.allow_source_change ||
        required.some((name) => !["allow_data_change", "allow_source_change"].includes(name)))) run.disabled = true;
  }

  const compareColors = ["#69a8ff", "#4bd2aa", "#f2ae5c", "#dc84d8", "#ff7c73"];
  const fieldLabels = {
    start_date: "实际开始", end_date: "实际结束", initial_cash: "初始资金（元）", adjust: "复权", universe: "标的范围",
    requested_start: "设置开始日期", requested_end: "设置结束日期",
    key: "策略", source_hash: "源码版本", params: "策略参数", schema_version: "配置版本", model_id: "撮合模型",
    model_version: "撮合版本", commission_bps: "佣金（万分之）", fixed_fee: "固定费用（元）",
    min_commission: "最低佣金（元）", stamp_duty_bps: "印花税（万分之）", slippage_bps: "滑点（万分之）",
    lot_size: "每手股数", allow_fractional: "允许碎股", fee_schedule: "分段费率", terminal: "结束持仓",
    settlement: "交收规则", insufficient_cash: "现金不足", missing_bar: "缺失行情", zero_volume: "零成交量",
    missing_volume: "缺失成交量", books: "分账户权重", timing: "默认成交时点", tif: "订单有效期", on_bar: "默认决策时点",
    execution_frequency: "执行频率", intraday_execution_supported: "支持日内执行", same_bar_execution: "同日成交",
    volume: "成交量口径", stop_rule: "止损撮合", price_slippage: "滑点模型", effective_date: "生效日",
    buy_bps: "买入费率（万分之）", sell_bps: "卖出费率（万分之）",
  };
  const fieldValues = {
    qfq: "前复权", hfq: "后复权", raw: "不复权", default: "默认", T1: "T+1", T0: "T+0",
    mark: "按收盘价计值", liquidate: "尝试清仓", resize: "缩减数量", reject: "拒单", wait: "等待",
    block: "禁止成交", allow: "允许成交", ignore: "忽略", daily_ohlc_exact: "日线撮合", daily: "日线",
    next_open: "次日开盘", close: "收盘", open: "开盘", GTC: "撤销前有效", none: "无",
    "daily phase approximation": "按日线时点近似", "whole-session daily volume proxy": "以全天成交量为准",
    "gap open or trigger on low breach": "跳空按开盘价，否则按触发价",
  };

  function compareRunName(run, index) {
    const label = state.callbacks.strategyLabel(run.strategy_name);
    return `${String.fromCharCode(65 + index)} · ${label} · ${run.backtest_id.slice(0, 8)}`;
  }

  function compareValue(value, key) {
    if (value === "" && key === "requested_start") return "最早可用";
    if (value === "" && key === "requested_end") return "最新可用";
    if (value == null) return "未记录";
    if (["start_date","end_date","requested_start","requested_end"].includes(key)) {
      return String(value).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
    }
    if (typeof value === "boolean") return value ? "是" : "否";
    if (key === "key") return state.callbacks.strategyLabel(value);
    if (key === "source_hash") return String(value).slice(0, 10);
    if (key === "universe" && value.count) return `${value.count.toLocaleString("zh-CN")} 个标的`;
    if (Array.isArray(value)) {
      if (!value.length) return "无";
      if (key === "universe") return value.map(state.callbacks.fmtAsset).join("、");
      if (key === "books") return value.map(book => `${state.callbacks.bookLabel(book.book_id)} ${+(book.weight * 100).toFixed(4)}%`).join("、");
      return value.map(item => compareValue(item, "")).join("、");
    }
    if (typeof value === "object") return Object.entries(value).map(([k,v]) =>
      (fieldLabels[k] || k) + " " + compareValue(v,k)).join(" · ");
    if (typeof value === "number") return value.toLocaleString("zh-CN", { maximumFractionDigits: 8 });
    return Object.hasOwn(fieldValues, value) ? fieldValues[value] : String(value);
  }

  function compareGroupFields(group, value) {
    const fields = {};
    for (const [key, item] of Object.entries(value || {})) {
      if ((group === "strategy" && key === "params") ||
          (group === "engine" && ["cost", "sdk_defaults", "assumptions"].includes(key))) {
        for (const [name, data] of Object.entries(item || {})) fields[key + "." + name] = data;
      } else fields[key] = item;
    }
    return fields;
  }

  function renderConfigurationComparison(runs) {
    if (!runs) return;
    const all = $("con-show-all").checked;
    const rows = [];
    const metadata = runs.map(run => state.callbacks.strategyParameters(run.strategy_name));
    for (const [group, title] of [["general","通用设置"], ["strategy","策略设置"], ["engine","引擎设置"]]) {
      const groups = runs.map(run => compareGroupFields(group, run.configuration[group]));
      const keys = new Set(groups.flatMap(item => Object.keys(item)));
      let count = 0;
      const content = [];
      for (const path of keys) {
        const key = path.split(".").pop();
        const values = groups.map(item => item[path]);
        const changed = new Set(values.map(value => JSON.stringify(value))).size > 1;
        if (changed) count++;
        if (!changed && !all) continue;
        const parameter = path.startsWith("params.");
        const label = parameter ? metadata.find(map => map[key])?.[key]?.label : fieldLabels[key];
        const formatted = values.map((value, i) => {
          const text = parameter ? state.callbacks.formatStrategyConfigParam(value, metadata[i][key]) : compareValue(value, key);
          if (changed && key === "universe" && value?.signature) {
            const groupIndex = values.findIndex(item => item?.signature === value.signature);
            return text + " · 范围 " + String.fromCharCode(65 + groupIndex);
          }
          return text;
        });
        content.push(`<tr${changed ? ' class="experiment-diff"' : ""}><th>${escapeHtml(label || key)}</th>${
          formatted.map(text => `<td>${escapeHtml(text)}</td>`).join("")}</tr>`);
      }
      rows.push(`<tr class="experiment-section"><th colspan="${runs.length + 1}">${title} · ${!keys.size ? "未记录" : count ? count + " 项不同" : "已记录项相同"}</th></tr>`, ...content);
    }
    $("con-settings-body").innerHTML = rows.join("");
  }

  function renderCompareChart(runs) {
    const host = $("con-compare-chart");
    host.hidden = false;
    state.compareChart?.remove();
    state.compareChart = null;
    host.replaceChildren();
    const lib = window.LightweightCharts;
    if (!lib?.createChart) { host.textContent = "曲线组件不可用，仍可查看指标和配置。"; return; }
    const chart = lib.createChart(host, {
      autoSize: true,
      ...state.callbacks.chartPalette?.(),
      layout: { ...state.callbacks.chartPalette?.().layout, background: { color: "transparent" } },
    });
    const legend = [];
    for (const [index, run] of runs.entries()) {
      const values = new Map();
      for (const point of run.equity_curve || []) {
        const date = String(point.trade_date || point.date || point.time || "").replace(/-/g, "");
        const value = Number(point.value ?? point.equity ?? point.equity_value);
        if (/^\d{8}$/.test(date) && Number.isFinite(value)) values.set(date, value);
      }
      const dates = [...values.keys()].sort();
      const initial = Number(run.metrics.start_value) || values.get(dates[0]);
      if (!dates.length || !initial) continue;
      const color = compareColors[index];
      const series = chart.addSeries(lib.LineSeries, {
        color, lineWidth: 2, priceLineVisible: false, title: String.fromCharCode(65 + index),
        priceFormat: { type: "price", precision: 3, minMove: 0.001 },
      });
      series.setData(dates.map(day => ({
        time: day.slice(0,4) + "-" + day.slice(4,6) + "-" + day.slice(6), value: values.get(day) / initial,
      })));
      legend.push(`<span style="color:${color}">${escapeHtml(compareRunName(run,index))}</span>`);
    }
    $("con-compare-legend").innerHTML = legend.join("");
    if (!legend.length) { chart.remove(); host.textContent = "没有可绘制的净值点"; return; }
    chart.timeScale().fitContent();
    state.compareChart = chart;
  }

  function renderCompareResult(result) {
    const runs = result.runs;
    state.comparisonRuns = runs;
    const columns = runs.map((run, i) => `<th style="color:${compareColors[i]}">${escapeHtml(compareRunName(run,i))}</th>`).join("");
    $("con-compare-head").innerHTML = `<tr><th>指标</th>${columns}</tr>`;
    $("con-settings-head").innerHTML = `<tr><th>配置项</th>${columns}</tr>`;
    const metrics = [
      ["cagr", "年化收益", true], ["total_return","总收益",true], ["max_drawdown","最大回撤",true],
      ["sharpe","夏普比率"], ["win_rate","胜率",true], ["trade_count","交易次数"], ["end_value","期末资产（元）"],
    ];
    $("con-compare-body").innerHTML = metrics.map(([key,title,percent]) => {
      const cells = runs.map(run => {
        const value = run.metrics[key] ?? run.extensions.raw_metrics[key];
        const text = !Number.isFinite(value) ? "—" : percent ? (value * 100).toFixed(2) + "%"
          : value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
        return `<td class="num">${text}</td>`;
      });
      return `<tr><th>${title}</th>${cells.join("")}</tr>`;
    }).join("");
    const general = runs.map(run => run.configuration.general);
    const notes = ["按各自初始资金折算净值"];
    if (new Set(general.map(item => item.start_date + "/" + item.end_date)).size > 1) notes.push("回测区间不同，收益不可直接横比");
    if (runs.some(run => !run.configuration.strategy.params || !run.configuration.engine)) notes.push("部分历史配置缺失，未用当前默认值补齐");
    setText("con-compare-summary", notes.join(" · "));
    $("con-compare-output").hidden = false;
    renderConfigurationComparison(runs);
    renderCompareChart(runs);
  }

  async function compareSelectedBacktests() {
    const ids = selectedBacktestIds();
    if (ids.length < 2 || ids.length > 5) throw new Error("请选择 2–5 条历史记录");
    clearError("con-compare-error");
    $("con-compare-summary").hidden = false;
    setText("con-compare-summary", "正在读取实验配置和净值…");
    try {
      const result = await state.api("/backtests/compare", { method: "POST", body: { backtest_ids: ids, compact: true } });
      if (ids.join(",") === state.compareSelection) renderCompareResult(result);
    } catch (error) {
      if (ids.join(",") !== state.compareSelection) return;
      $("con-compare-summary").hidden = true;
      throw error;
    }
  }

  async function inspectReplay() {
    const ids = selectedBacktestIds();
    if (ids.length !== 1) throw new Error("复现检查需要恰好选择 1 条历史运行记录");
    state.replayInspection = null;
    updateCompareControls();
    const result = await state.api(`/backtests/${encodeURIComponent(ids[0])}/replay`, {
      method: "POST", body: Object.assign({ check_only: true }, selectedReplayPermissions()),
    });
    if (ids.join(",") !== state.compareSelection) return;
    state.replayInspection = result;
    const detail = $("con-replay-detail");
    if (detail) {
      const required = result.required_permissions || [];
      const hints = [];
      if (required.includes("allow_data_change")) hints.push("数据发生变化，请确认是否使用当前数据");
      if (required.includes("allow_source_change")) hints.push("源码或引擎发生变化，请确认是否使用当前版本");
      detail.hidden = false;
      detail.innerHTML = `<p>${result.replayable ? "复现检查通过" : "当前条件无法复现"}。${hints.join("。")}</p>
        <details><summary>检查详情</summary><pre>${escapeHtml(JSON.stringify(result, null, 2))}</pre></details>`;
    }
    updateCompareControls();
  }

  async function executeReplay() {
    const ids = selectedBacktestIds();
    if (ids.length !== 1 || !state.replayInspection || state.replayInspection.source_backtest_id !== ids[0] || !state.replayInspection.replayable) {
      throw new Error("请先对当前运行执行复现检查；不可复现的旧记录不能绕过后端限制。");
    }
    if (typeof state.callbacks.runBacktestTask !== "function") throw new Error("回测任务界面尚未就绪，请刷新后重试。");
    const record = await state.callbacks.runBacktestTask(
      `/backtests/${encodeURIComponent(ids[0])}/replay`,
      Object.assign({ check_only: false }, selectedReplayPermissions()),
      { origin: "replay", label: "历史复现" },
    );
    showReplayLineage(record, ids[0]);
    if (state.callbacks.openBacktestRecord && record) await state.callbacks.openBacktestRecord(record);
  }

  function showReplayLineage(record, fallbackSourceId = "") {
    const detail = $("con-replay-detail");
    if (!detail) return;
    const snapshot = record && record.request_snapshot && typeof record.request_snapshot === "object"
      ? record.request_snapshot : {};
    const lineage = snapshot.lineage && typeof snapshot.lineage === "object" ? snapshot.lineage : null;
    if (!lineage) return;
    const sourceId = lineage.source_backtest_id || fallbackSourceId;
    detail.hidden = false;
    const mode = (lineage.mode || lineage.replay_mode) === "strict" ? "严格复现" : "复现";
    detail.textContent = `${mode} · 来源 ${sourceId.slice(0, 8)}`;
    detail.title = sourceId;
  }

  const maintenanceOptionKeys = {
    daily_update: ["date", "force", "skip_bars"],
    stock_history: ["start", "end", "codes", "limit", "workers", "only_missing", "overwrite", "rate"],
    stock_daily_basic_history: ["start", "end", "codes", "limit", "workers", "only_missing", "rate"],
    full_market: ["dataset", "start_date", "end_date", "skip_existing", "coverage_mode", "continue_on_error", "sleep_seconds"],
    ensure_scope: [],
  };

  function maintenanceKind(workflow) {
    if (workflow === "daily_update") return "daily";
    if (["stock_history", "stock_daily_basic_history", "full_market"].includes(workflow)) return "full_history";
    if (workflow === "ensure_scope") return "ensure_scope";
    throw new Error("请选择有效的数据维护工作流");
  }

  function maintenanceRequest() {
    const workflow = String(($("con-maintenance-workflow") || {}).value || "");
    let options;
    try { options = JSON.parse(String(($("con-maintenance-options") || {}).value || "{}")); }
    catch (error) { throw new Error(`工作流选项不是有效 JSON：${error.message}`); }
    if (!options || typeof options !== "object" || Array.isArray(options)) throw new Error("工作流选项必须是 JSON 对象");
    const extra = Object.keys(options).filter((key) => !(maintenanceOptionKeys[workflow] || []).includes(key));
    if (extra.length) throw new Error(`当前工作流不接受这些选项：${extra.join("、")}`);
    const body = { kind: maintenanceKind(workflow), workflow, options };
    if (workflow === "ensure_scope") {
      if (!state.callbacks.buildMaintenanceScope) throw new Error("指定区间范围暂不可用");
      body.scope = state.callbacks.buildMaintenanceScope();
    }
    return body;
  }

  function renderMaintenanceResult(result) {
    const output = $("con-maintenance-result");
    if (output) { output.hidden = false; output.textContent = JSON.stringify(result, null, 2); }
    setText("con-maintenance-status", result && result.status === "partial"
      ? `部分失败 · 完成 ${(result.counts || {}).completed ?? "未知"} · 错误 ${(result.errors || []).length}`
      : result && result.status === "failed" ? "维护失败；详细安全错误见下方" : `维护完成 · ${result && result.status || "状态未知"}`);
  }

  async function refreshMaintenanceOnce() {
    if (!state.maintenance) throw new Error("没有当前数据维护任务");
    const task = await state.api(`/tasks/${encodeURIComponent(state.maintenance.taskId)}`);
    const progress = task && task.progress || {};
    const bar = $("con-maintenance-progress-bar");
    if (bar) {
      const done = Number(progress.done), total = Number(progress.total);
      bar.style.width = Number.isFinite(total) && total > 0 ? `${Math.max(0, Math.min(100, done / total * 100))}%` : "0%";
    }
    const line = $("con-maintenance-progress");
    if (line) line.hidden = false;
    setText("con-maintenance-progress-text", `${task.status || "unknown"}${progress.message ? ` · ${progress.message}` : ""}`);
    if (["succeeded", "failed", "interrupted"].includes(task.status)) {
      if (line) line.hidden = true;
      const result = await state.api(`/data/maintenance/runs/${encodeURIComponent(state.maintenance.maintenanceId)}`);
      renderMaintenanceResult(result);
      if (["success", "partial"].includes(result.status) && state.callbacks.refreshData) await state.callbacks.refreshData();
      return { terminal: true, task, result };
    }
    setText("con-maintenance-status", `维护任务 ${state.maintenance.taskId} · ${task.status || "unknown"}`);
    return { terminal: false, task };
  }

  function scheduleMaintenancePoll() {
    if (state.maintenanceTimer) window.clearTimeout(state.maintenanceTimer);
    state.maintenanceTimer = window.setTimeout(async () => {
      try {
        const result = await refreshMaintenanceOnce();
        if (!result.terminal && state.route === "data") scheduleMaintenancePoll();
      } catch (error) {
        showError("con-maintenance-error", error);
      }
    }, 1500);
  }

  async function loadRecentMaintenanceTask() {
    const data = await state.api("/tasks?kind=data_update&limit=10");
    const tasks = Array.isArray(data && data.tasks) ? data.tasks : [];
    const recent = tasks.find((task) => task && task.legacy_ref && task.legacy_ref.kind === "data_update" && task.legacy_ref.id);
    if (!recent) { setText("con-maintenance-status", "没有历史维护任务。"); return; }
    state.maintenance = { taskId: recent.task_id, maintenanceId: recent.legacy_ref.id };
    const refresh = $("con-maintenance-refresh");
    if (refresh) refresh.disabled = false;
    setText("con-maintenance-status", `最近任务 ${recent.task_id} · ${recent.status || "状态未知"}；可刷新查看结果。`);
    if (["queued", "running"].includes(recent.status)) scheduleMaintenancePoll();
  }

  async function submitMaintenance() {
    clearError("con-maintenance-error");
    const accepted = await state.api("/data/maintenance/jobs", { method: "POST", body: maintenanceRequest() });
    if (!accepted || !accepted.task_id || !accepted.maintenance_id) throw new Error("维护接口没有返回任务引用");
    state.maintenance = { taskId: accepted.task_id, maintenanceId: accepted.maintenance_id };
    const refresh = $("con-maintenance-refresh");
    if (refresh) refresh.disabled = false;
    setText("con-maintenance-status", `任务 ${accepted.task_id} 已排队。`);
    const progress = $("con-maintenance-progress");
    if (progress) progress.hidden = false;
    scheduleMaintenancePoll();
  }

  function syncMaintenanceWorkflow() {
    const workflow = String(($("con-maintenance-workflow") || {}).value || "");
    const badge = $("con-maintenance-kind");
    if (badge) badge.textContent = maintenanceKind(workflow);
    const textarea = $("con-maintenance-options");
    const latestNode = $("screen-latest-date");
    const latest = String(latestNode && latestNode.dataset ? latestNode.dataset.date || "" : "").replace(/-/g, "");
    const example = {
      daily_update: '{"force": false, "skip_bars": false}',
      stock_history: JSON.stringify({ start: "20200101", end: latest, codes: ["000001.SZ"] }, null, 2),
      stock_daily_basic_history: JSON.stringify({ start: "20200101", end: latest, codes: ["000001.SZ"] }, null, 2),
      full_market: JSON.stringify({ dataset: "daily", start_date: "20200101", end_date: latest }, null, 2),
      ensure_scope: "{}",
    }[workflow] || "{}";
    if (textarea) {
      const current = String(textarea.value || "").trim();
      const priorExample = textarea.dataset ? textarea.dataset.generatedExample : "";
      if (!current || current === "{}" || priorExample && current === priorExample) textarea.value = example;
      if (textarea.dataset) textarea.dataset.generatedExample = example;
      textarea.placeholder = example;
    }
  }

  function routeChanged(route) {
    state.route = route;
    if (route === "screen") return Promise.all([loadScreenPlans(), loadScreenHistory()]);
    if (route === "data" && !state.maintenance) return loadRecentMaintenanceTask();
    if (route === "data" && state.maintenance) scheduleMaintenancePoll();
    return Promise.resolve();
  }

  function historyChanged() { updateCompareControls(); }

  function mount(options) {
    if (state.mounted || !options || typeof options.api !== "function") return;
    state.api = options.api;
    state.callbacks = options;
    state.mounted = true;
    const screenTabs = $("screen-tabs");
    if (screenTabs && screenTabs.dataset.consolidationBound !== "1") {
      screenTabs.dataset.consolidationBound = "1";
      screenTabs.addEventListener("click", (event) => {
        const tab = event.target.closest("[data-screen-tab]");
        if (tab) selectScreenTab(tab.dataset.screenTab);
      });
      screenTabs.addEventListener("keydown", (event) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        const tabs = Array.from(screenTabs.querySelectorAll("[data-screen-tab]"));
        const index = tabs.indexOf(event.target.closest("[data-screen-tab]"));
        if (index < 0) return;
        event.preventDefault();
        const next = tabs[(index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
        selectScreenTab(next.dataset.screenTab);
        next.focus();
      });
    }
    bind("con-screen-plan-refresh", "click", async () => {
      await loadScreenPlans();
      setText("con-screen-plan-status", "表达式方案已刷新。");
    }, "con-screen-plan-error");
    bind("con-screen-plan", "change", loadScreenPlanVersions, "con-screen-plan-error");
    bind("con-screen-plan-save", "click", saveScreenPlan, "con-screen-plan-error");
    bind("con-screen-plan-load", "click", loadScreenPlan, "con-screen-plan-error");
    bind("con-screen-plan-run", "click", runScreenPlan, "con-screen-plan-error");
    bind("con-screen-plan-send-backtest", "click", sendScreenResult, "con-screen-plan-error");
    bind("con-screen-history-refresh", "click", loadScreenHistory, "con-screen-plan-error");
    bind("con-maintenance-workflow", "change", syncMaintenanceWorkflow, "con-maintenance-error");
    bind("con-maintenance-submit", "click", submitMaintenance, "con-maintenance-error");
    bind("con-maintenance-refresh", "click", refreshMaintenanceOnce, "con-maintenance-error");
    bind("con-compare-run", "click", compareSelectedBacktests, "con-compare-error");
    bind("con-select-history", "click", () => window.showBacktestTab("history"), "con-compare-error");
    bind("con-show-all", "change", () => renderConfigurationComparison(state.comparisonRuns), "con-compare-error");
    bind("con-replay-check", "click", inspectReplay, "con-compare-error");
    bind("con-replay-run", "click", executeReplay, "con-compare-error");
    bind("con-replay-data-change", "change", () => selectedBacktestIds().length === 1 ? inspectReplay() : null, "con-compare-error");
    bind("con-replay-source-change", "change", () => selectedBacktestIds().length === 1 ? inspectReplay() : null, "con-compare-error");
    bind("con-screen-history-body", "click", screenHistoryClick, "con-screen-plan-error");
    const historyBody = $("history-body");
    if (historyBody && historyBody.dataset.consolidationBound !== "1") {
      historyBody.dataset.consolidationBound = "1";
      historyBody.addEventListener("change", (event) => {
        if (event.target.matches(".history-compare-check")) updateCompareControls();
      });
    }
    updateCompareControls();
    syncMaintenanceWorkflow();
  }

  window.QBWConsolidation = {
    themeChanged: () => state.compareChart?.applyOptions(state.callbacks.chartPalette()),
    mount,
    routeChanged,
    historyChanged,
    replayCompleted: (record) => showReplayLineage(record),
    screenCompleted: () => loadScreenHistory().catch((error) => showError("con-screen-plan-error", error)),
  };
})();
