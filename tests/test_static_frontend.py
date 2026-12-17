"""Served static-shell contract for the six workspace frontend."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def _page() -> str:
    return _client().get("/app").text


def test_app_serves_six_workspaces_and_current_static_build() -> None:
    client = _client()
    response = client.get("/app")
    html = response.text

    assert response.status_code == 200
    assert 'lang="zh-CN"' in html
    build = html.split('name="qbw-build" content="', 1)[1].split('"', 1)[0]
    assert build == "20261216b"
    assert 'id="theme-toggle"' in html
    for asset in ("styles.css", "backtest.css", "experiments.css", "strategies.css", "workspaces.css", "consolidation.js", "app.js"):
        assert f"/static/{asset}?v={build}" in html
        assert client.get(f"/static/{asset}").status_code == 200
    assert f'const BUILD = "{build}";' in client.get("/static/app.js").text
    assert html.index("/static/consolidation.js") < html.index("/static/app.js")
    for route in ("market", "backtest", "strategies", "screen", "data", "settings"):
        assert f'data-route="{route}"' in html
        assert f'id="workspace-{route}"' in html
        assert f'data-workspace="{route}"' in html
    assert 'id="workspace-portfolio"' not in html


def test_static_assets_and_local_chart_library_are_served() -> None:
    client = _client()
    for path, content_type in (
        ("/static/app.js", "javascript"),
        ("/static/consolidation.js", "javascript"),
        ("/static/styles.css", "text/css"),
        ("/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js", "javascript"),
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert content_type in response.headers["content-type"]
    vendor = client.get("/static/vendor/lightweight-charts/VENDOR.md")
    assert vendor.status_code == 200
    assert "Apache-2.0" in vendor.text


def test_market_workspace_keeps_charts_indicators_and_asset_data() -> None:
    html = _page()
    for control in (
        "market-form", "market-asset", "market-start", "market-end", "market-adjust",
        "market-ma", "market-boll", "market-load", "market-error", "market-price-chart",
        "market-pane-count", "market-overlay-panel", "market-pane-stack", "market-range",
    ):
        assert f'id="{control}"' in html
    assert "stock:000001.SZ" in html
    assert 'id="market-volume-chart"' not in html
    assert 'id="market-pane-volume"' not in html
    assert 'code: "000852.SH", label: "中证1000"' in _client().get("/static/app.js").text
    assert "etf:512100.SH" in html


def test_backtest_has_one_history_with_result_reuse_compare_and_mark_only_positions() -> None:
    client = _client()
    html = client.get("/app").text
    js = client.get("/static/app.js").text
    module = client.get("/static/consolidation.js").text
    for control in (
        "backtest-form", "bt-strategy", "bt-asset", "bt-params", "bt-params-json", "bt-run",
        "bt-general-title", "bt-strategy-title", "bt-engine-title", "bt-engine-settings", "bt-engine-status", "bt-engine-refresh", "bt-engine-load-default",
        "bt-commission-bps", "bt-fixed-fee", "bt-min-commission", "bt-stamp-duty-bps", "bt-lot-size", "bt-allow-fractional",
        "bt-fee-mode", "bt-fee-schedule-rows", "bt-fee-add-row", "bt-insufficient-cash", "bt-settlement",
        "bt-missing-bar", "bt-zero-volume", "bt-missing-volume", "bt-terminal",
        "bt-summary", "bt-metrics", "bt-equity-chart", "bt-drawdown-chart", "bt-trades-table",
        "bt-open-positions", "bt-open-positions-body", "history-table", "history-body", "history-hint",
        "bt-task-progress", "bt-task-progress-status", "bt-task-progress-bar", "bt-task-progress-detail", "bt-task-stop", "bt-task-retry",
        "consolidation-compare", "con-compare-run", "con-replay-check", "con-replay-run",
        "bt-panel-run", "bt-panel-history", "bt-panel-result", "bt-panel-compare",
        "history-sort", "history-strategy", "history-favorites", "history-note-dialog", "history-picked",
        "history-compare", "con-show-all", "con-settings-table", "con-compare-chart",
    ):
        assert f'id="{control}"' in html
    assert 'id="bt-asset" name="universe" value=""' in html
    assert 'data-history-reuse=' in js
    assert 'data-history-task-reuse=' in js
    assert "snapshot.request || snapshot.effective_request" in js
    assert "function reuseHistoryRecord(" in js
    assert 'api("/backtest/prepare"' in js
    assert "expected_source_hash" in js
    assert 'id="bt-run" type="submit" disabled>运行回测' in html
    assert "策略分账由所选源码决定" in html
    assert "execution_param_keys" not in js
    assert "strategyExecutionParamKeys" not in js
    assert "STRATEGY_TEMPLATE" not in js
    assert 'api("/settings/engine-environment"' in js
    assert "strategies/template/source?key=" in js
    assert 'api("/backtests?workspace=true")' in js
    assert 'api("/tasks?kind=backtest&limit=100")' in js
    assert 'state.api("/backtests/compare"' in module
    assert 'state.api(`/backtests/${encodeURIComponent(ids[0])}/replay`' in module
    assert 'state.callbacks.runBacktestTask' in module
    assert 'data-task-cancel=' in js
    assert 'async function waitForBacktestTask(' in js
    assert "复现的旧记录不能绕过后端限制" in module
    assert "未实现盈亏" in js
    assert "未平仓头寸保留" in html


def test_strategy_repository_is_one_editable_decision_strategy_list() -> None:
    html = _page()
    js = _client().get("/static/app.js").text
    for control in (
        "strategies-list", "strategies-empty", "strategies-refresh", "strategy-new", "strategy-key",
        "strategy-label", "strategy-source", "strategy-save",
        "strategy-save-as-dialog", "strategy-save-as-form", "strategy-save-as-key", "strategy-save-as-label",
        "strategy-validate", "strategy-go-backtest", "strategy-delete", "strategy-fullscreen",
    ):
        assert f'id="{control}"' in html
    for retired in ("strategies-builtin", "strategies-user", "內置（只讀）", "consolidation-config-create"):
        assert retired not in html
    assert 'api(`/strategies/template/source?key=${encodeURIComponent(key)}`' in js
    assert "from app.backtest.strategy import DecisionStrategy" not in js
    assert "async function saveStrategy()" in js
    assert "function goToStrategyBacktest()" in js
    for retired in ("strategy-run", "strategy-universe", "strategy-start", "strategy-end"):
        assert f'id="{retired}"' not in html
    assert "async function submitStrategyClone(event)" in js
    assert "const body = { source, key }" in js
    assert "body: { key, source: validated.source }" in js
    assert "item.requirements" in js
    assert 'requirements.universe === "all_a"' in js
    assert "state.universeDrafts[previousUniverseKey] = assetInput.value" in js
    assert "PresetStrategy" not in js
    assert "from app.strategy.api import Strategy" not in js


def test_screen_is_expression_only_with_saved_plan_history_and_backtest_handoff() -> None:
    client = _client()
    html = client.get("/app").text
    app_js = client.get("/static/app.js").text
    module = client.get("/static/consolidation.js").text
    for control in (
        "screen-expression", "screen-asof", "screen-universe", "screen-custom", "screen-order",
        "screen-examples", "screen-run", "screen-to-backtest", "screen-table", "screen-body",
        "con-screen-plan-save", "con-screen-plan-load", "con-screen-plan-run", "con-screen-plan-send-backtest",
        "con-screen-history-refresh", "con-screen-history-table", "con-screen-history-body",
        "screen-tab-expression", "screen-tab-plans", "screen-tab-history", "screen-latest-date",
    ):
        assert f'id="{control}"' in html
    for retired in ("screen-preset", "screen-to-strategy", "con-screen-factor-controls", "con-screen-factors", "con-screen-mode"):
        assert retired not in html
    assert "function screenBody()" in app_js
    assert "function renderScreenResult(data)" in app_js
    assert "function sendScreenCandidatesToBacktest" in app_js
    assert 'api("/screen/presets"' not in app_js
    assert "data-preset" not in app_js
    assert 'state.api("/screen/plans"' in module
    assert 'state.api("/tasks?kind=screen&limit=100")' in module
    assert 'state.api(`/screen/results/${encodeURIComponent(screenId)}`)' in module
    assert "sendScreenCandidatesToBacktest(state.currentScreenAssets.slice())" in module
    for retired_route in ("/factors", "/signals/", "/strategy-configurations", "/strategy-catalog"):
        assert retired_route not in module


def test_data_management_and_settings_remain_available_without_signal_binding() -> None:
    html = _page()
    module = _client().get("/static/consolidation.js").text
    for control in (
        "data-form", "data-start", "data-end", "data-assets", "data-availability-table",
        "data-sync-table", "data-cov-table", "consolidation-maintenance", "con-maintenance-submit",
        "con-maintenance-refresh", "con-maintenance-result", "settings-refresh", "settings-cards",
        "settings-config", "settings-save", "settings-test", "settings-engine-environment",
        "settings-env-status", "settings-env-refresh", "settings-env-save", "settings-env-fixed-fee",
        "settings-env-min-commission", "settings-env-fee-schedule-rows",
        "settings-developer-cards",
    ):
        assert f'id="{control}"' in html
    assert 'id="consolidation-signal-binding"' not in html
    assert 'id="consolidation-signals"' not in html
    assert 'state.api("/data/maintenance/jobs"' in module
    assert "data/maintenance/runs/${encodeURIComponent" in module
    assert 'state.api("/tasks?kind=data_update&limit=10")' in module
    assert "refreshData()" in module
    assert "<code>/settings/engine-environment</code>" in html
    health = _client().get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"


def test_static_frontend_has_no_retired_panels_or_dead_styles() -> None:
    client = _client()
    html = client.get("/app").text
    js = client.get("/static/app.js").text
    module = client.get("/static/consolidation.js").text
    css = client.get("/static/styles.css").text
    for retired in (
        "consolidation-backtest-configuration", "consolidation-tasks", "consolidation-config-create",
        "consolidation-signals", "consolidation-signal-binding", "con-task-detail", "con-screen-factors",
    ):
        assert retired not in html
    for retired in ("/strategy-configurations", "/signals/", "/screen/presets", "/factors"):
        assert retired not in js
        assert retired not in module
    for dead_selector in (".strategy-group", "#con-screen-factors", "#con-task-detail", "#con-signal-explanation"):
        assert dead_selector not in css
    for active_style in ("--bg:", "--accent:", ".table-scroll", ".metric-grid", ".chart-lg", ".strategy-item", ".code-editor", "[hidden]"):
        assert active_style in css
