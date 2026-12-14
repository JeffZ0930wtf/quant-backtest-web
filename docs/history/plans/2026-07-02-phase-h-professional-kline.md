# Phase H Professional K-Line Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the individual stock chart workspace from static SVG to an interactive K-line viewer with full local daily data, latest-window default view, pan/zoom, synchronized panes, and A-share color rules.

**Architecture:** Add a local TradingView Lightweight Charts standalone vendor file under the existing static file tree, then implement a chart adapter in plain JavaScript. Extend `/chart/data` so `start_date` and `end_date` can be omitted or `null`, infer the local data range without triggering sync, and keep the current explicit-date behavior working. Render the price chart and pane charts as separate Lightweight Charts instances synchronized from the main chart only.

**Tech Stack:** FastAPI, Pydantic, DuckDB/parquet market data, plain HTML/CSS/JavaScript, TradingView Lightweight Charts v5.2.0 standalone IIFE, pytest, Ruff, bundled Node.js syntax check.

## Global Constraints

- Current development directory: `D:\Desktop\quant-backtest-web`.
- Current computer: 电脑A, hostname `LAPTOP-58T6KUHO`.
- Do not commit `.env` or real `config/settings.toml` token values.
- Vendor source: `https://unpkg.com/lightweight-charts@5.2.0/dist/lightweight-charts.standalone.production.js`.
- Vendor license: Apache-2.0 with TradingView attribution requirement; include source/version note in committed vendor metadata.
- Vendor path: `app/web/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js`.
- Script path: `/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js`.
- `/chart/data` must not auto-sync missing data in Stage H.
- `start_date` and `end_date` can be omitted or `null`, but empty strings are invalid.
- Single-asset daily A-share chart only.
- Max full-range response limit: 10000 bars.
- `close == open` uses red volume color.
- MACD histogram uses red for `macd >= 0`, green for `macd < 0`.

---

### Task 1: Vendor File And Static Contract

**Files:**
- Create: `app/web/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js`
- Create: `app/web/static/vendor/lightweight-charts/VENDOR.md`
- Modify: `app/web/static/index.html`
- Modify: `tests/test_static_frontend.py`

**Interfaces:**
- Produces: `window.LightweightCharts` available on `/app`.
- Consumes: FastAPI existing `/static` mount.

- [ ] **Step 1: Write failing static tests**

Add assertions:

```python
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
```

Add HTML script assertion:

```python
assert "/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js" in html
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py::test_lightweight_charts_vendor_is_served -p no:cacheprovider
```

Expected: 404 for missing vendor file.

- [ ] **Step 3: Add vendor files**

Download exact vendor URL:

```text
https://unpkg.com/lightweight-charts@5.2.0/dist/lightweight-charts.standalone.production.js
```

Save it to:

```text
app/web/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js
```

Create `VENDOR.md`:

```markdown
# Lightweight Charts Vendor

Package: lightweight-charts
Version: 5.2.0
Source: https://unpkg.com/lightweight-charts@5.2.0/dist/lightweight-charts.standalone.production.js
Repository: https://github.com/tradingview/lightweight-charts
License: Apache-2.0

TradingView attribution is required by the upstream project notice. The chart
workspace should keep the TradingView attribution option enabled or otherwise
display attribution in the chart page.
```

- [ ] **Step 4: Add script tag**

In `app/web/static/index.html`, before `/static/app.js`, add:

```html
<script src="/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js"></script>
```

- [ ] **Step 5: Run static test**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
```

Expected: pass.

### Task 2: `/chart/data` Optional Date Contract

**Files:**
- Modify: `app/indicators/models.py`
- Modify: `app/api/routes/chart.py`
- Test: `tests/test_chart_api.py`

**Interfaces:**
- Produces: `ChartDataRequest.start_date: DateText | None`, `end_date: DateText | None`.
- Produces: `/chart/data` infers local min/max dates when dates are missing.

- [ ] **Step 1: Write failing API tests**

Add tests:

```python
def test_chart_data_infers_local_date_range_when_dates_are_missing(tmp_path) -> None:
    data_dir = tmp_path / "data"
    _write_bars(data_dir)
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results"))))

    response = client.post(
        "/chart/data",
        json={
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "frequency": "daily",
            "adjust": "none",
            "overlays": [{"id": "ma", "params": {"windows": [2]}}],
            "panes": [{"id": "volume", "params": {}}],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["start_date"] == "20260101"
    assert payload["end_date"] == "20260104"
    assert payload["meta"]["first_trade_date"] == "20260101"
    assert payload["meta"]["latest_trade_date"] == "20260104"
```

Add missing data test:

```python
def test_chart_data_without_dates_requires_local_data(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json={
        "asset": {"asset_type": "stock", "code": "000001.SZ"},
        "frequency": "daily",
        "adjust": "none",
        "overlays": [],
        "panes": [{"id": "volume", "params": {}}],
    })

    assert response.status_code == 404
    assert response.json() == {
        "detail": "No local market data found for 000001.SZ. Please sync data first."
    }
```

Add empty string test:

```python
def test_chart_data_rejects_empty_date_strings(tmp_path) -> None:
    client = TestClient(create_app(Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))))

    response = client.post("/chart/data", json={**_chart_request(), "start_date": "", "end_date": ""})

    assert response.status_code == 422
```

- [ ] **Step 2: Run tests to verify failure**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_chart_api.py -p no:cacheprovider
```

Expected: optional date tests fail.

- [ ] **Step 3: Implement model changes**

In `ChartDataRequest`, allow nullable dates and reject empty strings with validators. Preserve `start_date <= end_date` check only when both dates exist.

- [ ] **Step 4: Implement route inference**

Add helper:

```python
def _infer_local_date_range(data: pd.DataFrame, code: str) -> tuple[str, str]:
    if data.empty or "trade_date" not in data.columns:
        msg = f"No local market data found for {code}. Please sync data first."
        raise LookupError(msg)
    dates = data["trade_date"].astype(str).sort_values()
    return dates.iloc[0], dates.iloc[-1]
```

When request dates are missing, query all local history for the asset, infer dates, then filter through the final explicit scope.

- [ ] **Step 5: Add meta fields and max bars check**

Add:

```python
"first_trade_date": actual_start_date,
"latest_trade_date": actual_end_date,
"visible_bars_hint": min(max(len(data), 60), 140),
```

If `len(data) > 10000`, return status `413`.

- [ ] **Step 6: Run API tests**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_chart_api.py -p no:cacheprovider
```

Expected: pass.

### Task 3: Chart Page Request Without Required Dates

**Files:**
- Modify: `app/web/static/index.html`
- Modify: `app/web/static/app.js`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Produces: chart form dates become optional in UI.
- Produces: `buildChartRequest()` omits invalid empty dates but rejects empty strings only if user sends explicit invalid strings.

- [ ] **Step 1: Write static tests**

Assert:

```python
assert "chart-reset-latest" in html
assert "function buildChartRequest(" in js
assert "start_date: startDate || null" in js
assert "end_date: endDate || null" in js
assert "function resetChartToLatest(" in js
```

- [ ] **Step 2: Run static test to verify failure**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
```

Expected: failure for missing reset and nullable date request logic.

- [ ] **Step 3: Update HTML**

Add a reset button near chart load:

```html
<button id="chart-reset-latest" class="ghost-button" type="button">回到最新</button>
```

- [ ] **Step 4: Update JS request builder**

Change chart request:

```javascript
const startDate = dom.chartStartDate.value.trim();
const endDate = dom.chartEndDate.value.trim();
if ((startDate && !DATE_PATTERN.test(startDate)) || (endDate && !DATE_PATTERN.test(endDate))) {
  throw new Error("图表日期格式应为 YYYYMMDD，例如 20260131；留空表示本地全量日线");
}
```

Return:

```javascript
start_date: startDate || null,
end_date: endDate || null,
```

- [ ] **Step 5: Add reset handler**

Bind:

```javascript
dom.chartResetLatest.addEventListener("click", resetChartToLatest);
```

Implement a placeholder `resetChartToLatest()` that delegates to the chart adapter once Task 4 exists.

### Task 4: Lightweight Charts Adapter

**Files:**
- Modify: `app/web/static/app.js`
- Modify: `app/web/static/styles.css`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes: `/chart/data` response with candles, overlays, panes.
- Produces: `renderProfessionalMarketChart(data)`, `createChartSeries()`, `syncChartTimeRange()`, `resetChartToLatest()`.

- [ ] **Step 1: Write static tests**

Assert JS contains:

```python
for expected in [
    "function renderProfessionalMarketChart(",
    "function createLightweightChart(",
    "function syncChartTimeRange(",
    "let isSyncingTimeRange = false",
    "LightweightCharts.CandlestickSeries",
    "LightweightCharts.HistogramSeries",
    "LightweightCharts.LineSeries",
    "resetChartToLatest",
    "visibleBars",
    "macd >= 0",
    "close >= open",
]:
    assert expected in js
```

- [ ] **Step 2: Run static test to verify failure**

Run static tests and expect failure.

- [ ] **Step 3: Replace SVG market render path**

In `renderMarketChart(data)`, if `window.LightweightCharts` exists, call:

```javascript
renderProfessionalMarketChart(data);
return;
```

Keep current SVG renderer as fallback.

- [ ] **Step 4: Implement chart lifecycle**

Maintain:

```javascript
STATE.professionalCharts = {
  price: null,
  panes: [],
  series: [],
};
```

Destroy old charts before rendering new data.

- [ ] **Step 5: Implement price chart**

Use:

```javascript
const candleSeries = priceChart.addSeries(LightweightCharts.CandlestickSeries, {
  upColor: "#A33A2B",
  downColor: "#2F6B4F",
  borderUpColor: "#A33A2B",
  borderDownColor: "#2F6B4F",
  wickUpColor: "#A33A2B",
  wickDownColor: "#2F6B4F",
});
```

Map candles:

```javascript
{ time: "2024-01-02", open, high, low, close }
```

- [ ] **Step 6: Implement overlays**

For each line series point, map:

```javascript
{ time: toIsoDate(point.trade_date), value: Number(point.value) }
```

- [ ] **Step 7: Implement panes**

Create a chart per pane. Use histogram for `bar`/`histogram`, line series for `line`.

For volume color:

```javascript
color: candle.close >= candle.open ? "#A33A2B" : "#2F6B4F"
```

For MACD histogram color:

```javascript
color: value >= 0 ? "#A33A2B" : "#2F6B4F"
```

- [ ] **Step 8: Implement time synchronization**

Subscribe only from price chart:

```javascript
let isSyncingTimeRange = false;
priceChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
  syncChartTimeRange(range);
});
```

Guard recursion using `isSyncingTimeRange`.

- [ ] **Step 9: Implement latest window**

Compute:

```javascript
const visibleBars = Math.max(60, Math.min(140, Math.floor(containerWidth / 8)));
```

Set latest visible logical range so the last bar is visible.

- [ ] **Step 10: Run static tests and JS check**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
& 'C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' --check app\web\static\app.js
```

Expected: pass.

### Task 5: Verification, Browser Smoke, Log

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Produces: verified Stage H implementation and updated log.

- [ ] **Step 1: Run full tests**

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check --no-cache
git diff --check
```

Expected: pass, allowing CRLF warnings only.

- [ ] **Step 2: Start website**

Start FastAPI on `127.0.0.1:8000`, verify `/health` and `/app`.

- [ ] **Step 3: Manual browser checks**

Open:

```text
http://127.0.0.1:8000/app#/chart
```

Check:

- Vendor script loads.
- K-line chart renders through Lightweight Charts.
- Volume colors follow candle color.
- MACD positive/negative colors are red/green.
- Reset latest button works.
- Switching away and back to chart does not duplicate charts.

- [ ] **Step 4: Update development log**

Add to 2026-07-02 entry:

```text
- 阶段 H：引入 Lightweight Charts v5.2.0 本地 vendor 文件。
- `/chart/data` 支持省略日期并按本地数据推断全量日线范围，无本地数据时返回清晰错误。
- 个股 K 线页升级为可拖动/缩放的专业图表，主图与副图时间轴同步。
```
