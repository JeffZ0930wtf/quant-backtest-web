# Phase G Frontend Workspaces Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reorganize `/app` into a sidebar-driven workspace shell with separate pages for market overview, backtest, screener, chart, data management, and settings.

**Architecture:** Keep the existing static HTML/CSS/JS stack and add a hash router on top of it. Move existing DOM regions into one unique workspace each, keep existing element IDs stable, and preserve all current API semantics. Stage G does not change `/chart/data`, does not add Lightweight Charts, and does not replace the current SVG chart renderer.

**Tech Stack:** FastAPI static files, plain HTML/CSS/JavaScript, pytest static assertions, Ruff, bundled Node.js syntax check.

## Global Constraints

- Current development directory: `D:\Desktop\quant-backtest-web`.
- Current computer: 电脑A, hostname `LAPTOP-58T6KUHO`.
- Do not commit `.env` or real `config/settings.toml` token values.
- Stage G does not modify backend API semantics.
- Stage G does not introduce a frontend build chain.
- Stage G does not introduce Lightweight Charts.
- Stage G must preserve existing DOM IDs and must not duplicate IDs.
- `/app` without a hash must set `location.hash = "#/market"`.
- Unknown routes must show a warning and rewrite to `#/market`.
- `#/chart?code=000001.SZ` affects only the chart workspace.

---

### Task 1: Workspace Static Contract Tests

**Files:**
- Modify: `tests/test_static_frontend.py`

**Interfaces:**
- Consumes: `/app`, `/static/app.js`, `/static/styles.css`.
- Produces: failing assertions that define the stage G static frontend contract.

- [ ] **Step 1: Write the failing test**

Add tests that assert:

```python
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
        'id="workspace-market"',
        'id="workspace-backtest"',
        'id="workspace-screener"',
        'id="workspace-chart"',
        'id="workspace-data"',
        'id="workspace-settings"',
        'id="workspace-route-message"',
    ]:
        assert expected in html
```

Add JS contract assertions for:

```python
for expected in [
    "const ROUTES =",
    "function initializeWorkspaceRouter(",
    "function parseHashRoute(",
    "function parseHashQuery(",
    "function renderActiveWorkspace(",
    "function navigateWorkspace(",
    'location.hash = "#/market"',
    "WORKSPACE_CODE_PATTERN",
    "#/chart?code=",
    "resizeChartWorkspace",
]:
    assert expected in js
```

Add CSS contract assertions for:

```python
for expected in [
    ".app-layout",
    ".workspace-sidebar",
    ".workspace-panel",
    ".workspace-panel.is-active",
    ".workspace-nav-item.is-active",
    ".market-overview-grid",
    ".status-card",
    "@media (max-width: 780px)",
    "overflow-x: auto",
]:
    assert expected in css
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
```

Expected: failures for missing sidebar workspace HTML, router JS, and workspace CSS.

- [ ] **Step 3: Do not implement yet**

Proceed to Task 2 after red test output confirms the missing behavior.

### Task 2: HTML Workspace Shell

**Files:**
- Modify: `app/web/static/index.html`

**Interfaces:**
- Consumes: existing forms and panels by ID.
- Produces: sidebar shell and six workspace containers with each existing ID present exactly once.

- [ ] **Step 1: Move layout into workspaces**

Replace the current two-column `main.workspace` layout with:

```html
<main class="app-layout">
  <nav id="workspace-nav" class="workspace-sidebar" aria-label="工作区导航">
    <a class="workspace-nav-item" href="#/market" data-route="market">大盘总览</a>
    <a class="workspace-nav-item" href="#/backtest" data-route="backtest">策略回测</a>
    <a class="workspace-nav-item" href="#/screener" data-route="screener">条件选股</a>
    <a class="workspace-nav-item" href="#/chart" data-route="chart">个股 K 线</a>
    <a class="workspace-nav-item" href="#/data" data-route="data">数据管理</a>
    <a class="workspace-nav-item" href="#/settings" data-route="settings">系统配置</a>
  </nav>
  <section class="workspace-stage">
    <div id="message" class="message" hidden></div>
    <div id="workspace-route-message" class="message message-info" hidden></div>
    <section id="workspace-market" class="workspace-panel"></section>
    <section id="workspace-backtest" class="workspace-panel"></section>
    <section id="workspace-screener" class="workspace-panel"></section>
    <section id="workspace-chart" class="workspace-panel"></section>
    <section id="workspace-data" class="workspace-panel"></section>
    <section id="workspace-settings" class="workspace-panel"></section>
  </section>
</main>
```

- [ ] **Step 2: Populate market workspace**

Add a first-version market overview with:

```html
<section class="panel">
  <div class="panel-heading">
    <h2>大盘总览</h2>
    <span class="panel-note">market overview</span>
  </div>
  <div class="market-overview-grid">
    <div class="status-card"><span>上证指数</span><strong>待接入</strong></div>
    <div class="status-card"><span>深证成指</span><strong>待接入</strong></div>
    <div class="status-card"><span>创业板指</span><strong>待接入</strong></div>
    <div class="status-card"><span>数据状态</span><strong>读取本地配置</strong></div>
  </div>
</section>
```

- [ ] **Step 3: Move existing regions**

Move:

```text
portfolio-form, strategy-form, history-panel, result-panel, equity-chart panel,
trades-table panel, positions-table panel, daily-selections-table panel, diagnostics
```

into `workspace-backtest`.

Move:

```text
screener-form, screener-result-panel
```

into `workspace-screener`.

Move:

```text
chart-form, chart-workbench
```

into `workspace-chart`.

Add simple data and settings panels into `workspace-data` and `workspace-settings`.

- [ ] **Step 4: Verify no duplicate IDs**

Run a quick static inspection mentally and then with tests. The following IDs must appear once:

```text
result-panel
history-panel
chart-workbench
screener-result-panel
equity-chart
message
```

### Task 3: Hash Router JavaScript

**Files:**
- Modify: `app/web/static/app.js`

**Interfaces:**
- Consumes: `workspace-nav`, `workspace-*` panels, `chart-code`, existing chart loading functions.
- Produces: `initializeWorkspaceRouter()`, `parseHashRoute()`, `parseHashQuery()`, `renderActiveWorkspace()`, `navigateWorkspace()`, `resizeChartWorkspace()`.

- [ ] **Step 1: Add route constants**

Add near the top:

```javascript
const ROUTES = {
  market: { label: "大盘总览", panelId: "workspace-market" },
  backtest: { label: "策略回测", panelId: "workspace-backtest" },
  screener: { label: "条件选股", panelId: "workspace-screener" },
  chart: { label: "个股 K 线", panelId: "workspace-chart" },
  data: { label: "数据管理", panelId: "workspace-data" },
  settings: { label: "系统配置", panelId: "workspace-settings" },
};

const WORKSPACE_CODE_PATTERN = /^[0-9]{6}\.(SH|SZ|BJ)$/;
```

- [ ] **Step 2: Initialize router once**

In `DOMContentLoaded`, call:

```javascript
initializeWorkspaceRouter();
```

before loading indicator library and history.

- [ ] **Step 3: Implement parser functions**

```javascript
function parseHashRoute(hash = window.location.hash) {
  const clean = hash.replace(/^#\/?/, "");
  const path = clean.split("?")[0];
  return path.split("/")[0] || "market";
}

function parseHashQuery(hash = window.location.hash) {
  const queryText = hash.includes("?") ? hash.slice(hash.indexOf("?") + 1) : "";
  return Object.fromEntries(new URLSearchParams(queryText));
}
```

- [ ] **Step 4: Implement navigation**

```javascript
function initializeWorkspaceRouter() {
  window.addEventListener("hashchange", renderActiveWorkspace);
  if (!window.location.hash) {
    location.hash = "#/market";
    return;
  }
  renderActiveWorkspace();
}

function navigateWorkspace(routeName) {
  location.hash = `#/${routeName}`;
}
```

- [ ] **Step 5: Implement active workspace rendering**

```javascript
function renderActiveWorkspace() {
  const route = parseHashRoute();
  if (!ROUTES[route]) {
    renderWorkspaceRouteMessage(`未知工作区：${route}，已返回大盘总览。`);
    location.hash = "#/market";
    return;
  }
  document.querySelectorAll(".workspace-panel").forEach((panel) => {
    panel.classList.toggle("is-active", panel.id === ROUTES[route].panelId);
  });
  document.querySelectorAll("[data-route]").forEach((item) => {
    item.classList.toggle("is-active", item.dataset.route === route);
  });
  if (route === "chart") {
    applyChartHashQuery();
    resizeChartWorkspace();
  }
}
```

- [ ] **Step 6: Implement chart query handling**

```javascript
function applyChartHashQuery() {
  const query = parseHashQuery();
  if (!query.code) {
    return;
  }
  const code = query.code.trim().toUpperCase();
  if (!WORKSPACE_CODE_PATTERN.test(code)) {
    renderWorkspaceRouteMessage("股票代码格式应为 000001.SZ 或 600000.SH");
    return;
  }
  dom.chartCode.value = code;
  try {
    buildChartRequest();
    loadChartData();
  } catch (error) {
    renderWorkspaceRouteMessage(error.message);
  }
}
```

- [ ] **Step 7: Update screener stock click**

Change the screener stock click handler to:

```javascript
window.location.hash = `#/chart?code=${encodeURIComponent(button.dataset.screenerCode || "")}`;
```

Do not modify backtest form state.

### Task 4: Workspace CSS

**Files:**
- Modify: `app/web/static/styles.css`

**Interfaces:**
- Consumes: `.app-layout`, `.workspace-sidebar`, `.workspace-panel`.
- Produces: desktop sidebar layout and mobile horizontal nav.

- [ ] **Step 1: Add desktop layout CSS**

```css
.app-layout {
  display: grid;
  gap: 16px;
  grid-template-columns: 220px minmax(0, 1fr);
}

.workspace-sidebar {
  align-self: start;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  display: grid;
  gap: 6px;
  padding: 10px;
  position: sticky;
  top: 20px;
}

.workspace-nav-item {
  border-radius: 6px;
  color: var(--ink);
  padding: 10px 12px;
  text-decoration: none;
}

.workspace-nav-item.is-active {
  background: #edf4ea;
  box-shadow: inset 3px 0 0 var(--positive);
  color: var(--positive);
}

.workspace-stage {
  display: grid;
  gap: 16px;
  min-width: 0;
}

.workspace-panel {
  display: none;
}

.workspace-panel.is-active {
  display: grid;
  gap: 16px;
}
```

- [ ] **Step 2: Add overview/status CSS**

```css
.market-overview-grid {
  display: grid;
  gap: 10px;
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

.status-card {
  background: #fbfcf7;
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 12px;
}
```

- [ ] **Step 3: Add mobile CSS**

Inside `@media (max-width: 780px)`:

```css
.app-layout {
  grid-template-columns: 1fr;
}

.workspace-sidebar {
  display: flex;
  overflow-x: auto;
  position: static;
}

.workspace-nav-item {
  flex: 0 0 auto;
}

.market-overview-grid {
  grid-template-columns: 1fr;
}
```

### Task 5: Verification And Log

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Consumes: completed code.
- Produces: updated 2026-07-02 log entry.

- [ ] **Step 1: Run focused static tests**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
```

Expected: all static frontend tests pass.

- [ ] **Step 2: Run JS syntax check**

```powershell
& 'C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' --check app\web\static\app.js
```

Expected: exit code 0.

- [ ] **Step 3: Run full verification**

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check --no-cache
git diff --check
```

Expected: pytest passes, ruff passes, no whitespace errors beyond possible CRLF warnings.

- [ ] **Step 4: Update development log**

Append to the existing 2026-07-02 entry:

```text
- 阶段 G：完成前端工作区重构，新增侧边栏 hash router 和六个工作区。
- `/app` 默认进入 `#/market`，回测、选股、个股 K 线分别进入独立工作区。
- 选股结果点击股票会跳转到 `#/chart?code=...`，并只影响图表工作区。
```

- [ ] **Step 5: Start website for review**

Start FastAPI on `127.0.0.1:8000` and verify:

```powershell
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/health
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/app
```

Expected: health is ok, `/app` returns 200.
