"""Static frontend contract tests.

These tests keep the browser shell and ``app.js`` wired to the FastAPI routes
that the UI actually calls.  They intentionally do not need market data.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def _app_html() -> str:
    return TestClient(create_app()).get("/app").text


def test_app_page_serves_static_frontend() -> None:
    response = TestClient(create_app()).get("/app")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert 'lang="zh-CN"' in response.text
    assert 'id="workspace-market"' in response.text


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
    payload = response.json()
    assert payload["status"] == "ok"
    assert "app" in payload
    assert "env" in payload


def test_page_has_six_workspaces_and_navigation() -> None:
    html = _app_html()

    for route in ("market", "backtest", "strategies", "screener", "data", "settings"):
        assert f'data-route="{route}"' in html
        assert f'id="workspace-{route}"' in html
        assert f'data-workspace="{route}"' in html

    for label in ("行情", "回测", "策略", "选股", "数据管理", "设置"):
        assert label in html

    # 单标的回测与组合回测已合并成一个「回测」入口，独立的策略工作区取而代之
    assert 'data-route="portfolio"' not in html
    assert 'id="workspace-portfolio"' not in html
    assert "组合回测" not in html
    assert "单标的回测" not in html
    assert 'id="pf-' not in html


def test_market_workspace_controls() -> None:
    html = _app_html()

    for expected in [
        'id="market-form"',
        'id="market-asset"',
        "stock:000001.SZ",
        "index:000852.SH",
        "etf:512100.SH",
        'id="market-start"',
        'id="market-end"',
        'id="market-adjust"',
        'id="market-ma"',
        'id="market-boll"',
        'id="market-load"',
        'id="market-error"',
        'id="market-loading"',
        'id="market-price-chart"',
        'id="market-volume-chart"',
        'id="market-warnings"',
        'id="market-range"',
        'id="market-overlay-panel"',
        'id="market-pane-panel"',
        'id="market-custom-count"',
        "/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js",
    ]:
        assert expected in html


def test_backtest_workspace_has_contract_result_regions() -> None:
    html = _app_html()

    for expected in [
        'id="backtest-form"',
        'id="bt-strategy"',
        'id="bt-strategy-source"',
        'id="bt-strategy-desc"',
        'id="bt-asset"',
        'id="bt-start"',
        'id="bt-end"',
        'id="bt-adjust"',
        'id="bt-initial-cash"',
        'id="bt-params"',
        'id="bt-params-json"',
        'id="bt-run"',
        'id="bt-error"',
        'id="bt-loading"',
        'id="bt-summary"',
        'id="bt-metrics"',
        'id="bt-missing-note"',
        'id="bt-curve-range"',
        'id="bt-equity-chart"',
        'id="bt-equity-meta"',
        'id="bt-drawdown-chart"',
        'id="bt-trades-table"',
        'id="bt-trades-body"',
        'id="bt-trade-count"',
        'id="bt-payload-json"',
        'id="bt-warnings"',
        'id="history-table"',
        'id="history-body"',
        "净值曲线",
        "回撤曲线",
        "成交明细",
        "平仓盈亏",
    ]:
        assert expected in html

    # 合并后的回测入口：一个标的输入框吃多个标的，日期可选（留空走本地全区间）
    assert 'id="bt-asset"' in html
    assert "留空取本地起点" in html
    assert "留空取本地最新" in html

    assert "<details" in html
    assert "payload" in html.lower()


def test_strategies_workspace_controls() -> None:
    html = _app_html()

    for expected in [
        'id="workspace-strategies"',
        'id="strategies-refresh"',
        'id="strategy-new"',
        'id="strategies-builtin"',
        'id="strategies-user"',
        'id="strategies-empty"',
        'id="strategies-hint"',
        'id="strategy-current"',
        'id="strategy-sub"',
        'id="strategy-save"',
        'id="strategy-validate"',
        'id="strategy-run"',
        'id="strategy-delete"',
        'id="strategy-key"',
        'id="strategy-universe"',
        'id="strategy-start"',
        'id="strategy-end"',
        'id="strategy-editor"',
        'id="strategy-lines"',
        'id="strategy-source"',
        'id="strategy-error"',
        'id="strategy-warnings"',
        'id="strategy-preview"',
        'id="strategy-note"',
        "内置（只读）",
        "我的策略",
        "GET /strategies",
        "PUT /strategies/{key}",
        "POST /strategies/validate",
        "POST /backtest/run",
    ]:
        assert expected in html

    # 代码编辑器是 textarea + 行号栏（无第三方编辑器依赖）
    assert '<textarea class="code-input" id="strategy-source"' in html
    assert 'class="code-gutter" id="strategy-lines"' in html


def test_portfolio_workspace_is_gone() -> None:
    html = _app_html()

    # 组合回测工作区已合并进「回测」，相关 DOM 必须彻底移除
    for gone in [
        'id="portfolio-form"',
        'id="pf-strategy"',
        'id="pf-start"',
        'id="pf-run"',
        'id="pf-metrics"',
        'id="pf-equity-chart"',
        'id="pf-positions-table"',
        'id="pf-trades-table"',
        'id="pf-payload-json"',
        'id="pf-warnings"',
    ]:
        assert gone not in html
    assert 'data-route="portfolio"' not in html


def test_screener_workspace_controls() -> None:
    html = _app_html()

    for expected in [
        'id="screener-form"',
        'id="sc-date"',
        'id="sc-template"',
        'id="sc-limit"',
        'id="sc-universe"',
        'id="sc-run"',
        'id="sc-preview"',
        'id="sc-error"',
        'id="sc-summary"',
        'id="sc-warnings"',
        'id="sc-table"',
        'id="sc-thead"',
        'id="sc-tbody"',
        'id="sc-empty"',
    ]:
        assert expected in html


def test_data_workspace_controls() -> None:
    html = _app_html()

    for expected in [
        'id="data-form"',
        'id="data-start"',
        'id="data-end"',
        'id="data-trade-date"',
        'id="data-assets"',
        'id="data-refresh"',
        'id="data-availability"',
        'id="data-ensure"',
        'id="data-error"',
        'id="data-cards"',
        'id="data-availability-table"',
        'id="data-sync-table"',
        'id="data-health-badge"',
    ]:
        assert expected in html


def test_settings_workspace_controls() -> None:
    html = _app_html()

    for expected in [
        'id="settings-refresh"',
        'id="settings-cards"',
        'id="settings-error"',
        "GET /health",
        "POST /strategy/run",
        "/data/status",
    ]:
        assert expected in html


def test_index_uses_local_vendor_only() -> None:
    html = _app_html()

    assert "https://" not in html
    assert "http://" not in html
    assert "/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js" in html
    assert "/static/app.js" in html
    assert "/static/styles.css" in html


def test_styles_define_dark_theme_and_scrollable_tables() -> None:
    css = TestClient(create_app()).get("/static/styles.css").text

    for expected in [
        "--bg:",
        "--text:",
        "--accent:",
        "tabular-nums",
        ".table-scroll",
        ".metric-grid",
        ".chart-lg",
        "[hidden]",
        "position: sticky",
        "@media",
        ".param-grid",
        ".strategy-item",
        ".code-editor",
        ".code-gutter",
        ".code-input",
        "tab-size",
        ".error-list",
    ]:
        assert expected in css


def test_js_wires_every_backend_endpoint() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for endpoint in [
        "/health",
        "/strategies",
        "/backtest/run",
        "/strategies/validate",
        "/backtests",
        "/chart/data",
        "/chart/indicators",
        "/screener/run",
        "/factors/preview",
        "/data/status",
        "/data/sync-runs",
        "/data/availability",
        "/data/ensure-scope",
        "/data/history/query",
        "/assets/catalog",
        "/settings",
    ]:
        assert f'"{endpoint}' in js or f"{endpoint}\"" in js

    # 联想接口用模板字符串拼 query，用纯子串断言
    assert "assets/search?q=" in js

    for method in ("GET", "POST", "PUT", "DELETE"):
        assert method in js

    # 旧的组合回测接口必须从页面脚本里彻底消失
    assert "/portfolio-strategies" not in js
    assert "/portfolio-backtest" not in js


def test_js_ships_strategy_editor_and_route_merge() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "from app.strategy.api import Strategy",
        "def on_bar(self, ctx):",
        'key = "my_strategy"',
        "ctx.target_weights({asset: 1.0})",
        "ctx.close_all(reason=",
        "[a-z][a-z0-9_-]{1,39}",
        "setRangeText",
        "readOnly",
        "window.confirm",
        "window.prompt",
        "error-list",
        "strategy-source",
        "strategy-lines",
        "syncEditorScroll",
        "updateStrategyLines",
        "bindCodeEditor",
        "renderStrategyList",
    ]:
        assert expected in js

    # 旧 #/portfolio 路由被合并到 #/backtest
    assert "ROUTE_ALIASES" in js
    assert 'portfolio: "backtest"' in js
    assert "history.replaceState" in js


def test_js_formats_contract_metrics_and_errors() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for metric in [
        "total_return",
        "cagr",
        "max_drawdown",
        "sharpe",
        "sortino",
        "calmar",
        "volatility",
        "exposure",
        "turnover",
        "trade_count",
        "win_rate",
        "avg_trade_return",
        "profit_factor",
    ]:
        assert metric in js

    assert "equity_curve" in js
    assert "drawdown" in js
    assert "fee" in js
    assert "reason" in js
    assert "pnl" in js
    assert "universe" in js
    assert "detail" in js
    assert "AbortController" in js
    assert "LightweightCharts" in js
    assert "CandlestickSeries" in js
    assert "HistogramSeries" in js


def test_js_has_graceful_degradation_and_clear_states() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "asset_type must be stock",
        "/data/history/query",
        "adjust must be none",
        "内置回退",
        "暂无",
        "加载失败",
        "正在加载",
        "HTTP ",
    ]:
        assert expected in js


def test_screen_workspace_markup_and_wiring() -> None:
    client = TestClient(create_app())
    html = client.get("/app").text
    js = client.get("/static/app.js").text

    # 导航与工作区容器
    assert 'id="workspace-screen"' in html
    assert 'data-workspace="screen"' in html
    assert 'data-route="screen"' in html
    assert 'href="#/screen"' in html
    assert ">选股<" in html

    # 表单、按钮、结果区共 16 个 id
    for element_id in [
        "screen-expression",
        "screen-asof",
        "screen-universe",
        "screen-custom",
        "screen-order",
        "screen-progress",
        "screen-progress-bar",
        "screen-exclude-st",
        "screen-exclude-suspended",
        "screen-tradable",
        "screen-run",
        "screen-examples",
        "screen-to-strategy",
        "screen-summary",
        "screen-warnings",
        "screen-table",
        "screen-empty",
    ]:
        assert f'id="{element_id}"' in html

    # 前端函数与接口
    for function_name in [
        "screenBody",
        "loadScreenFields",
        "renderScreenResult",
        "runScreen",
        "applyScreenExample",
        "toStrategyTemplate",
    ]:
        assert f"function {function_name}" in js

    assert "/screen/run" in js
    assert "/screen/jobs" in js
    assert "/screen/fields" in js
    assert 'showRoute("strategies")' in js
    assert "ctx.screen(" in js
    assert "ctx.allocate(" in js
    assert "ctx.target_weights(" in js

def test_screen_preset_selector_present() -> None:
    client = TestClient(create_app())
    html = client.get("/app").text
    for ident in ("screen-preset", "screen-preset-hint"):
        assert f'id="{ident}"' in html, f"缺少选股规则控件 {ident}"
    js = client.get("/static/app.js").text
    for token in ("loadScreenPresets", "applyScreenPreset", "/screen/presets"):
        assert token in js, f"app.js 缺少 {token}"


def test_screen_board_filters_present() -> None:
    client = TestClient(create_app())
    html = client.get("/app").text
    for ident in ("screen-board-main", "screen-board-chinext", "screen-board-star", "screen-board-bse"):
        assert f'id="{ident}"' in html, f"缺少板块勾选框 {ident}"
    js = client.get("/static/app.js").text
    assert "function screenBoards(" in js
    assert "board_summary" in js


def test_data_coverage_panel_and_wiring() -> None:
    client = TestClient(create_app())
    html = client.get("/app").text
    for ident in (
        "data-cov-panel",
        "data-cov-table",
        "data-cov-body",
        "data-cov-summary",
        "data-cov-q",
        "data-cov-type",
        "data-cov-more",
        "data-cov-count",
        "data-cov-search",
        "data-cov-rebuild",
    ):
        assert f'id="{ident}"' in html, f"缺少入库区间界面元素 {ident}"
    js = client.get("/static/app.js").text
    for name in ("loadDataCoverage", "renderDataCoverage", "dataCovQuery"):
        assert f"function {name}(" in js, f"缺少函数 {name}"
    assert "/data/coverage" in js


def test_data_status_shows_expected_denominator() -> None:
    """/data/status 的 expected_count 要显示在健康度卡片里，否则分母口径不可见。"""
    from fastapi.testclient import TestClient

    from app.main import create_app

    client = TestClient(create_app())
    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "data.expected_count" in script.text
    assert "应有" in script.text
