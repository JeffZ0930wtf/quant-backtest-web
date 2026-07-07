const STRATEGIES = [
  { value: "buy-and-hold", label: "Buy and hold" },
  { value: "ma5-cross", label: "MA5 cross" },
];

const ROUTES = {
  market: { label: "大盘总览", panelId: "workspace-market" },
  backtest: { label: "策略回测", panelId: "workspace-backtest" },
  screener: { label: "条件选股", panelId: "workspace-screener" },
  chart: { label: "个股 K 线", panelId: "workspace-chart" },
  data: { label: "数据管理", panelId: "workspace-data" },
  settings: { label: "系统配置", panelId: "workspace-settings" },
};

const WORKSPACE_CODE_PATTERN = /^[0-9]{6}\.(SH|SZ|BJ)$/;
const DATE_PATTERN = /^(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$/;
const MAX_CHART_POINTS = 500;
const CHART_HISTORY_START_DATE = "19900101";
const HISTORY_LIMIT_TEXT = "仅显示最近 50 条";
const PRICE_CHART_WIDTH = 900;
const PRICE_CHART_HEIGHT = 360;
const PANE_CHART_WIDTH = 900;
const PANE_CHART_HEIGHT = 160;
const INDICATOR_COLORS = ["#C7A64B", "#365C8D", "#7B4E8A", "#A66A2D", "#287C78", "#8C3C47"];
const DATA_STATUS_FIELDS = [
  "data_dir",
  "stock_basic_count",
  "daily_file_count",
  "daily_basic_file_count",
  "daily_range_ready_count",
  "daily_basic_range_ready_count",
  "daily_exact_date_ready_count",
  "daily_basic_exact_date_ready_count",
  "trade_date",
];

const STATE = {
  history: [],
  selectedBacktestId: null,
  selectedRecord: null,
  loading: false,
  activeRoute: "market",
  routeWarning: null,
  running: false,
  screenerRunning: false,
  screenerPreviewRunning: false,
  portfolioRunning: false,
  portfolioStrategies: [],
  chartLoading: false,
  chartSyncing: false,
  dataStatusLoading: false,
  dataSyncing: false,
  dataStatus: null,
  chartIndicators: [],
  chartData: null,
  lastChartHash: null,
  lastRequestKey: null,
  syncedChartKeys: new Set(),
  professionalCharts: {
    price: null,
    panes: [],
    series: [],
  },
  selectedOverlays: ["ma", "boll"],
  paneSelections: ["volume", "macd"],
  error: null,
  historyLimit: 50,
  requestTimeoutMs: 30000,
};

const dom = {};
let isSyncingTimeRange = false;

document.addEventListener("DOMContentLoaded", () => {
  bindDom();
  populateStrategies();
  bindEvents();
  initializeWorkspaceRouter();
  loadPortfolioStrategies();
  loadIndicatorLibrary();
  loadHistory({ autoSelectLatest: true });
});

function bindDom() {
  dom.form = document.getElementById("strategy-form");
  dom.strategyName = document.getElementById("strategy-name");
  dom.assetInput = document.getElementById("asset-input");
  dom.startDate = document.getElementById("start-date");
  dom.endDate = document.getElementById("end-date");
  dom.runButton = document.getElementById("run-button");
  dom.workspaceRouteMessage = document.getElementById("workspace-route-message");
  dom.chartForm = document.getElementById("chart-form");
  dom.chartCode = document.getElementById("chart-code");
  dom.chartStartDate = document.getElementById("chart-start-date");
  dom.chartEndDate = document.getElementById("chart-end-date");
  dom.chartFrequency = document.getElementById("chart-frequency");
  dom.chartAdjust = document.getElementById("chart-adjust");
  dom.chartOverlayControls = document.getElementById("chart-overlay-controls");
  dom.chartPaneCount = document.getElementById("chart-pane-count");
  dom.chartPaneControls = document.getElementById("chart-pane-controls");
  dom.loadChartButton = document.getElementById("load-chart-button");
  dom.chartResetLatest = document.getElementById("chart-reset-latest");
  dom.chartMeta = document.getElementById("chart-meta");
  dom.chartLegend = document.getElementById("chart-legend");
  dom.chartWarnings = document.getElementById("chart-warnings");
  dom.priceChart = document.getElementById("price-chart");
  dom.paneCharts = document.getElementById("pane-charts");
  dom.portfolioForm = document.getElementById("portfolio-form");
  dom.portfolioStrategyName = document.getElementById("portfolio-strategy-name");
  dom.portfolioStartDate = document.getElementById("portfolio-start-date");
  dom.portfolioEndDate = document.getElementById("portfolio-end-date");
  dom.portfolioRunButton = document.getElementById("portfolio-run-button");
  dom.screenerForm = document.getElementById("screener-form");
  dom.screenerDate = document.getElementById("screener-date");
  dom.screenerUniverse = document.getElementById("screener-universe");
  dom.screenerTemplate = document.getElementById("screener-template");
  dom.screenerSortField = document.getElementById("screener-sort-field");
  dom.screenerLimit = document.getElementById("screener-limit");
  dom.screenerRunButton = document.getElementById("screener-run-button");
  dom.screenerPreviewButton = document.getElementById("screener-preview-button");
  dom.screenerSummary = document.getElementById("screener-summary");
  dom.screenerWarnings = document.getElementById("screener-warnings");
  dom.screenerHead = document.querySelector("#screener-table thead");
  dom.screenerBody = document.querySelector("#screener-table tbody");
  dom.dataTradeDate = document.getElementById("data-trade-date");
  dom.refreshDataStatus = document.getElementById("refresh-data-status");
  dom.syncDailyBasicDate = document.getElementById("sync-daily-basic-date");
  dom.dataStatusGrid = document.getElementById("data-status-grid");
  dom.dataSyncResult = document.getElementById("data-sync-result");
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
  dom.assetContributionsNote = document.getElementById("asset-contributions-note");
  dom.assetContributionCards = document.getElementById("asset-contribution-cards");
  dom.assetContributionsBody = document.querySelector("#asset-contributions-table tbody");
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

async function loadPortfolioStrategies() {
  try {
    const strategies = await requestJson("/portfolio-strategies");
    STATE.portfolioStrategies = Array.isArray(strategies)
      ? strategies.filter((item) => item.status !== "disabled")
      : [];
  } catch (error) {
    STATE.portfolioStrategies = [
      {
        name: "ma-volume-breakout",
        display_name: "均线放量突破",
        description: "示例组合策略：均线过滤、成交额排序、固定仓位约束。",
        frequency: "daily",
        adjust: "none",
        status: "example",
      },
    ];
    renderError(error.message || "无法加载组合策略列表，已使用本地默认策略。");
  }
  renderPortfolioStrategyOptions();
}

function renderPortfolioStrategyOptions() {
  if (!STATE.portfolioStrategies.length) {
    dom.portfolioStrategyName.innerHTML = '<option value="">暂无可用策略</option>';
    return;
  }
  dom.portfolioStrategyName.innerHTML = STATE.portfolioStrategies.map((item) => {
    const name = item.name || "";
    const label = item.display_name || name;
    const suffix = item.status ? ` · ${item.status}` : "";
    return `<option value="${escapeHtml(name)}">${escapeHtml(label + suffix)}</option>`;
  }).join("");
}

function bindEvents() {
  dom.form.addEventListener("submit", (event) => {
    event.preventDefault();
    runStrategy();
  });

  dom.chartForm.addEventListener("submit", (event) => {
    event.preventDefault();
    loadChartData();
  });

  dom.chartResetLatest.addEventListener("click", resetChartToLatest);

  dom.chartPaneCount.addEventListener("change", () => {
    syncPaneSelectionsFromDom();
    renderPaneControls();
  });

  dom.portfolioForm.addEventListener("submit", (event) => {
    event.preventDefault();
    runPortfolioBacktest();
  });

  dom.screenerForm.addEventListener("submit", (event) => {
    event.preventDefault();
    runScreener();
  });

  dom.screenerPreviewButton.addEventListener("click", previewScreenerFactors);

  dom.refreshDataStatus.addEventListener("click", () => {
    loadDataStatus();
  });

  dom.syncDailyBasicDate.addEventListener("click", syncDailyBasicDate);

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

function initializeWorkspaceRouter() {
  window.addEventListener("hashchange", renderActiveWorkspace);
  if (!window.location.hash) {
    location.hash = "#/market";
    return;
  }
  renderActiveWorkspace();
}

function parseHashRoute(hash = window.location.hash) {
  const clean = hash.replace(/^#\/?/, "");
  const path = clean.split("?")[0];
  return path.split("/")[0] || "market";
}

function parseHashQuery(hash = window.location.hash) {
  const queryText = hash.includes("?") ? hash.slice(hash.indexOf("?") + 1) : "";
  return Object.fromEntries(new URLSearchParams(queryText));
}

function navigateWorkspace(routeName) {
  location.hash = `#/${routeName}`;
}

function renderActiveWorkspace() {
  const route = parseHashRoute();
  if (!ROUTES[route]) {
    STATE.routeWarning = `未知工作区：${route}，已返回大盘总览。`;
    location.hash = "#/market";
    return;
  }
  STATE.activeRoute = route;
  document.querySelectorAll(".workspace-panel").forEach((panel) => {
    panel.classList.toggle("is-active", panel.id === ROUTES[route].panelId);
  });
  document.querySelectorAll("[data-route]").forEach((item) => {
    item.classList.toggle("is-active", item.dataset.route === route);
  });
  if (STATE.routeWarning) {
    renderWorkspaceRouteMessage(STATE.routeWarning);
    STATE.routeWarning = null;
  } else {
    clearWorkspaceRouteMessage();
  }
  if (route === "chart") {
    const loadedFromHash = applyChartHashQuery();
    if (!loadedFromHash && STATE.chartIndicators.length && !STATE.chartData) {
      loadChartData();
    }
    resizeChartWorkspace();
  }
  if (route === "data" && !STATE.dataStatus) {
    dom.dataTradeDate.value = dom.dataTradeDate.value || todayInShanghaiText();
    loadDataStatus();
  }
}

function applyChartHashQuery() {
  const query = parseHashQuery();
  if (!query.code) {
    return false;
  }
  const code = query.code.trim().toUpperCase();
  if (!WORKSPACE_CODE_PATTERN.test(code)) {
    renderWorkspaceRouteMessage("股票代码格式应为 000001.SZ 或 600000.SH");
    return false;
  }
  dom.chartCode.value = code;
  if (STATE.lastChartHash === window.location.hash) {
    return false;
  }
  STATE.lastChartHash = window.location.hash;
  try {
    buildChartRequest();
    loadChartData();
    return true;
  } catch (error) {
    renderWorkspaceRouteMessage(error.message);
    return false;
  }
}

function resizeChartWorkspace() {
  if (STATE.chartData) {
    renderMarketChart(STATE.chartData);
  }
}

function renderWorkspaceRouteMessage(message) {
  dom.workspaceRouteMessage.hidden = false;
  dom.workspaceRouteMessage.textContent = message;
}

function clearWorkspaceRouteMessage() {
  dom.workspaceRouteMessage.hidden = true;
  dom.workspaceRouteMessage.textContent = "";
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

async function loadDataStatus() {
  if (STATE.dataStatusLoading) {
    return;
  }

  let tradeDate;
  try {
    tradeDate = buildDataTradeDate();
  } catch (error) {
    renderError(error.message);
    return;
  }

  STATE.dataStatusLoading = true;
  renderDataLoadingState();
  clearMessage();

  try {
    const query = tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : "";
    const status = await requestJson(`/data/status${query}`, {
      timeoutMs: STATE.requestTimeoutMs,
    });
    STATE.dataStatus = status;
    renderDataStatus(status);
    renderDataSyncResult(`数据状态已刷新${tradeDate ? `：${tradeDate}` : ""}`);
  } catch (error) {
    renderError(error.message || "无法加载数据状态。");
  } finally {
    STATE.dataStatusLoading = false;
    renderDataLoadingState();
  }
}

async function syncDailyBasicDate() {
  if (STATE.dataSyncing) {
    return;
  }

  let tradeDate;
  try {
    tradeDate = buildDataTradeDate();
  } catch (error) {
    renderError(error.message);
    return;
  }

  STATE.dataSyncing = true;
  renderDataLoadingState();
  clearMessage();

  try {
    const response = await requestJson("/data/sync/daily-basic-date", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ trade_date: tradeDate }),
      timeoutMs: Math.max(STATE.requestTimeoutMs, 120000),
    });
    renderDataSyncResult(response);
    await loadDataStatus();
  } catch (error) {
    renderError(error.message || "同步 daily basic 失败。");
  } finally {
    STATE.dataSyncing = false;
    renderDataLoadingState();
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

async function previewScreenerFactors() {
  if (STATE.screenerPreviewRunning) {
    return;
  }

  let payload;
  try {
    payload = buildScreenerPreviewRequest();
  } catch (error) {
    renderError(error.message);
    return;
  }

  STATE.screenerPreviewRunning = true;
  renderScreenerRunningState();
  clearMessage();

  try {
    const response = await requestJson("/factors/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      timeoutMs: STATE.requestTimeoutMs,
    });
    renderScreenerPreview(response);
  } catch (error) {
    renderError(error.message);
  } finally {
    STATE.screenerPreviewRunning = false;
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
    const response = await requestJson("/portfolio-strategies/run", {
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

async function loadIndicatorLibrary() {
  try {
    const indicators = await requestJson("/chart/indicators");
    STATE.chartIndicators = Array.isArray(indicators) ? indicators : [];
    renderChartControls();
    if (STATE.activeRoute === "chart") {
      loadChartData();
    }
  } catch (error) {
    STATE.chartIndicators = defaultChartIndicators();
    renderChartControls();
    renderError(error.message || "无法加载指标库，已使用本地默认指标。");
    if (STATE.activeRoute === "chart") {
      loadChartData();
    }
  }
}

function renderChartControls() {
  const overlays = chartIndicatorsForLocation("overlay");
  const overlayHtml = overlays.map((indicator) => {
    const checked = STATE.selectedOverlays.includes(indicator.id) ? " checked" : "";
    return `
      <label class="indicator-option">
        <input type="checkbox" value="${escapeHtml(indicator.id)}"${checked}>
        <span>${escapeHtml(indicator.name)}</span>
      </label>
    `;
  }).join("");
  dom.chartOverlayControls.innerHTML = overlayHtml || '<span class="panel-note">暂无主图指标</span>';
  dom.chartOverlayControls.querySelectorAll("input[type='checkbox']").forEach((checkbox) => {
    checkbox.addEventListener("change", () => {
      STATE.selectedOverlays = selectedOverlayIds();
    });
  });
  renderPaneControls();
}

function renderPaneControls() {
  const paneIndicators = chartIndicatorsForLocation("pane");
  const paneCount = Number.parseInt(dom.chartPaneCount.value, 10);
  while (STATE.paneSelections.length < paneCount) {
    STATE.paneSelections.push(defaultPaneIndicatorId(STATE.paneSelections.length));
  }
  STATE.paneSelections = STATE.paneSelections.slice(0, paneCount);
  dom.chartPaneControls.innerHTML = STATE.paneSelections.map((selection, index) => {
    const options = paneIndicators.map((indicator) => {
      const selected = indicator.id === selection ? " selected" : "";
      return `<option value="${escapeHtml(indicator.id)}"${selected}>${escapeHtml(indicator.name)}</option>`;
    }).join("");
    return `
      <label>
        副图 ${index + 1}
        <select data-pane-index="${index}">${options}</select>
      </label>
    `;
  }).join("");
  dom.chartPaneControls.querySelectorAll("[data-pane-index]").forEach((select) => {
    select.addEventListener("change", () => {
      STATE.paneSelections[Number.parseInt(select.dataset.paneIndex, 10)] = select.value;
    });
  });
}

async function loadChartData() {
  if (STATE.chartLoading) {
    return;
  }

  let payload;
  try {
    payload = buildChartRequest();
  } catch (error) {
    renderError(error.message);
    return;
  }

  STATE.chartLoading = true;
  renderChartLoadingState();
  clearMessage();
  const requestKey = chartRequestKey(payload);
  let syncWarning = null;
  try {
    await ensureChartHistory(payload);
  } catch (error) {
    syncWarning = `同步最新行情失败，已尝试加载本地已有数据：${error.message}`;
  }
  if (STATE.lastRequestKey === requestKey && STATE.chartData) {
    renderMarketChart(STATE.chartData);
    STATE.chartLoading = false;
    renderChartLoadingState();
    return;
  }

  try {
    const response = await requestJson("/chart/data", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      timeoutMs: STATE.requestTimeoutMs,
    });
    if (syncWarning) {
      response.warnings = [syncWarning, ...(Array.isArray(response.warnings) ? response.warnings : [])];
    }
    STATE.lastRequestKey = requestKey;
    renderMarketChart(response);
  } catch (error) {
    renderError(error.message);
  } finally {
    STATE.chartLoading = false;
    renderChartLoadingState();
  }
}

function buildChartRequest() {
  const startDate = dom.chartStartDate.value.trim();
  const endDate = dom.chartEndDate.value.trim();
  if ((startDate && !DATE_PATTERN.test(startDate)) || (endDate && !DATE_PATTERN.test(endDate))) {
    throw new Error("图表日期格式应为 YYYYMMDD，例如 20260131；留空表示本地全量日线。");
  }
  if (startDate && endDate && startDate > endDate) {
    throw new Error("图表开始日期不能晚于结束日期");
  }
  syncPaneSelectionsFromDom();
  const code = normalizeStockCode(dom.chartCode.value.trim());
  return {
    asset: { asset_type: "stock", code },
    start_date: startDate || null,
    end_date: endDate || null,
    frequency: dom.chartFrequency.value,
    adjust: dom.chartAdjust.value,
    overlays: selectedOverlayIds().map((id) => ({ id, params: defaultIndicatorParams(id) })),
    panes: STATE.paneSelections.map((id) => ({ id, params: defaultIndicatorParams(id) })),
  };
}

function buildDataTradeDate() {
  const tradeDate = dom.dataTradeDate.value.trim();
  if (tradeDate && !DATE_PATTERN.test(tradeDate)) {
    throw new Error("数据管理交易日格式应为 YYYYMMDD，例如 20260102");
  }
  return tradeDate || todayInShanghaiText();
}

async function ensureChartHistory(payload) {
  const scope = buildChartSyncScope(payload);
  const syncKey = chartSyncKey(scope);
  if (STATE.syncedChartKeys.has(syncKey)) {
    return null;
  }

  STATE.chartSyncing = true;
  renderChartLoadingState();
  try {
    const result = await requestJson("/data/ensure-scope", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(scope),
      timeoutMs: Math.max(STATE.requestTimeoutMs, 120000),
    });
    STATE.syncedChartKeys.add(syncKey);
    STATE.lastRequestKey = null;
    return result;
  } finally {
    STATE.chartSyncing = false;
    renderChartLoadingState();
  }
}

function buildChartSyncScope(payload) {
  return {
    assets: [payload.asset],
    start_date: payload.start_date || CHART_HISTORY_START_DATE,
    end_date: payload.end_date || todayInShanghaiText(),
    frequency: payload.frequency,
    adjust: payload.adjust,
  };
}

function chartSyncKey(scope) {
  return JSON.stringify({
    code: scope.assets[0].code,
    start_date: scope.start_date,
    end_date: scope.end_date,
    frequency: scope.frequency,
    adjust: scope.adjust,
  });
}

function todayInShanghaiText() {
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${values.year}${values.month}${values.day}`;
}

function chartRequestKey(payload) {
  return JSON.stringify({
    code: payload.asset.code,
    start_date: payload.start_date,
    end_date: payload.end_date,
    frequency: payload.frequency,
    adjust: payload.adjust,
    overlays: payload.overlays,
    panes: payload.panes,
  });
}

function selectedOverlayIds() {
  return Array.from(dom.chartOverlayControls.querySelectorAll("input[type='checkbox']:checked"))
    .map((checkbox) => checkbox.value);
}

function syncPaneSelectionsFromDom() {
  const selects = Array.from(dom.chartPaneControls.querySelectorAll("[data-pane-index]"));
  if (!selects.length) {
    return;
  }
  STATE.paneSelections = selects.map((select) => select.value);
}

function chartIndicatorsForLocation(location) {
  return STATE.chartIndicators.filter((indicator) => {
    const locations = Array.isArray(indicator.allowed_locations) ? indicator.allowed_locations : [];
    return locations.includes(location);
  });
}

function defaultPaneIndicatorId(index) {
  const defaults = ["volume", "macd", "kdj", "amount"];
  const available = chartIndicatorsForLocation("pane").map((indicator) => indicator.id);
  return defaults.find((item) => available.includes(item) && !STATE.paneSelections.includes(item))
    || available[index % Math.max(available.length, 1)]
    || "volume";
}

function defaultIndicatorParams(id) {
  const indicator = STATE.chartIndicators.find((item) => item.id === id);
  return indicator && indicator.default_params ? indicator.default_params : {};
}

function defaultChartIndicators() {
  return [
    { id: "ma", name: "均线", allowed_locations: ["overlay"], default_params: { windows: [5, 10, 20] } },
    { id: "boll", name: "布林带", allowed_locations: ["overlay"], default_params: { window: 20, std: 2 } },
    { id: "volume", name: "成交量", allowed_locations: ["pane"], default_params: {} },
    { id: "amount", name: "成交额", allowed_locations: ["pane"], default_params: {} },
    { id: "macd", name: "MACD", allowed_locations: ["pane"], default_params: {} },
    { id: "kdj", name: "KDJ", allowed_locations: ["pane"], default_params: {} },
  ];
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
  const base = buildScreenerBaseRequest();
  const template = buildScreenerTemplate(dom.screenerTemplate.value);
  return {
    ...base,
    factors: template.factors,
    filters: template.filters,
    sort: [{ field: dom.screenerSortField.value, direction: "desc" }],
  };
}

function buildScreenerPreviewRequest() {
  const base = buildScreenerBaseRequest();
  const template = buildScreenerTemplate(dom.screenerTemplate.value);
  return {
    ...base,
    factors: template.factors,
  };
}

function buildScreenerBaseRequest() {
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
  return {
    trade_date: tradeDate,
    universe: { type: "manual", codes },
    limit,
  };
}

function buildPortfolioBacktestRequest() {
  const strategyName = dom.portfolioStrategyName.value.trim();
  const startDate = dom.portfolioStartDate.value.trim();
  const endDate = dom.portfolioEndDate.value.trim();
  if (!strategyName) {
    throw new Error("请选择组合策略");
  }
  if (!DATE_PATTERN.test(startDate) || !DATE_PATTERN.test(endDate)) {
    throw new Error("组合回测日期格式应为 YYYYMMDD，例如 20260131");
  }
  return {
    strategy_name: strategyName,
    start_date: startDate,
    end_date: endDate,
  };
}

function buildScreenerTemplate(value) {
  if (value === "return-breakout") {
    return {
      factors: [
        { id: "return_pct", kind: "window", params: { window: 2 }, alias: "ret2" },
        { id: "avg_amount", kind: "window", params: { window: 2 }, alias: "avg_amount2" },
      ],
      filters: [{ field: "ret2", operator: ">", value: 0.05 }],
    };
  }
  if (value === "mv-return-amount") {
    return {
      factors: [
        { id: "total_mv", kind: "static" },
        { id: "return_pct", kind: "window", params: { window: 2 }, alias: "ret2" },
        { id: "avg_amount", kind: "window", params: { window: 5 }, alias: "avg_amount5" },
      ],
      filters: [
        { field: "total_mv", operator: ">", value: 0 },
        { field: "ret2", operator: ">", value: 0 },
        { field: "avg_amount5", operator: ">", value: 0 },
      ],
    };
  }
  if (value === "ma2-gt-ma3") {
    return {
      factors: [{ id: "ma", kind: "indicator", params: { windows: [2, 3] } }],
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
  renderScreenerRows(rows, { includeRank: true });
  renderScreenerWarnings(result.warnings || []);
}

function renderScreenerPreview(result) {
  const rows = Array.isArray(result.rows) ? result.rows : [];
  dom.screenerSummary.textContent =
    `${result.trade_date || ""} 因子预览 ${result.returned_count || 0} / 有效 ${result.row_count || 0} / 股票池 ${result.universe_count || 0}`;
  renderScreenerRows(rows, { includeRank: false, fields: result.fields || [] });
  renderScreenerWarnings(result.warnings || []);
}

function renderScreenerRows(rows, options = {}) {
  const includeRank = options.includeRank !== false;
  const fields = screenerDisplayFields(rows, options.fields || []);
  dom.screenerHead.innerHTML = `
    <tr>
      ${includeRank ? "<th>排名</th>" : ""}
      <th>股票</th>
      ${fields.map((field) => `<th>${escapeHtml(screenerFieldLabel(field))}</th>`).join("")}
    </tr>
  `;
  if (!rows.length) {
    dom.screenerBody.innerHTML = "";
    return;
  }
  dom.screenerBody.innerHTML = rows.map((item, index) => {
    const fieldsByName = item.fields || {};
    const code = item.asset && item.asset.code ? item.asset.code : "";
    return `
      <tr>
        ${includeRank ? `<td>${formatNumber(item.rank || index + 1, 0)}</td>` : ""}
        <td><button class="stock-link" type="button" data-screener-code="${escapeHtml(code)}">${escapeHtml(code)}</button></td>
        ${fields.map((field) => `<td>${formatScreenerValue(field, fieldsByName[field])}</td>`).join("")}
      </tr>
    `;
  }).join("");
  dom.screenerBody.querySelectorAll("[data-screener-code]").forEach((button) => {
    button.addEventListener("click", () => {
      window.location.hash = `#/chart?code=${encodeURIComponent(button.dataset.screenerCode || "")}`;
    });
  });
}

function screenerDisplayFields(rows, preferredFields) {
  const fields = new Set((preferredFields || []).filter((field) => field !== "trade_date"));
  rows.forEach((row) => {
    Object.keys(row.fields || {}).forEach((field) => {
      if (field !== "trade_date") {
        fields.add(field);
      }
    });
  });
  const priority = ["close", "amount", "volume", "total_mv", "ret2", "avg_amount2", "avg_amount5", "ma2", "ma3"];
  return [...fields].sort((left, right) => {
    const leftIndex = priority.indexOf(left);
    const rightIndex = priority.indexOf(right);
    if (leftIndex !== -1 || rightIndex !== -1) {
      return (leftIndex === -1 ? 999 : leftIndex) - (rightIndex === -1 ? 999 : rightIndex);
    }
    return left.localeCompare(right);
  });
}

function screenerFieldLabel(field) {
  const labels = {
    close: "收盘价",
    amount: "成交额",
    volume: "成交量",
    total_mv: "总市值",
    ret2: "近 2 日涨幅",
    avg_amount2: "近 2 日均额",
    avg_amount5: "近 5 日均额",
    ma2: "MA2",
    ma3: "MA3",
  };
  return labels[field] || field;
}

function formatScreenerValue(field, value) {
  if (field.startsWith("ret") || field === "pct_chg") {
    return formatPercent(value);
  }
  return formatNumber(value);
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
  renderAssetContributions(result);
  renderTrades(Array.isArray(result.trades) ? result.trades : []);
  renderPortfolioDetails(result);
  renderDiagnostics(result.payload || {}, result.warnings || []);
}

function renderFailure(record) {
  const error = record.error || {};
  dom.selectedBacktestId.textContent = record.backtest_id || "失败记录";
  resetMetrics();
  renderChart([]);
  renderAssetContributions({});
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
  renderAssetContributions({});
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
  const width = 800;
  const height = 260;
  const padding = { left: 58, right: 18, top: 16, bottom: 34 };
  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = max - min || 1;
  const xScale = equityXScale(sampled, width, padding);
  const yScale = equityYScale(min, spread, height, padding);
  const points = sampled.map((point, index) => {
    const value = Number(point.value);
    const x = xScale(index);
    const y = yScale(value);
    return `${index === 0 ? "M" : "L"} ${x.toFixed(2)} ${y.toFixed(2)}`;
  }).join(" ");
  dom.equityChart.innerHTML = `
    ${renderEquityAxes(sampled, min, max, width, height, padding)}
    <path d="${points}" fill="none" stroke="#C7A64B" stroke-width="3" stroke-linejoin="round" />
  `;
}

function equityXScale(points, width, padding) {
  return (index) => {
    if (points.length === 1) {
      return padding.left;
    }
    return padding.left + (index / (points.length - 1)) * (width - padding.left - padding.right);
  };
}

function equityYScale(min, spread, height, padding) {
  return (value) => height - padding.bottom - ((value - min) / spread) * (height - padding.top - padding.bottom);
}

function renderEquityAxes(points, min, max, width, height, padding) {
  const xScale = equityXScale(points, width, padding);
  const yScale = equityYScale(min, max - min || 1, height, padding);
  const yTicks = [min, min + (max - min) / 2, max];
  const xTicks = [0, Math.floor((points.length - 1) / 2), points.length - 1]
    .filter((value, index, values) => values.indexOf(value) === index);
  const yLabels = yTicks.map((value) => {
    const y = yScale(value);
    return `
      <line class="axis-grid" x1="${padding.left}" y1="${y.toFixed(2)}" x2="${width - padding.right}" y2="${y.toFixed(2)}" />
      <text class="axis-label" x="${padding.left - 8}" y="${(y + 4).toFixed(2)}" text-anchor="end">${formatNumber(value, 3)}</text>
    `;
  }).join("");
  const xLabels = xTicks.map((index) => {
    const point = points[index] || {};
    const x = xScale(index);
    return `<text class="axis-label" x="${x.toFixed(2)}" y="${height - 10}" text-anchor="middle">${escapeHtml(point.trade_date || "")}</text>`;
  }).join("");
  return `
    <line class="axis-line" x1="${padding.left}" y1="${padding.top}" x2="${padding.left}" y2="${height - padding.bottom}" />
    <line class="axis-line" x1="${padding.left}" y1="${height - padding.bottom}" x2="${width - padding.right}" y2="${height - padding.bottom}" />
    ${yLabels}
    ${xLabels}
  `;
}

function renderAssetContributions(result) {
  const contributions = Array.isArray(result.asset_contributions) ? result.asset_contributions : [];
  const bestAsset = result.best_asset || null;
  const worstAsset = result.worst_asset || null;
  dom.assetContributionsNote.textContent = contributions.length
    ? `共 ${contributions.length} 只股票有交易归因`
    : "暂无个股贡献";
  dom.assetContributionCards.innerHTML = [
    renderAssetContributionCard("最大收益个股", bestAsset, "positive"),
    renderAssetContributionCard("最大亏损个股", worstAsset, "negative"),
  ].join("");
  dom.assetContributionsBody.innerHTML = contributions.map((item) => `
    <tr>
      <td>${escapeHtml(formatAsset(item.asset))}</td>
      <td>${formatNumber(item.buy_amount)}</td>
      <td>${formatNumber(item.sell_amount)}</td>
      <td>${formatNumber(item.ending_market_value)}</td>
      <td class="${Number(item.pnl) >= 0 ? "status-success" : "status-failed"}">${formatNumber(item.pnl)}</td>
      <td>${formatPercent(item.return_rate)}</td>
      <td>${escapeHtml(item.first_trade_date || "")}</td>
      <td>${escapeHtml(item.last_trade_date || "")}</td>
    </tr>
  `).join("");
}

function renderAssetContributionCard(title, item, tone) {
  if (!item) {
    return `
      <article class="asset-contribution-card">
        <span>${escapeHtml(title)}</span>
        <strong>--</strong>
        <small>暂无数据</small>
      </article>
    `;
  }
  return `
    <article class="asset-contribution-card asset-contribution-card-${tone}">
      <span>${escapeHtml(title)}</span>
      <strong>${escapeHtml(formatAsset(item.asset))}</strong>
      <div>${formatNumber(item.pnl)} / ${formatPercent(item.return_rate)}</div>
      <small>${escapeHtml(item.first_trade_date || "")} - ${escapeHtml(item.last_trade_date || "")}</small>
    </article>
  `;
}

function renderMarketChart(data) {
  STATE.chartData = data;
  const candles = Array.isArray(data.candles) ? data.candles : [];
  const overlays = Array.isArray(data.overlays) ? data.overlays : [];
  const panes = Array.isArray(data.panes) ? data.panes : [];
  const code = data.asset && data.asset.code ? data.asset.code : "";
  dom.chartMeta.textContent = `${code} ${data.start_date || ""}-${data.end_date || ""} ${data.frequency || ""} ${data.adjust || ""}`;
  renderChartWarnings(data.warnings || []);
  renderChartLegend(overlays, panes);
  if (typeof window !== "undefined" && window.LightweightCharts) {
    renderProfessionalMarketChart(data);
    return;
  }
  destroyProfessionalCharts();
  renderCandlesticks(candles, overlays);
  renderPaneCharts(panes, candles);
}

function renderProfessionalMarketChart(data) {
  const candles = Array.isArray(data.candles) ? data.candles : [];
  const overlays = Array.isArray(data.overlays) ? data.overlays : [];
  const panes = Array.isArray(data.panes) ? data.panes : [];
  destroyProfessionalCharts();
  dom.priceChart.innerHTML = "";
  dom.paneCharts.innerHTML = "";
  if (!candles.length) {
    dom.priceChart.innerHTML = '<div class="chart-empty-text">暂无行情数据</div>';
    return;
  }

  const priceChart = createLightweightChart(dom.priceChart, 390);
  const candleSeries = createChartSeries(priceChart, "candlestick", {
    upColor: "#A33A2B",
    downColor: "#2F6B4F",
    borderUpColor: "#A33A2B",
    borderDownColor: "#2F6B4F",
    wickUpColor: "#A33A2B",
    wickDownColor: "#2F6B4F",
  });
  const candleData = candles
    .filter((item) => isFiniteNumber(item.open) && isFiniteNumber(item.high)
      && isFiniteNumber(item.low) && isFiniteNumber(item.close))
    .map((item) => ({
      time: toIsoDate(item.trade_date),
      open: Number(item.open),
      high: Number(item.high),
      low: Number(item.low),
      close: Number(item.close),
    }));
  candleSeries.setData(candleData);
  const seriesHandles = [candleSeries];

  overlays.forEach((indicator, indicatorIndex) => {
    indicator.series.forEach((series, seriesIndex) => {
      if (series.type !== "line") {
        return;
      }
      const lineSeries = createChartSeries(priceChart, "line", {
        color: INDICATOR_COLORS[(indicatorIndex + seriesIndex) % INDICATOR_COLORS.length],
        lineWidth: 2,
        priceLineVisible: false,
      });
      lineSeries.setData(pointsToLineData(series.points));
      seriesHandles.push(lineSeries);
    });
  });

  const paneCharts = panes.map((pane, paneIndex) => {
    const paneShell = document.createElement("div");
    paneShell.className = "market-chart pane-chart professional-pane";
    paneShell.innerHTML = `
      <div class="pane-title">${escapeHtml(pane.name)}</div>
      <div class="professional-chart-surface"></div>
    `;
    dom.paneCharts.appendChild(paneShell);
    const chart = createLightweightChart(paneShell.querySelector(".professional-chart-surface"), 180);
    pane.series.forEach((series, seriesIndex) => {
      const handle = createChartSeries(chart, series.type, {
        color: INDICATOR_COLORS[(paneIndex + seriesIndex) % INDICATOR_COLORS.length],
        lineWidth: 2,
        priceLineVisible: false,
      });
      if (series.type === "bar" || series.type === "histogram") {
        handle.setData(pointsToHistogramData(series.points, candles, pane.id, series.id, seriesIndex));
      } else {
        handle.setData(pointsToLineData(series.points));
      }
      seriesHandles.push(handle);
    });
    return chart;
  });

  STATE.professionalCharts = {
    price: priceChart,
    panes: paneCharts,
    series: seriesHandles,
  };
  priceChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    syncChartTimeRange(range);
  });
  resetChartToLatest();
}

function createLightweightChart(container, height) {
  container.style.height = `${height}px`;
  return LightweightCharts.createChart(container, {
    autoSize: true,
    height,
    attributionLogo: true,
    layout: {
      background: { type: "solid", color: "#FBFCF7" },
      textColor: "#69756D",
    },
    grid: {
      vertLines: { color: "#D7DED2" },
      horzLines: { color: "#D7DED2" },
    },
    rightPriceScale: {
      borderColor: "#D7DED2",
    },
    timeScale: {
      borderColor: "#D7DED2",
      timeVisible: false,
    },
    crosshair: {
      mode: LightweightCharts.CrosshairMode.Normal,
    },
  });
}

function createChartSeries(chart, type, options) {
  if (type === "candlestick") {
    return chart.addSeries(LightweightCharts.CandlestickSeries, options);
  }
  if (type === "bar" || type === "histogram") {
    return chart.addSeries(LightweightCharts.HistogramSeries, options);
  }
  return chart.addSeries(LightweightCharts.LineSeries, options);
}

function syncChartTimeRange(range) {
  if (!range || isSyncingTimeRange) {
    return;
  }
  isSyncingTimeRange = true;
  STATE.professionalCharts.panes.forEach((chart) => {
    chart.timeScale().setVisibleLogicalRange(range);
  });
  isSyncingTimeRange = false;
}

function resetChartToLatest() {
  const candles = STATE.chartData && Array.isArray(STATE.chartData.candles) ? STATE.chartData.candles : [];
  const charts = [STATE.professionalCharts.price, ...STATE.professionalCharts.panes].filter(Boolean);
  if (!candles.length || !charts.length) {
    return;
  }
  const containerWidth = dom.priceChart.clientWidth || PRICE_CHART_WIDTH;
  const visibleBars = Math.max(60, Math.min(140, Math.floor(containerWidth / 8)));
  const to = candles.length - 1;
  const from = Math.max(0, to - visibleBars + 1);
  charts.forEach((chart) => {
    chart.timeScale().setVisibleLogicalRange({ from, to });
  });
}

function destroyProfessionalCharts() {
  const charts = [
    STATE.professionalCharts.price,
    ...STATE.professionalCharts.panes,
  ].filter(Boolean);
  charts.forEach((chart) => {
    if (typeof chart.remove === "function") {
      chart.remove();
    }
  });
  STATE.professionalCharts = {
    price: null,
    panes: [],
    series: [],
  };
  isSyncingTimeRange = false;
}

function pointsToLineData(points) {
  return (Array.isArray(points) ? points : [])
    .filter((point) => isFiniteNumber(point.value))
    .map((point) => ({
      time: toIsoDate(point.trade_date),
      value: Number(point.value),
    }));
}

function pointsToHistogramData(points, candles, paneId, seriesId, seriesIndex) {
  const candleByDate = new Map(candles.map((candle) => [String(candle.trade_date), candle]));
  return (Array.isArray(points) ? points : [])
    .filter((point) => isFiniteNumber(point.value))
    .map((point) => {
      const tradeDate = String(point.trade_date);
      const value = Number(point.value);
      const dataPoint = {
        time: toIsoDate(tradeDate),
        value,
        color: INDICATOR_COLORS[seriesIndex % INDICATOR_COLORS.length],
      };
      if (paneId === "volume" || seriesId === "volume") {
        const candle = candleByDate.get(tradeDate) || {};
        const close = Number(candle.close);
        const open = Number(candle.open);
        dataPoint.color = close >= open ? "#A33A2B" : "#2F6B4F";
      }
      if (paneId === "macd" && seriesId === "macd") {
        const macd = value;
        dataPoint.color = macd >= 0 ? "#A33A2B" : "#2F6B4F";
      }
      return dataPoint;
    });
}

function toIsoDate(value) {
  const text = String(value || "");
  if (/^\d{8}$/.test(text)) {
    return `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}`;
  }
  return text;
}

function renderCandlesticks(candles, overlays) {
  dom.priceChart.innerHTML = "";
  if (!candles.length) {
    dom.priceChart.innerHTML = '<svg viewBox="0 0 900 360"><text x="24" y="42" class="chart-empty">暂无行情数据</text></svg>';
    dom.paneCharts.innerHTML = "";
    return;
  }
  const validCandles = candles.filter((item) => isFiniteNumber(item.open)
    && isFiniteNumber(item.high)
    && isFiniteNumber(item.low)
    && isFiniteNumber(item.close));
  const priceValues = validCandles.flatMap((item) => [item.high, item.low]);
  overlays.forEach((indicator) => {
    indicator.series.forEach((series) => {
      series.points.forEach((point) => {
        if (isFiniteNumber(point.value)) {
          priceValues.push(point.value);
        }
      });
    });
  });
  if (!priceValues.length) {
    dom.priceChart.innerHTML = '<svg viewBox="0 0 900 360"><text x="24" y="42" class="chart-empty">暂无可绘制价格数据</text></svg>';
    return;
  }
  const yScale = createLinearScale(priceValues, PRICE_CHART_HEIGHT - 24, 16);
  const xForIndex = (index) => candles.length === 1
    ? PRICE_CHART_WIDTH / 2
    : 16 + (index / (candles.length - 1)) * (PRICE_CHART_WIDTH - 32);
  const bodyWidth = Math.max(3, Math.min(12, (PRICE_CHART_WIDTH - 32) / Math.max(candles.length, 1) * 0.58));
  const candleSvg = renderCandlesticksSvg(candles, xForIndex, yScale, bodyWidth);
  const overlaySvg = overlays.map((indicator, indicatorIndex) => renderIndicatorLines(
    indicator,
    xForIndex,
    yScale,
    indicatorIndex,
  )).join("");
  dom.priceChart.innerHTML = `
    <svg role="img" aria-label="K 线主图" viewBox="0 0 ${PRICE_CHART_WIDTH} ${PRICE_CHART_HEIGHT}">
    <line x1="16" y1="${PRICE_CHART_HEIGHT - 24}" x2="${PRICE_CHART_WIDTH - 16}" y2="${PRICE_CHART_HEIGHT - 24}" class="axis-line" />
    ${priceAxisLabels(priceValues)}
    ${candleSvg}
    ${overlaySvg}
    </svg>
  `;
}

function renderCandlesticksSvg(candles, xForIndex, yScale, bodyWidth) {
  return candles.map((item, index) => {
    if (!isFiniteNumber(item.open) || !isFiniteNumber(item.high)
      || !isFiniteNumber(item.low) || !isFiniteNumber(item.close)) {
      return "";
    }
    const x = xForIndex(index);
    const openY = yScale(item.open);
    const closeY = yScale(item.close);
    const highY = yScale(item.high);
    const lowY = yScale(item.low);
    const up = Number(item.close) >= Number(item.open);
    const className = up ? "candle-up" : "candle-down";
    const top = Math.min(openY, closeY);
    const height = Math.max(Math.abs(closeY - openY), 1);
    return `
      <line x1="${x.toFixed(2)}" y1="${highY.toFixed(2)}" x2="${x.toFixed(2)}" y2="${lowY.toFixed(2)}" class="${className}" />
      <rect x="${(x - bodyWidth / 2).toFixed(2)}" y="${top.toFixed(2)}" width="${bodyWidth.toFixed(2)}" height="${height.toFixed(2)}" class="${className}" />
    `;
  }).join("");
}

function renderIndicatorLines(indicator, xForIndex, yScale, indicatorIndex) {
  return indicator.series.map((series, seriesIndex) => {
    if (series.type !== "line") {
      return "";
    }
    const color = INDICATOR_COLORS[(indicatorIndex + seriesIndex) % INDICATOR_COLORS.length];
    const path = pathFromSeries(series.points, xForIndex, yScale);
    return path
      ? `<path d="${path}" fill="none" stroke="${color}" stroke-width="1.7" stroke-linejoin="round" />`
      : "";
  }).join("");
}

function renderPaneCharts(panes, candles) {
  if (!panes.length) {
    dom.paneCharts.innerHTML = '<div class="panel-note">暂无副图</div>';
    return;
  }
  const xForIndex = (index) => candles.length === 1
    ? PANE_CHART_WIDTH / 2
    : 16 + (index / (Math.max(candles.length - 1, 1))) * (PANE_CHART_WIDTH - 32);
  dom.paneCharts.innerHTML = panes.map((pane, paneIndex) => {
    const values = pane.series.flatMap((series) => series.points.map((point) => point.value))
      .filter(isFiniteNumber);
    const yScale = createLinearScale(values.length ? values : [0, 1], PANE_CHART_HEIGHT - 18, 14);
    const seriesSvg = pane.series.map((series, seriesIndex) => {
      if (series.type === "bar" || series.type === "histogram") {
        return renderPaneBars(series, xForIndex, yScale, candles.length, seriesIndex);
      }
      const color = INDICATOR_COLORS[(paneIndex + seriesIndex) % INDICATOR_COLORS.length];
      const path = pathFromSeries(series.points, xForIndex, yScale);
      return path ? `<path d="${path}" fill="none" stroke="${color}" stroke-width="1.6" />` : "";
    }).join("");
    return `
      <div class="market-chart pane-chart">
        <div class="pane-title">${escapeHtml(pane.name)}</div>
        <svg role="img" aria-label="${escapeHtml(pane.name)}" viewBox="0 0 ${PANE_CHART_WIDTH} ${PANE_CHART_HEIGHT}">
          <line x1="16" y1="${PANE_CHART_HEIGHT - 18}" x2="${PANE_CHART_WIDTH - 16}" y2="${PANE_CHART_HEIGHT - 18}" class="axis-line" />
          ${seriesSvg || '<text x="24" y="42" class="chart-empty">暂无副图数据</text>'}
        </svg>
      </div>
    `;
  }).join("");
}

function renderPaneBars(series, xForIndex, yScale, pointCount, seriesIndex) {
  const zeroY = yScale(0);
  const barWidth = Math.max(2, Math.min(10, (PANE_CHART_WIDTH - 32) / Math.max(pointCount, 1) * 0.55));
  const color = INDICATOR_COLORS[seriesIndex % INDICATOR_COLORS.length];
  return series.points.map((point, index) => {
    if (!isFiniteNumber(point.value)) {
      return "";
    }
    const x = xForIndex(index) - barWidth / 2;
    const y = yScale(point.value);
    const top = Math.min(y, zeroY);
    const height = Math.max(Math.abs(zeroY - y), 1);
    return `<rect x="${x.toFixed(2)}" y="${top.toFixed(2)}" width="${barWidth.toFixed(2)}" height="${height.toFixed(2)}" fill="${color}" opacity="0.72" />`;
  }).join("");
}

function renderChartLegend(overlays, panes) {
  const overlayItems = overlays.flatMap((indicator) => indicator.series.map((series) => series.label));
  const paneItems = panes.map((pane) => pane.name);
  dom.chartLegend.innerHTML = [...overlayItems, ...paneItems]
    .map((item) => `<span>${escapeHtml(item)}</span>`)
    .join("");
}

function renderChartWarnings(warnings) {
  if (!Array.isArray(warnings) || warnings.length === 0) {
    dom.chartWarnings.hidden = true;
    dom.chartWarnings.innerHTML = "";
    return;
  }
  dom.chartWarnings.hidden = false;
  dom.chartWarnings.innerHTML = warnings
    .map((warning) => `<div>${escapeHtml(warning)}</div>`)
    .join("");
}

function pathFromSeries(points, xForIndex, yScale) {
  let started = false;
  return points.map((point, index) => {
    if (!isFiniteNumber(point.value)) {
      started = false;
      return "";
    }
    const command = started ? "L" : "M";
    started = true;
    return `${command} ${xForIndex(index).toFixed(2)} ${yScale(point.value).toFixed(2)}`;
  }).filter(Boolean).join(" ");
}

function createLinearScale(values, bottom, top) {
  const numeric = values.map(Number).filter((value) => Number.isFinite(value));
  const min = Math.min(...numeric);
  const max = Math.max(...numeric);
  const spread = max - min || 1;
  return (value) => bottom - ((Number(value) - min) / spread) * (bottom - top);
}

function priceAxisLabels(values) {
  const numeric = values.map(Number).filter((value) => Number.isFinite(value));
  if (!numeric.length) {
    return "";
  }
  return `
    <text x="24" y="24" class="axis-label">${Math.max(...numeric).toFixed(2)}</text>
    <text x="24" y="${PRICE_CHART_HEIGHT - 32}" class="axis-label">${Math.min(...numeric).toFixed(2)}</text>
  `;
}

function isFiniteNumber(value) {
  return value !== null && value !== undefined && Number.isFinite(Number(value));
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
  renderAssetContributions({});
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
  dom.screenerRunButton.disabled = STATE.screenerRunning || STATE.screenerPreviewRunning;
  dom.screenerPreviewButton.disabled = STATE.screenerRunning || STATE.screenerPreviewRunning;
  dom.screenerRunButton.classList.toggle("is-running", STATE.screenerRunning);
  dom.screenerPreviewButton.classList.toggle("is-running", STATE.screenerPreviewRunning);
  dom.screenerRunButton.textContent = STATE.screenerRunning ? "选股运行中..." : "运行选股";
  dom.screenerPreviewButton.textContent = STATE.screenerPreviewRunning ? "预览中..." : "预览因子";
}

function renderPortfolioRunningState() {
  dom.portfolioRunButton.disabled = STATE.portfolioRunning;
  dom.portfolioRunButton.classList.toggle("is-running", STATE.portfolioRunning);
  dom.portfolioRunButton.textContent = STATE.portfolioRunning ? "组合回测运行中..." : "运行组合回测";
}

function renderChartLoadingState() {
  const busy = STATE.chartLoading || STATE.chartSyncing;
  dom.loadChartButton.disabled = busy;
  dom.chartResetLatest.disabled = busy;
  dom.loadChartButton.classList.toggle("is-running", busy);
  dom.loadChartButton.textContent = STATE.chartSyncing
    ? "同步历史数据..."
    : (STATE.chartLoading ? "行情加载中..." : "同步并加载行情");
  if (STATE.chartSyncing) {
    dom.chartMeta.textContent = "正在同步历史行情...";
  } else if (STATE.chartLoading) {
    dom.chartMeta.textContent = "行情加载中...";
  }
}

function renderDataLoadingState() {
  const busy = STATE.dataStatusLoading || STATE.dataSyncing;
  dom.refreshDataStatus.disabled = busy;
  dom.syncDailyBasicDate.disabled = busy;
  dom.refreshDataStatus.classList.toggle("is-running", STATE.dataStatusLoading);
  dom.syncDailyBasicDate.classList.toggle("is-running", STATE.dataSyncing);
  dom.refreshDataStatus.textContent = STATE.dataStatusLoading ? "刷新中..." : "刷新数据状态";
  dom.syncDailyBasicDate.textContent = STATE.dataSyncing
    ? "同步中..."
    : "同步某日全 A daily basic";
}

function renderDataStatus(status) {
  DATA_STATUS_FIELDS.forEach((key) => {
    const element = dom.dataStatusGrid.querySelector(`[data-status-field="${key}"]`);
    if (!element) {
      return;
    }
    element.textContent = formatDataStatusValue(status[key], key);
  });
}

function renderDataSyncResult(result) {
  if (typeof result === "string") {
    dom.dataSyncResult.textContent = result;
    return;
  }
  dom.dataSyncResult.textContent = JSON.stringify(result, null, 2);
}

function formatDataStatusValue(value, key) {
  if (value === null || value === undefined) {
    return "--";
  }
  if (typeof value === "boolean") {
    return value ? "已存在" : "缺失";
  }
  if (key === "data_dir") {
    return String(value);
  }
  if (typeof value === "number") {
    return String(value);
  }
  return String(value);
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
