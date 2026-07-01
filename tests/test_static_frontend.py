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
        'id="screener-table"',
        'id="screener-warnings"',
    ]:
        assert expected in html


def test_index_contains_portfolio_backtest_regions() -> None:
    html = TestClient(create_app()).get("/app").text

    for expected in [
        'id="portfolio-form"',
        'id="portfolio-universe"',
        'id="portfolio-start-date"',
        'id="portfolio-end-date"',
        'id="portfolio-max-positions"',
        'id="portfolio-max-weight"',
        'id="portfolio-cash-reserve"',
        'id="portfolio-run-button"',
        'id="positions-table"',
        'id="daily-selections-table"',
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
        "function runScreener(",
        "function buildScreenerRequest(",
        "function renderScreenerResult(",
        "function renderScreenerWarnings(",
        "screenerRunning",
        "field_ref",
        "ma2",
        "ma3",
        "ma2-gt-ma3",
    ]:
        assert expected in js


def test_app_js_contains_portfolio_backtest_flow() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "/portfolio-backtest/run",
        "function runPortfolioBacktest(",
        "function buildPortfolioBacktestRequest(",
        "function renderPortfolioDetails(",
        "function renderPositions(",
        "function renderDailySelections(",
        "portfolioRunning",
        "position_limits",
        "daily_selections",
        "positions",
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


def test_styles_contain_portfolio_backtest_rules() -> None:
    css = TestClient(create_app()).get("/static/styles.css").text

    for expected in [
        ".portfolio-form",
        ".portfolio-detail-grid",
        ".positions-table",
        ".daily-selections-table",
        ".compact-json",
        "min-width: 820px",
        "overflow-x: auto",
    ]:
        assert expected in css
