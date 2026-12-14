# Static Frontend Minimum Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a FastAPI-served static web page that can run a strategy, show the result, list persisted backtests, and load historical details.

**Architecture:** FastAPI serves `GET /app` plus static files from `app/web/static/`. The frontend uses plain HTML/CSS/JavaScript, calls existing JSON APIs, and renders metrics, an SVG equity curve, trades, history, and error states without changing backend API contracts.

**Tech Stack:** Python 3.10, FastAPI `FileResponse` and `StaticFiles`, native HTML/CSS/JavaScript, pytest, ruff.

## Global Constraints

- Current computer must be confirmed before development; this implementation is on 电脑A.
- No React, Vue, Vite, npm build, external CDN, login, async queue, or frontend router in this phase.
- Page entry is `GET /app`; static resources live under `app/web/static/`.
- The frontend only calls `POST /strategy/run`, `GET /backtests`, and `GET /backtests/{backtest_id}`.
- Strategy run uses `running` state, disables duplicate submit, and aborts frontend request after 30000 ms.
- History list renders only the latest 50 records and shows a truncation hint when more are returned.
- Equity curve renders as one SVG path, downsamples above 500 points, and keeps first and last point.
- Mobile layout is single column, history is collapsible, and trades table uses horizontal overflow.
- All new behavior is covered by tests written before implementation.

---

### Task 1: Static Route Wiring

**Files:**
- Modify: `app/main.py`
- Create: `app/web/static/index.html`
- Create: `app/web/static/styles.css`
- Create: `app/web/static/app.js`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Produces: `GET /app -> text/html`
- Produces: `GET /static/styles.css -> text/css`
- Produces: `GET /static/app.js -> application/javascript`

- [ ] **Step 1: Write failing route tests**

Create `tests/test_static_frontend.py` with tests:

```python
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
```

- [ ] **Step 2: Run route tests to verify failure**

Run: `.\\.venv\\Scripts\\python.exe -m pytest tests/test_static_frontend.py -q`

Expected: fail because `/app` and `/static/app.js` do not exist.

- [ ] **Step 3: Implement minimal static route**

In `app/main.py`, import `FileResponse`, `StaticFiles`, and `Path`; compute `STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"`; mount `/static`; add `@app.get("/app", include_in_schema=False)` returning `FileResponse(STATIC_DIR / "index.html")`.

Create minimal `index.html`, `styles.css`, and `app.js` containing the IDs and links required by the tests.

- [ ] **Step 4: Run route tests to verify pass**

Run: `.\\.venv\\Scripts\\python.exe -m pytest tests/test_static_frontend.py -q`

Expected: all static route tests pass.

### Task 2: Static Page Contract

**Files:**
- Modify: `app/web/static/index.html`
- Modify: `app/web/static/app.js`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Produces: HTML elements with stable IDs: `strategy-form`, `strategy-name`, `asset-input`, `start-date`, `end-date`, `run-button`, `refresh-history`, `history-list`, `result-panel`, `metrics-grid`, `equity-chart`, `trades-table`, `message`.
- Produces: JS constants `STRATEGIES`, `STATE`, `DATE_PATTERN`, `MAX_CHART_POINTS`.

- [ ] **Step 1: Write failing static contract tests**

Extend `tests/test_static_frontend.py` to assert:

```python
def test_index_contains_required_frontend_regions() -> None:
    html = TestClient(create_app()).get("/app").text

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


def test_app_js_contains_api_contract_and_frontend_guards() -> None:
    js = TestClient(create_app()).get("/static/app.js").text

    for expected in [
        "/strategy/run",
        "/backtests",
        "AbortController",
        "requestTimeoutMs: 30000",
        "historyLimit: 50",
        "MAX_CHART_POINTS = 500",
        "recordOrResponse.result || recordOrResponse",
        "DATE_PATTERN",
        ".trim()",
    ]:
        assert expected in js
```

- [ ] **Step 2: Run tests to verify failure**

Run: `.\\.venv\\Scripts\\python.exe -m pytest tests/test_static_frontend.py -q`

Expected: fail until the page contract and JS guards exist.

- [ ] **Step 3: Implement HTML structure and JS constants**

Build the page shell and JavaScript constants only. Do not implement all rendering yet.

- [ ] **Step 4: Run tests to verify pass**

Run: `.\\.venv\\Scripts\\python.exe -m pytest tests/test_static_frontend.py -q`

Expected: route and static contract tests pass.

### Task 3: Frontend Behavior And Rendering

**Files:**
- Modify: `app/web/static/app.js`
- Modify: `app/web/static/styles.css`
- Test: `tests/test_static_frontend.py`

**Interfaces:**
- Produces: JS functions `loadHistory`, `runStrategy`, `loadBacktest`, `renderHistory`, `renderResult`, `renderChart`, `renderTrades`, `renderError`.
- Produces: CSS classes `.metrics-grid`, `.chart`, `.history-panel`, `.table-scroll`, `.is-running`, `.message-error`.

- [ ] **Step 1: Write failing behavior source tests**

Extend `tests/test_static_frontend.py` to assert `app.js` contains function names and error handling branches for `AbortError`, HTTP 422 parsing, 500/400 backtest ID hints, and chart downsampling; assert `styles.css` contains `.metrics-grid`, `@media (max-width: 420px)`, `.table-scroll`, and chart grid background.

- [ ] **Step 2: Run tests to verify failure**

Run: `.\\.venv\\Scripts\\python.exe -m pytest tests/test_static_frontend.py -q`

Expected: fail until implementation source contains required behavior.

- [ ] **Step 3: Implement frontend behavior**

Implement API calls, form validation, `running`/`loading` state, 30 second timeout, history truncation, result normalization, metrics rendering, one-path SVG chart with 500 point downsampling, trades rendering, failed/running detail rendering, refresh-history behavior, and mobile-friendly CSS.

- [ ] **Step 4: Run tests to verify pass**

Run: `.\\.venv\\Scripts\\python.exe -m pytest tests/test_static_frontend.py -q`

Expected: all static frontend tests pass.

### Task 4: Verification, Browser Smoke Test, And Commit

**Files:**
- Modify: `docs/development-log.md`

**Interfaces:**
- Consumes: completed static frontend.
- Produces: updated reverse-chronological development log entry.

- [ ] **Step 1: Update development log**

Add an entry for “静态前端最小闭环实现” with changed files and verification commands.

- [ ] **Step 2: Run full verification**

Run:

```powershell
.\\.venv\\Scripts\\python.exe -m pytest
.\\.venv\\Scripts\\python.exe -m ruff check . --no-cache
git diff --check
```

Expected: all commands exit 0.

- [ ] **Step 3: Run browser smoke test**

Start the app with:

```powershell
.\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/app`, verify the page loads, the layout is nonblank, key controls are visible, and `/health` still responds.

- [ ] **Step 4: Commit**

Commit all implementation, tests, plan, and log changes with message `实现静态前端最小闭环`.
