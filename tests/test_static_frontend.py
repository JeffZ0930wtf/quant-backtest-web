from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_app_page_serves_static_frontend() -> None:
    response = TestClient(create_app()).get("/app")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert 'id="strategy-form"' in response.text


def test_static_assets_are_served() -> None:
    client = TestClient(create_app())

    js_response = client.get("/static/app.js")
    css_response = client.get("/static/styles.css")

    assert js_response.status_code == 200
    assert "javascript" in js_response.headers["content-type"]
    assert css_response.status_code == 200
    assert "text/css" in css_response.headers["content-type"]


def test_lightweight_charts_vendor_is_served() -> None:
    client = TestClient(create_app())

    response = client.get("/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js")
    metadata = client.get("/static/vendor/lightweight-charts/VENDOR.md")

    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert "LightweightCharts" in response.text
    assert metadata.status_code == 200
    assert "Version: 5.2.0" in metadata.text
    assert "Apache-2.0" in metadata.text


def test_static_frontend_does_not_break_health() -> None:
    response = TestClient(create_app()).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_index_contains_required_frontend_regions() -> None:
    html = TestClient(create_app()).get("/app").text

    assert 'value="000001"' in html
    assert "日线 / 单资产" not in html
    assert "股票代码" in html
    for expected in [
        'id="strategy-form"',
        'id="strategy-name"',
        'id="asset-input"',
        'id="start-date"',
        'id="end-date"',
        'id="run-button"',
        'id="refresh-history"',
        'id="history-list"',
        'id="result-panel"',
        'id="metrics-grid"',
        'id="equity-chart"',
        'id="trades-table"',
        'id="message"',
    ]:
        assert expected in html


def test_index_contains_screener_regions() -> None:
    html = TestClient(create_app()).get("/app").text

    for expected in [
        'id="screener-form"',
        'id="screener-date"',
        'id="screener-universe"',
        'id="screener-template"',
        'id="screener-sort-field"',
        'id="screener-limit"',
        'id="screener-run-button"',
        'id="screener-preview-button"',
        'id="screener-table"',
        'id="screener-warnings"',
        'value="mv-return-amount"',
        "市值 + 涨幅 + 成交额",
        'value="total_mv"',
        'value="avg_amount5"',
    ]:
        assert expected in html


def test_index_contains_portfolio_backtest_regions() -> None:
    html = TestClient(create_app()).get("/app").text

    for expected in [
        'id="portfolio-form"',
        'id="portfolio-strategy-name"',
        'id="portfolio-start-date"',
        'id="portfolio-end-date"',
        'id="portfolio-run-button"',
        'id="asset-contribution-cards"',
        'id="asset-contributions-table"',
        'id="positions-table"',
        'id="daily-selections-table"',
    ]:
        assert expected in html
    for removed in [
        'id="portfolio-universe"',
        'id="portfolio-max-positions"',
        'id="portfolio-max-weight"',
        'id="portfolio-cash-reserve"',
    ]:
        assert removed not in html


def test_index_contains_chart_workbench_regions() -> None:
    html = TestClient(create_app()).get("/app").text

    for expected in [
        "/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js",
        'id="chart-form"',
        'id="chart-code"',
        'id="chart-start-date"',
        'id="chart-end-date"',
        'id="chart-frequency"',
        'id="chart-adjust"',
        'id="chart-overlay-controls"',
        'id="chart-pane-count"',
        'id="chart-pane-controls"',
        'id="load-chart-button"',
        'id="chart-reset-latest"',
        'id="price-chart"',
        'id="pane-charts"',
        'id="chart-legend"',
        'id="chart-warnings"',
    ]:
        assert expected in html


def test_index_contains_sidebar_workspace_shell() -> None:
    html = TestClient(create_app()).get("/app").text

    for expected in [
        'id="workspace-nav"',
        'data-route="market"',
        'data-route="backtest"',
        'data-route="screener"',
        'data-route="chart"',
        'data-route="data"',
        'data-route="settings"',
        'id="workspace-route-message"',
        'id="workspace-market"',
        'id="workspace-backtest"',
        'id="workspace-screener"',
        'id="workspace-chart"',
        'id="workspace-data"',
        'id="workspace-settings"',
        "大盘总览",
        "数据管理",
        "系统配置",
    ]:
        assert expected in html


def test_index_contains_data_workspace_controls() -> None:
    html = TestClient(create_app()).get("/app").text

    for expected in [
        'id="data-status-grid"',
        'id="data-trade-date"',
        'id="refresh-data-status"',
        'id="sync-daily-basic-date"',
        'id="data-sync-result"',
        "同步某日全 A daily basic",
        "指定交易日",
    ]:
        assert expected in html


def test_app_js_contains_api_contract_and_frontend_guards() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "/strategy/run",
        "/backtests",
        "normalizeStockCode",
        "AbortController",
        "requestTimeoutMs: 30000",
        "historyLimit: 50",
        "MAX_CHART_POINTS = 500",
        "recordOrResponse.result || recordOrResponse",
        "DATE_PATTERN",
        ".trim()",
        "AbortError",
        "detail.map",
        "股票代码格式应为 002074 或 002074.SZ",
    ]:
        assert expected in js


def test_app_js_contains_workspace_router_contract() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "const ROUTES =",
        "WORKSPACE_CODE_PATTERN",
        "function initializeWorkspaceRouter(",
        "function parseHashRoute(",
        "function parseHashQuery(",
        "function renderActiveWorkspace(",
        "function navigateWorkspace(",
        "function applyChartHashQuery(",
        "function resizeChartWorkspace(",
        'location.hash = "#/market"',
        "#/chart?code=",
        "未知工作区",
        "renderWorkspaceRouteMessage",
    ]:
        assert expected in js


def test_app_js_contains_rendering_functions() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "function loadHistory(",
        "function runStrategy(",
        "function loadBacktest(",
        "function renderHistory(",
        "function renderResult(",
        "function renderChart(",
        "function renderTrades(",
        "function renderError(",
        "function downsampleCurve(",
        "回测运行中，暂无结果",
        "仅显示最近 50 条",
        "净值曲线已降采样显示",
    ]:
        assert expected in js


def test_app_js_contains_screener_flow() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "/screener/run",
        "/factors/preview",
        "function runScreener(",
        "function previewScreenerFactors(",
        "function buildScreenerRequest(",
        "function buildScreenerPreviewRequest(",
        "function renderScreenerResult(",
        "function renderScreenerRows(",
        "function renderScreenerWarnings(",
        "screenerRunning",
        "screenerPreviewRunning",
        "factors: template.factors",
        "return-breakout",
        "mv-return-amount",
        '{ id: "total_mv", kind: "static" }',
        '{ id: "return_pct", kind: "window", params: { window: 2 }, alias: "ret2" }',
        '{ id: "avg_amount", kind: "window", params: { window: 5 }, alias: "avg_amount5" }',
        '{ field: "total_mv", operator: ">", value: 0 }',
        '{ field: "ret2", operator: ">", value: 0 }',
        '{ field: "avg_amount5", operator: ">", value: 0 }',
        "total_mv: \"总市值\"",
        "avg_amount5: \"近 5 日均额\"",
    ]:
        assert expected in js


def test_app_js_contains_portfolio_backtest_flow() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "/portfolio-strategies",
        "/portfolio-strategies/run",
        "function loadPortfolioStrategies(",
        "function runPortfolioBacktest(",
        "function buildPortfolioBacktestRequest(",
        "function renderAssetContributions(",
        "function renderAssetContributionCard(",
        "function renderPortfolioDetails(",
        "function renderPositions(",
        "function renderDailySelections(",
        "portfolioRunning",
        "asset_contributions",
        "best_asset",
        "worst_asset",
        "daily_selections",
        "positions",
    ]:
        assert expected in js
    for removed in [
        "parseCodeList(dom.portfolioUniverse.value)",
        "portfolio-backtest/run",
        "position_limits: {",
    ]:
        assert removed not in js


def test_app_js_contains_equity_axis_rendering() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "function renderEquityAxes(",
        "function equityXScale(",
        "function equityYScale(",
        "axis-line",
        "axis-label",
        "yTicks",
        "xTicks",
    ]:
        assert expected in js


def test_app_js_contains_chart_workbench_flow() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "/chart/indicators",
        "/chart/data",
        "/data/ensure-scope",
        "CHART_HISTORY_START_DATE = \"19900101\"",
        "function loadIndicatorLibrary(",
        "function buildChartRequest(",
        "function buildChartSyncScope(",
        "function ensureChartHistory(",
        "function todayInShanghaiText(",
        "function loadChartData(",
        "function renderMarketChart(",
        "function resetChartToLatest(",
        "start_date: startDate || null",
        "end_date: endDate || null",
        "function renderCandlesticks(",
        "function renderIndicatorLines(",
        "function renderPaneCharts(",
        "function renderChartWarnings(",
        "chartLoading",
        "chartSyncing",
        "chartIndicators",
        "selectedOverlays",
        "paneSelections",
        "candles",
        "overlays",
        "panes",
    ]:
        assert expected in js


def test_app_js_contains_data_workspace_flow() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "/data/status",
        "/data/sync/daily-basic-date",
        "function loadDataStatus(",
        "function syncDailyBasicDate(",
        "function renderDataStatus(",
        "function renderDataSyncResult(",
        "dataStatusLoading",
        "dataSyncing",
        "daily_basic_file_count",
        "daily_basic_exact_date_ready_count",
        "trade_date",
    ]:
        assert expected in js


def test_app_js_contains_professional_chart_adapter() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "function renderProfessionalMarketChart(",
        "function createLightweightChart(",
        "function createChartSeries(",
        "function syncChartTimeRange(",
        "let isSyncingTimeRange = false",
        "LightweightCharts.CandlestickSeries",
        "LightweightCharts.HistogramSeries",
        "LightweightCharts.LineSeries",
        "visibleBars",
        "macd >= 0",
        "close >= open",
        "lastRequestKey",
        "JSON.stringify({",
    ]:
        assert expected in js


def test_styles_contain_responsive_workbench_rules() -> None:
    css = TestClient(create_app()).get("/static/styles.css").text

    for expected in [
        "#F7F8F3",
        "#15201B",
        "#2F6B4F",
        "#A33A2B",
        "#C7A64B",
        ".metrics-grid",
        "grid-template-columns: 1fr 1fr",
        "@media (max-width: 420px)",
        ".table-scroll",
        "overflow-x: auto",
        ".chart",
        "linear-gradient(#d7ded2 1px, transparent 1px)",
    ]:
        assert expected in css


def test_styles_contain_sidebar_workspace_rules() -> None:
    css = TestClient(create_app()).get("/static/styles.css").text

    for expected in [
        ".app-layout",
        ".workspace-sidebar",
        ".workspace-nav-item",
        ".workspace-nav-item.is-active",
        ".workspace-stage",
        ".workspace-panel",
        ".workspace-panel.is-active",
        ".market-overview-grid",
        ".status-card",
        "position: sticky",
        "overflow-x: auto",
        "@media (max-width: 780px)",
    ]:
        assert expected in css


def test_styles_contain_screener_rules() -> None:
    css = TestClient(create_app()).get("/static/styles.css").text

    for expected in [
        ".screener-form",
        ".screener-table",
        ".screener-warning-list",
        ".stock-link",
        "textarea",
        "min-width: 760px",
        "overflow-x: auto",
    ]:
        assert expected in css


def test_styles_contain_chart_workbench_rules() -> None:
    css = TestClient(create_app()).get("/static/styles.css").text

    for expected in [
        ".chart-workbench",
        ".chart-form",
        ".indicator-options",
        ".market-chart",
        ".price-chart",
        ".pane-chart",
        ".chart-legend",
        ".chart-warning-list",
        "min-height: 360px",
        "stroke: var(--negative)",
        "stroke: var(--positive)",
    ]:
        assert expected in css


def test_styles_contain_portfolio_backtest_rules() -> None:
    css = TestClient(create_app()).get("/static/styles.css").text

    for expected in [
        ".portfolio-form",
        ".asset-contribution-grid",
        ".asset-contribution-card",
        ".asset-contributions-table",
        ".portfolio-detail-grid",
        ".positions-table",
        ".daily-selections-table",
        ".compact-json",
        "min-width: 820px",
        "overflow-x: auto",
    ]:
        assert expected in css
