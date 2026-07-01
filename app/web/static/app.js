const STRATEGIES = [
  { value: "buy-and-hold", label: "Buy and hold" },
  { value: "ma5-cross", label: "MA5 cross" },
];

const DATE_PATTERN = /^(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$/;
const MAX_CHART_POINTS = 500;
const HISTORY_LIMIT_TEXT = "仅显示最近 50 条";

const STATE = {
  history: [],
  selectedBacktestId: null,
  selectedRecord: null,
  loading: false,
  running: false,
  screenerRunning: false,
  portfolioRunning: false,
  error: null,
  historyLimit: 50,
  requestTimeoutMs: 30000,
};

const dom = {};

document.addEventListener("DOMContentLoaded", () => {
  bindDom();
  populateStrategies();
  bindEvents();
  loadHistory({ autoSelectLatest: true });
});

function bindDom() {
  dom.form = document.getElementById("strategy-form");
  dom.strategyName = document.getElementById("strategy-name");
  dom.assetInput = document.getElementById("asset-input");
  dom.startDate = document.getElementById("start-date");
  dom.endDate = document.getElementById("end-date");
  dom.runButton = document.getElementById("run-button");
  dom.portfolioForm = document.getElementById("portfolio-form");
  dom.portfolioUniverse = document.getElementById("portfolio-universe");
  dom.portfolioStartDate = document.getElementById("portfolio-start-date");
  dom.portfolioEndDate = document.getElementById("portfolio-end-date");
  dom.portfolioMaxPositions = document.getElementById("portfolio-max-positions");
  dom.portfolioMaxWeight = document.getElementById("portfolio-max-weight");
  dom.portfolioCashReserve = document.getElementById("portfolio-cash-reserve");
  dom.portfolioRunButton = document.getElementById("portfolio-run-button");
  dom.screenerForm = document.getElementById("screener-form");
  dom.screenerDate = document.getElementById("screener-date");
  dom.screenerUniverse = document.getElementById("screener-universe");
  dom.screenerTemplate = document.getElementById("screener-template");
  dom.screenerSortField = document.getElementById("screener-sort-field");
  dom.screenerLimit = document.getElementById("screener-limit");
  dom.screenerRunButton = document.getElementById("screener-run-button");
  dom.screenerSummary = document.getElementById("screener-summary");
  dom.screenerWarnings = document.getElementById("screener-warnings");
  dom.screenerBody = document.querySelector("#screener-table tbody");
  dom.refreshHistory = document.getElementById("refresh-history");
  dom.toggleHistory = document.getElementById("toggle-history");
  dom.historyPanel = document.getElementById("history-panel");
  dom.historyList = document.getElementById("history-list");
  dom.historyLoading = document.getElementById("history-loading");
  dom.historyLimitNote = document.getElementById("history-limit-note");
  dom.message = document.getElementById("message");
  dom.resultPanel = document.getElementById("result-panel");
  dom.selectedBacktestId = document.getElementById("selected-backtest-id");
  dom.metricsGrid = document.getElementById("metrics-grid");
  dom.metricTotalReturn = document.getElementById("metric-total-return");
  dom.metricMaxDrawdown = document.getElementById("metric-max-drawdown");
  dom.metricStartValue = document.getElementById("metric-start-value");
  dom.metricEndValue = document.getElementById("metric-end-value");
  dom.chartNote = document.getElementById("chart-note");
  dom.equityChart = document.getElementById("equity-chart");
  dom.tradesNote = document.getElementById("trades-note");
  dom.tradesBody = document.querySelector("#trades-table tbody");
  dom.positionsNote = document.getElementById("positions-note");
  dom.positionsBody = document.querySelector("#positions-table tbody");
  dom.dailySelectionsNote = document.getElementById("daily-selections-note");
  dom.dailySelectionsBody = document.querySelector("#daily-selections-table tbody");
  dom.diagnostics = document.getElementById("diagnostics");
}

function populateStrategies() {
  dom.strategyName.innerHTML = STRATEGIES.map(
    (item) => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`,
  ).join("");
}

function bindEvents() {
  dom.form.addEventListener("submit", (event) => {
    event.preventDefault();
    runStrategy();
  });

  dom.portfolioForm.addEventListener("submit", (event) => {
    event.preventDefault();
    runPortfolioBacktest();
  });

  dom.screenerForm.addEventListener("submit", (event) => {
    event.preventDefault();
    runScreener();
  });

  dom.refreshHistory.addEventListener("click", () => {
    STATE.selectedBacktestId = null;
    STATE.selectedRecord = null;
    clearResult();
    loadHistory({ autoSelectLatest: false });
  });

  dom.toggleHistory.addEventListener("click", () => {
    dom.historyPanel.classList.toggle("is-expanded");
    dom.toggleHistory.textContent = dom.historyPanel.classList.contains("is-expanded")
      ? "收起"
      : "展开";
  });
}

async function loadHistory(options = {}) {
  STATE.loading = true;
  renderLoading();
  try {
    const history = await requestJson("/backtests");
    STATE.history = Array.isArray(history) ? history : [];
    renderHistory();
    if (options.autoSelectLatest && STATE.history.length > 0) {
      const latest = STATE.history[0];
      if (latest.status === "running") {
        STATE.selectedBacktestId = latest.backtest_id;
        renderRunningDetail(latest.backtest_id);
      } else {
        await loadBacktest(latest.backtest_id);
      }
    }
  } catch (error) {
    renderError(error.message || "无法加载历史回测。");
  } finally {
    STATE.loading = false;
    renderLoading();
  }
}

async function runStrategy() {
  if (STATE.running) {
    return;
  }

  let payload;
  try {
    payload = buildStrategyRequest();
  } catch (error) {
    renderError(error.message);
    return;
  }

  STATE.running = true;
  renderRunningState();
  clearMessage();

  try {
    const response = await requestJson("/strategy/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      timeoutMs: STATE.requestTimeoutMs,
    });
    const record = {
      backtest_id: response.backtest_id,
      status: "success",
      result: response,
      error: null,
    };
    STATE.selectedBacktestId = response.backtest_id;
    STATE.selectedRecord = record;
    renderResult(record);
    await loadHistory({ autoSelectLatest: false });
  } catch (error) {
    renderError(error.message, error.backtestId);
    await loadHistory({ autoSelectLatest: false });
  } finally {
    STATE.running = false;
    renderRunningState();
  }
}

async function runScreener() {
  if (STATE.screenerRunning) {
    return;
  }

  let payload;
  try {
    payload = buildScreenerRequest();
  } catch (error) {
    renderError(error.message);
    return;
  }

  STATE.screenerRunning = true;
  renderScreenerRunningState();
  clearMessage();

  try {
    const response = await requestJson("/screener/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      timeoutMs: STATE.requestTimeoutMs,
    });
    renderScreenerResult(response);
  } catch (error) {
    renderError(error.message);
  } finally {
    STATE.screenerRunning = false;
    renderScreenerRunningState();
  }
}

async function runPortfolioBacktest() {
  if (STATE.portfolioRunning) {
    return;
  }

  let payload;
  try {
    payload = buildPortfolioBacktestRequest();
  } catch (error) {
    renderError(error.message);
    return;
  }

  STATE.portfolioRunning = true;
  renderPortfolioRunningState();
  clearMessage();

  try {
    const response = await requestJson("/portfolio-backtest/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      timeoutMs: STATE.requestTimeoutMs,
    });
    const record = {
      backtest_id: response.backtest_id,
      status: "success",
      result: response,
      error: null,
    };
    STATE.selectedBacktestId = response.backtest_id;
    STATE.selectedRecord = record;
    renderResult(record);
    await loadHistory({ autoSelectLatest: false });
  } catch (error) {
    renderError(error.message, error.backtestId);
    await loadHistory({ autoSelectLatest: false });
  } finally {
    STATE.portfolioRunning = false;
    renderPortfolioRunningState();
  }
}

async function loadBacktest(backtestId) {
  STATE.loading = true;
  renderLoading();
  try {
    const record = await requestJson(`/backtests/${encodeURIComponent(backtestId)}`);
    if (!record || !record.status) {
      renderError("回测记录数据不完整。");
      return;
    }
    STATE.selectedBacktestId = record.backtest_id;
    STATE.selectedRecord = record;
    if (record.status === "running") {
      renderRunningDetail(record.backtest_id);
    } else if (record.status === "success") {
      renderResult(record);
    } else if (record.status === "failed") {
      renderFailure(record);
    } else {
      renderError("回测记录数据不完整。");
    }
    renderHistory();
  } catch (error) {
    renderError(error.message || "回测记录不存在或已被删除。", error.backtestId);
  } finally {
    STATE.loading = false;
    renderLoading();
  }
}

function buildStrategyRequest() {
  const assetText = dom.assetInput.value.trim();
  const startDate = dom.startDate.value.trim();
  const endDate = dom.endDate.value.trim();
  if (!DATE_PATTERN.test(startDate) || !DATE_PATTERN.test(endDate)) {
    throw new Error("日期格式应为 YYYYMMDD，例如 20260131");
  }
  const code = normalizeStockCode(assetText);
  return {
    strategy_name: dom.strategyName.value,
    scope: {
      assets: [{ asset_type: "stock", code }],
      start_date: startDate,
      end_date: endDate,
      frequency: "daily",
      adjust: "none",
    },
  };
}

function buildScreenerRequest() {
  const tradeDate = dom.screenerDate.value.trim();
  if (!DATE_PATTERN.test(tradeDate)) {
    throw new Error("选股日期格式应为 YYYYMMDD，例如 20260131");
  }
  const codes = dom.screenerUniverse.value
    .split(/[\s,，;；]+/)
    .map((item) => item.trim())
    .filter(Boolean)
    .map(normalizeStockCode);
  if (!codes.length) {
    throw new Error("股票池至少需要 1 个股票代码");
  }
  const limit = Number.parseInt(dom.screenerLimit.value.trim(), 10);
  if (!Number.isInteger(limit) || limit < 1 || limit > 500) {
    throw new Error("结果数量应为 1 到 500 的整数");
  }
  const template = buildScreenerTemplate(dom.screenerTemplate.value);
  return {
    trade_date: tradeDate,
    universe: { type: "manual", codes },
    indicators: template.indicators,
    filters: template.filters,
    sort: [{ field: dom.screenerSortField.value, direction: "desc" }],
    limit,
  };
}

function buildPortfolioBacktestRequest() {
  const startDate = dom.portfolioStartDate.value.trim();
  const endDate = dom.portfolioEndDate.value.trim();
  if (!DATE_PATTERN.test(startDate) || !DATE_PATTERN.test(endDate)) {
    throw new Error("组合回测日期格式应为 YYYYMMDD，例如 20260131");
  }
  const codes = parseCodeList(dom.portfolioUniverse.value);
  const maxPositions = parseIntegerInput(dom.portfolioMaxPositions.value, "最大持仓", 1, 500);
  const maxWeight = parseFloatInput(dom.portfolioMaxWeight.value, "单股上限", 0.0001, 1);
  const cashReserve = parseFloatInput(dom.portfolioCashReserve.value, "现金保留", 0, 0.9999);
  return {
    strategy_name: "portfolio-screener",
    scope: {
      assets: codes.map((code) => ({ asset_type: "stock", code })),
      start_date: startDate,
      end_date: endDate,
      frequency: "daily",
      adjust: "none",
    },
    universe: { type: "manual", codes },
    indicators: [],
    screening_rules: [{ field: "close", operator: ">", value: 0 }],
    ranking_rules: [{ field: "amount", direction: "desc" }],
    position_limits: {
      max_positions: maxPositions,
      max_weight_per_asset: maxWeight,
      cash_reserve: cashReserve,
    },
  };
}

function buildScreenerTemplate(value) {
  if (value === "ma2-gt-ma3") {
    return {
      indicators: [{ id: "ma", params: { windows: [2, 3] } }],
      filters: [{ field: "ma2", operator: ">", field_ref: "ma3" }],
    };
  }
  throw new Error("未知选股条件模板");
}

function parseCodeList(value) {
  const codes = value
    .split(/[\s,，;；]+/)
    .map((item) => item.trim())
    .filter(Boolean)
    .map(normalizeStockCode);
  if (!codes.length) {
    throw new Error("股票池至少需要 1 个股票代码");
  }
  return codes;
}

function parseIntegerInput(value, label, min, max) {
  const result = Number.parseInt(value.trim(), 10);
  if (!Number.isInteger(result) || result < min || result > max) {
    throw new Error(`${label}应为 ${min} 到 ${max} 的整数`);
  }
  return result;
}

function parseFloatInput(value, label, min, max) {
  const result = Number.parseFloat(value.trim());
  if (!Number.isFinite(result) || result < min || result > max) {
    throw new Error(`${label}应为 ${min} 到 ${max} 的数字`);
  }
  return result;
}

function normalizeStockCode(value) {
  const text = value.trim().toUpperCase();
  const match = text.match(/^(\d{6})(\.(SZ|SH))?$/);
  if (!match) {
    throw new Error("股票代码格式应为 002074 或 002074.SZ");
  }
  const code = match[1];
  if (match[2]) {
    return `${code}${match[2]}`;
  }
  if (["0", "2", "3"].includes(code[0])) {
    return `${code}.SZ`;
  }
  if (["6", "9"].includes(code[0])) {
    return `${code}.SH`;
  }
  throw new Error("股票代码格式应为 002074 或 002074.SZ");
}

async function requestJson(url, options = {}) {
  const timeoutMs = options.timeoutMs;
  const controller = timeoutMs ? new AbortController() : null;
  const timeoutId = controller
    ? window.setTimeout(() => controller.abort(), timeoutMs)
    : null;
  try {
    const response = await fetch(url, {
      ...options,
      signal: controller ? controller.signal : options.signal,
    });
    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (error) {
        throw new Error(
          `后端返回了无法解析的数据。HTTP ${response.status}: ${text.slice(0, 300)}`,
        );
      }
    }
    if (!response.ok) {
      const parsed = parseErrorResponse(response.status, data);
      const error = new Error(parsed.message);
      error.backtestId = parsed.backtestId;
      throw error;
    }
    return data;
  } catch (error) {
    if (error.name === "AbortError") {
      throw new Error("请求已超过 30 秒，回测可能仍在运行，请稍后刷新历史。");
    }
    if (error instanceof TypeError) {
      throw new Error("无法连接后端，请确认 FastAPI 服务正在运行。");
    }
    throw error;
  } finally {
    if (timeoutId) {
      window.clearTimeout(timeoutId);
    }
  }
}

function parseErrorResponse(status, data) {
  if (status === 422) {
    const detail = data && data.detail;
    if (Array.isArray(detail)) {
      return {
        message: detail.map(formatValidationError).join("；"),
        backtestId: null,
      };
    }
    return {
      message: typeof detail === "string" ? detail : "请求参数未通过后端校验。",
      backtestId: null,
    };
  }
  if (status === 404) {
    return {
      message: data && data.detail ? data.detail : "回测记录不存在或已被删除。",
      backtestId: null,
    };
  }
  return {
    message: data && data.detail ? data.detail : `请求失败，HTTP ${status}`,
    backtestId: data && typeof data.backtest_id === "string" ? data.backtest_id : null,
  };
}

function formatValidationError(item) {
  const loc = Array.isArray(item.loc) && item.loc.length > 0 ? item.loc[item.loc.length - 1] : "";
  return loc ? `${loc}: ${item.msg}` : item.msg;
}

function renderHistory() {
  const visible = STATE.history.slice(0, STATE.historyLimit);
  dom.historyLimitNote.hidden = STATE.history.length <= STATE.historyLimit;
  dom.historyLimitNote.textContent = HISTORY_LIMIT_TEXT;
  if (visible.length === 0) {
    dom.historyList.innerHTML = '<div class="panel-note">暂无回测记录，先运行一次策略。</div>';
    return;
  }
  dom.historyList.innerHTML = visible.map((item) => {
    const selected = item.backtest_id === STATE.selectedBacktestId ? " is-selected" : "";
    return `
      <button class="history-item${selected}" type="button" data-backtest-id="${escapeHtml(item.backtest_id)}">
        <strong>${escapeHtml(item.strategy_name || "unknown")}</strong>
        <span class="status-${escapeHtml(item.status || "running")}">${escapeHtml(item.status || "running")}</span>
        <span>${formatPercent(item.total_return)} / ${formatPercent(item.max_drawdown)}</span>
        <span class="mono">${escapeHtml(item.created_at || "")}</span>
      </button>
    `;
  }).join("");
  dom.historyList.querySelectorAll("[data-backtest-id]").forEach((button) => {
    button.addEventListener("click", () => loadBacktest(button.dataset.backtestId));
  });
}

function renderScreenerResult(result) {
  const rows = Array.isArray(result.results) ? result.results : [];
  dom.screenerSummary.textContent = `${result.trade_date || ""} 候选 ${result.candidate_count || 0} / 股票池 ${result.universe_count || 0}`;
  if (!rows.length) {
    dom.screenerBody.innerHTML = "";
    renderScreenerWarnings(result.warnings || []);
    return;
  }
  dom.screenerBody.innerHTML = rows.map((item) => {
    const fields = item.fields || {};
    const code = item.asset && item.asset.code ? item.asset.code : "";
    return `
      <tr>
        <td>${formatNumber(item.rank, 0)}</td>
        <td><button class="stock-link" type="button" data-screener-code="${escapeHtml(code)}">${escapeHtml(code)}</button></td>
        <td>${formatNumber(fields.close)}</td>
        <td>${formatNumber(fields.amount)}</td>
        <td>${formatNumber(fields.ma2)}</td>
        <td>${formatNumber(fields.ma3)}</td>
      </tr>
    `;
  }).join("");
  dom.screenerBody.querySelectorAll("[data-screener-code]").forEach((button) => {
    button.addEventListener("click", () => {
      dom.assetInput.value = button.dataset.screenerCode || "";
      renderInfo(`已选择 ${button.dataset.screenerCode || ""}，后续图表页将从这里打开`);
    });
  });
  renderScreenerWarnings(result.warnings || []);
}

function renderScreenerWarnings(warnings) {
  if (!Array.isArray(warnings) || warnings.length === 0) {
    dom.screenerWarnings.hidden = true;
    dom.screenerWarnings.innerHTML = "";
    return;
  }
  dom.screenerWarnings.hidden = false;
  dom.screenerWarnings.innerHTML = warnings
    .map((warning) => `<div>${escapeHtml(warning)}</div>`)
    .join("");
}

function renderResult(recordOrResponse) {
  const result = recordOrResponse.result || recordOrResponse;
  if (!result || !result.metrics) {
    renderError("回测记录数据不完整。");
    return;
  }
  clearMessage();
  dom.selectedBacktestId.textContent = recordOrResponse.backtest_id || result.backtest_id || "未记录";
  dom.metricTotalReturn.textContent = formatPercent(result.metrics.total_return);
  dom.metricMaxDrawdown.textContent = formatPercent(result.metrics.max_drawdown);
  dom.metricStartValue.textContent = formatNumber(result.metrics.start_value);
  dom.metricEndValue.textContent = formatNumber(result.metrics.end_value);
  renderChart(Array.isArray(result.equity_curve) ? result.equity_curve : []);
  renderTrades(Array.isArray(result.trades) ? result.trades : []);
  renderPortfolioDetails(result);
  renderDiagnostics(result.payload || {}, result.warnings || []);
}

function renderFailure(record) {
  const error = record.error || {};
  dom.selectedBacktestId.textContent = record.backtest_id || "失败记录";
  resetMetrics();
  renderChart([]);
  renderTrades([]);
  renderPortfolioDetails({});
  renderError(error.message || "回测失败。", record.backtest_id);
  dom.diagnostics.innerHTML = `
    <div>错误类型：${escapeHtml(error.type || "Error")}</div>
    <div>错误消息：${escapeHtml(error.message || "")}</div>
    <details>
      <summary>traceback</summary>
      <pre>${escapeHtml(error.traceback || "")}</pre>
    </details>
  `;
}

function renderRunningDetail(backtestId) {
  STATE.selectedBacktestId = backtestId;
  dom.selectedBacktestId.textContent = backtestId || "running";
  resetMetrics();
  renderChart([]);
  renderTrades([]);
  renderPortfolioDetails({});
  renderInfo("回测运行中，暂无结果");
  dom.diagnostics.textContent = "回测运行中，暂无结果";
}

function renderChart(equityCurve) {
  dom.equityChart.innerHTML = "";
  dom.chartNote.textContent = "";
  if (!equityCurve.length) {
    dom.chartNote.textContent = "暂无净值曲线数据。";
    return;
  }
  const sampled = downsampleCurve(equityCurve, MAX_CHART_POINTS);
  if (sampled.length < equityCurve.length) {
    dom.chartNote.textContent = "净值曲线已降采样显示";
  }
  const values = sampled.map((point) => Number(point.value)).filter((value) => Number.isFinite(value));
  if (!values.length) {
    dom.chartNote.textContent = "暂无净值曲线数据。";
    return;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = max - min || 1;
  const width = 800;
  const height = 260;
  const points = sampled.map((point, index) => {
    const value = Number(point.value);
    const x = sampled.length === 1 ? 0 : (index / (sampled.length - 1)) * width;
    const y = height - ((value - min) / spread) * (height - 24) - 12;
    return `${index === 0 ? "M" : "L"} ${x.toFixed(2)} ${y.toFixed(2)}`;
  }).join(" ");
  dom.equityChart.innerHTML = `
    <path d="${points}" fill="none" stroke="#C7A64B" stroke-width="3" stroke-linejoin="round" />
  `;
}

function downsampleCurve(equityCurve, maxPoints) {
  if (equityCurve.length <= maxPoints) {
    return equityCurve;
  }
  const result = [equityCurve[0]];
  const step = (equityCurve.length - 2) / (maxPoints - 2);
  for (let index = 1; index < maxPoints - 1; index += 1) {
    result.push(equityCurve[Math.round(index * step)]);
  }
  result.push(equityCurve[equityCurve.length - 1]);
  return result;
}

function renderTrades(trades) {
  if (!trades.length) {
    dom.tradesNote.textContent = "本次回测没有产生交易。";
    dom.tradesBody.innerHTML = "";
    return;
  }
  dom.tradesNote.textContent = `${trades.length} 条交易`;
  dom.tradesBody.innerHTML = trades.map((trade) => `
    <tr>
      <td>${escapeHtml(trade.trade_date || "")}</td>
      <td>${escapeHtml(formatAsset(trade.asset))}</td>
      <td>${escapeHtml(trade.side || "")}</td>
      <td>${formatNumber(trade.price)}</td>
      <td>${formatNumber(trade.quantity, 6)}</td>
      <td>${formatNumber(trade.amount)}</td>
    </tr>
  `).join("");
}

function renderPortfolioDetails(result) {
  renderPositions(Array.isArray(result.positions) ? result.positions : []);
  renderDailySelections(Array.isArray(result.daily_selections) ? result.daily_selections : []);
}

function renderPositions(snapshots) {
  if (!snapshots.length) {
    dom.positionsNote.textContent = "暂无持仓快照";
    dom.positionsBody.innerHTML = "";
    return;
  }
  const latest = snapshots[snapshots.length - 1];
  const positions = Array.isArray(latest.positions) ? latest.positions : [];
  dom.positionsNote.textContent = `${latest.trade_date || ""} 持仓 ${positions.length} 只，总资产 ${formatNumber(latest.total_value)}`;
  dom.positionsBody.innerHTML = positions.map((item) => `
    <tr>
      <td>${escapeHtml(latest.trade_date || "")}</td>
      <td>${escapeHtml(formatAsset(item.asset))}</td>
      <td>${formatNumber(item.quantity, 6)}</td>
      <td>${formatNumber(item.close_price)}</td>
      <td>${formatNumber(item.market_value)}</td>
      <td>${formatPercent(item.weight)}</td>
    </tr>
  `).join("");
}

function renderDailySelections(dailySelections) {
  if (!dailySelections.length) {
    dom.dailySelectionsNote.textContent = "暂无选股记录";
    dom.dailySelectionsBody.innerHTML = "";
    return;
  }
  const rows = dailySelections.flatMap((day) => {
    const candidates = Array.isArray(day.candidates) ? day.candidates : [];
    return candidates.map((candidate) => ({ tradeDate: day.trade_date, candidate }));
  });
  dom.dailySelectionsNote.textContent = `${dailySelections.length} 个交易日，${rows.length} 条候选`;
  dom.dailySelectionsBody.innerHTML = rows.map(({ tradeDate, candidate }) => {
    const fields = candidate.fields || {};
    return `
      <tr>
        <td>${escapeHtml(tradeDate || "")}</td>
        <td>${formatNumber(candidate.rank, 0)}</td>
        <td>${escapeHtml(formatAsset(candidate.asset))}</td>
        <td>${formatNumber(fields.close)}</td>
        <td>${formatNumber(fields.amount)}</td>
      </tr>
    `;
  }).join("");
}

function renderDiagnostics(payload, warnings = []) {
  const diagnostics = {
    warnings: [...(payload.warnings || []), ...warnings],
    ignored_signals: payload.ignored_signals || [],
  };
  if (!diagnostics.warnings.length && !diagnostics.ignored_signals.length) {
    dom.diagnostics.textContent = "暂无诊断信息。";
    return;
  }
  dom.diagnostics.textContent = JSON.stringify(diagnostics, null, 2);
}

function renderError(message, backtestId) {
  STATE.error = message;
  dom.message.hidden = false;
  dom.message.className = "message message-error";
  const hint = backtestId ? ` 可在历史记录中查看：${backtestId}` : "";
  dom.message.textContent = `${message}${hint}`;
}

function renderInfo(message) {
  dom.message.hidden = false;
  dom.message.className = "message message-info";
  dom.message.textContent = message;
}

function clearMessage() {
  STATE.error = null;
  dom.message.hidden = true;
  dom.message.textContent = "";
}

function clearResult() {
  dom.selectedBacktestId.textContent = "未选择回测";
  resetMetrics();
  renderChart([]);
  renderTrades([]);
  renderPortfolioDetails({});
  dom.diagnostics.textContent = "暂无诊断信息。";
}

function resetMetrics() {
  dom.metricTotalReturn.textContent = "--";
  dom.metricMaxDrawdown.textContent = "--";
  dom.metricStartValue.textContent = "--";
  dom.metricEndValue.textContent = "--";
}

function renderLoading() {
  dom.historyLoading.hidden = !STATE.loading;
}

function renderRunningState() {
  dom.runButton.disabled = STATE.running;
  dom.runButton.classList.toggle("is-running", STATE.running);
  dom.runButton.textContent = STATE.running ? "回测运行中..." : "运行回测";
}

function renderScreenerRunningState() {
  dom.screenerRunButton.disabled = STATE.screenerRunning;
  dom.screenerRunButton.classList.toggle("is-running", STATE.screenerRunning);
  dom.screenerRunButton.textContent = STATE.screenerRunning ? "选股运行中..." : "运行选股";
}

function renderPortfolioRunningState() {
  dom.portfolioRunButton.disabled = STATE.portfolioRunning;
  dom.portfolioRunButton.classList.toggle("is-running", STATE.portfolioRunning);
  dom.portfolioRunButton.textContent = STATE.portfolioRunning ? "组合回测运行中..." : "运行组合回测";
}

function formatPercent(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "--";
  }
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function formatNumber(value, digits = 4) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return "--";
  }
  return Number(value).toFixed(digits);
}

function formatAsset(asset) {
  if (!asset) {
    return "";
  }
  return `${asset.asset_type || ""}:${asset.code || ""}`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}
