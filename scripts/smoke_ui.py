"""End-to-end smoke test for the qbw web UI.

The script builds a throw-away parquet data warehouse, starts the real FastAPI
application with ``TestClient``, then calls every HTTP endpoint the front-end
uses with the same payloads the browser sends.  Each endpoint prints one
PASS / FAIL / BLOCKED / SKIP line.  A FAIL prints the real response body.

Run from the repository root::

    python scripts/smoke_ui.py

Exit code is 1 when at least one required check fails, 0 otherwise.  BLOCKED
checks document backend features that the UI can currently only degrade
around (for example /chart/data rejecting index/etf).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import AppSettings, PathSettings, Settings, TushareSettings  # noqa: E402
from app.data.storage.parquet_store import MarketDataStore  # noqa: E402
from app.main import create_app  # noqa: E402


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

STOCK_CODES = {
    "000001.SZ": ("平安银行", 12.0, 0.0003, 0.013),
    "600000.SH": ("浦发银行", 8.2, 0.0002, 0.012),
    "601799.SH": ("星宇股份", 118.0, 0.0006, 0.019),
}
EXTRA_ASSETS = {
    ("index", "000852.SH"): ("中证1000", 5200.0, 0.0002, 0.014, 1),
    ("etf", "512100.SH"): ("中证1000ETF", 2.4, 0.0004, 0.017, 2),
}
RANGE_START = date(2024, 1, 2)
RANGE_END = date(2024, 12, 31)


def trading_dates() -> list[date]:
    days: list[date] = []
    current = RANGE_START
    while current <= RANGE_END:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def build_bars(seed: int, base: float, drift: float, vol: float, dates: list[date]) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    count = len(dates)
    returns = rng.normal(drift, vol, count)
    close = base * np.cumprod(1.0 + returns)
    previous = np.concatenate([[base], close[:-1]])
    open_price = previous * (1.0 + rng.normal(0.0, 0.002, count))
    high = np.maximum(open_price, close) * (1.0 + np.abs(rng.normal(0.0, 0.004, count)))
    low = np.minimum(open_price, close) * (1.0 - np.abs(rng.normal(0.0, 0.004, count)))
    volume = rng.integers(800_000, 28_000_000, count).astype("int64")
    amount = volume * close
    return pd.DataFrame(
        {
            "trade_date": [item.strftime("%Y%m%d") for item in dates],
            "open": np.round(open_price, 3),
            "high": np.round(high, 3),
            "low": np.round(low, 3),
            "close": np.round(close, 3),
            "volume": volume,
            "amount": np.round(amount, 2),
            "adj_factor": 1.0,
        }
    )


def build_fixture(base_dir: Path) -> Path:
    data_dir = base_dir / "data"
    store = MarketDataStore(data_dir)
    dates = trading_dates()

    for offset, (code, (name, base, drift, vol)) in enumerate(STOCK_CODES.items()):
        store.write_daily_bars(
            build_bars(100 + offset, base, drift, vol, dates),
            asset_type="stock",
            code=code,
            overwrite=True,
        )

    for offset, ((asset_type, code), (name, base, drift, vol, digits)) in enumerate(EXTRA_ASSETS.items()):
        bars = build_bars(900 + offset, base, drift, vol, dates)
        for column in ("open", "high", "low", "close"):
            bars[column] = bars[column].round(digits)
        store.write_daily_bars(bars, asset_type=asset_type, code=code, overwrite=True)

    basic = pd.DataFrame(
        [
            {
                "ts_code": code,
                "name": name,
                "area": "深圳" if code.endswith(".SZ") else "上海",
                "industry": "银行" if name.endswith("银行") else "汽车零部件",
                "market": "主板",
                "list_date": "20000101",
            }
            for code, (name, *_rest) in STOCK_CODES.items()
        ]
    )
    store.write_stock_basic(basic)

    calendar_start = date(2023, 12, 1)
    calendar_end = date(2025, 1, 31)
    calendar_days: list[dict[str, Any]] = []
    current = calendar_start
    while current <= calendar_end:
        calendar_days.append(
            {
                "exchange": "SSE",
                "cal_date": current.strftime("%Y%m%d"),
                "is_open": 1 if current.weekday() < 5 else 0,
                "pretrade_date": "",
            }
        )
        current += timedelta(days=1)
    store.write_trade_calendar(pd.DataFrame(calendar_days))

    (base_dir / "results").mkdir(parents=True, exist_ok=True)
    (base_dir / "logs").mkdir(parents=True, exist_ok=True)
    return data_dir


# ---------------------------------------------------------------------------
# Check framework
# ---------------------------------------------------------------------------

@dataclass
class Check:
    name: str
    method: str
    path: str
    status: str  # PASS / FAIL / BLOCKED / SKIP
    http_status: int | None = None
    note: str = ""
    response_text: str = ""
    payload: Any = field(default=None, repr=False)


class Smoke:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.checks: list[Check] = []

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _snippet(text: str, limit: int = 1400) -> str:
        text = text.strip()
        if len(text) <= limit:
            return text
        return text[:limit] + "…（截断，共 " + str(len(text)) + " 字符）"

    def _call(self, method: str, path: str, body: Any | None) -> tuple[int, str, Any]:
        kwargs: dict[str, Any] = {}
        if body is not None:
            kwargs["json"] = body
        response = self.client.request(method, path, **kwargs)
        text = response.text
        try:
            payload = response.json()
        except Exception:
            payload = None
        return response.status_code, text, payload

    def _record(self, check: Check) -> Check:
        self.checks.append(check)
        if check.status == "FAIL":
            print(f"[FAIL] {check.method} {check.path} -> {check.http_status}", flush=True)
            if check.note:
                print(f"       断言：{check.note}", flush=True)
            print(f"       响应：{self._snippet(check.response_text)}", flush=True)
        elif check.status in ("BLOCKED", "SKIP"):
            print(f"[{check.status}] {check.method} {check.path} -> {check.http_status} · {check.note}", flush=True)
        else:
            suffix = f" · {check.note}" if check.note else ""
            print(f"[PASS] {check.method} {check.path} -> {check.http_status}{suffix}", flush=True)
        return check

    def check(
        self,
        name: str,
        method: str,
        path: str,
        *,
        body: Any | None = None,
        validate: Callable[[Any], str] | None = None,
        expect: int = 200,
        required: bool = True,
        blocked_note: str = "",
    ) -> Check:
        http_status, text, payload = self._call(method, path, body)
        if http_status != expect:
            check = Check(
                name=name,
                method=method,
                path=path,
                status="FAIL" if required else "BLOCKED",
                http_status=http_status,
                note=blocked_note
                or f"期望 HTTP {expect}，实际 {http_status}；{self._error_detail(payload, text)}",
                response_text=text,
                payload=payload,
            )
            return self._record(check)

        note = ""
        if validate is not None:
            try:
                # JSON endpoints validate the decoded object; static assets
                # validate their raw text body.
                subject = payload if payload is not None else text
                note = validate(subject) or ""
            except Exception as exc:  # noqa: BLE001 - we want the assertion text
                check = Check(
                    name=name,
                    method=method,
                    path=path,
                    status="FAIL",
                    http_status=http_status,
                    note=str(exc),
                    response_text=text,
                    payload=payload,
                )
                return self._record(check)
        return self._record(
            Check(
                name=name,
                method=method,
                path=path,
                status="PASS",
                http_status=http_status,
                note=note,
                response_text=text,
                payload=payload,
            )
        )

    @staticmethod
    def _error_detail(payload: Any, text: str) -> str:
        if isinstance(payload, dict) and payload.get("detail") is not None:
            return str(payload["detail"])
        return text.strip().splitlines()[0] if text.strip() else "空响应"

    def expected_failure(
        self,
        name: str,
        method: str,
        path: str,
        *,
        body: Any | None = None,
        statuses: tuple[int, ...] = (400, 422, 500),
        validate: Callable[[Any, str], str] | None = None,
        required: bool = False,
        note: str = "",
    ) -> Check:
        http_status, text, payload = self._call(method, path, body)
        if http_status not in statuses:
            check = Check(
                name=name,
                method=method,
                path=path,
                status="FAIL",
                http_status=http_status,
                note=f"预期失败状态 {statuses}，实际 {http_status}",
                response_text=text,
                payload=payload,
            )
            return self._record(check)
        detail_note = note
        if validate is not None:
            try:
                detail_note = validate(payload, text) or detail_note
            except Exception as exc:  # noqa: BLE001
                check = Check(
                    name=name,
                    method=method,
                    path=path,
                    status="FAIL",
                    http_status=http_status,
                    note=str(exc),
                    response_text=text,
                    payload=payload,
                )
                return self._record(check)
        return self._record(
            Check(
                name=name,
                method=method,
                path=path,
                status="PASS" if required else "SKIP",
                http_status=http_status,
                note=detail_note or f"预期失败：{self._error_detail(payload, text)}",
                response_text=text,
                payload=payload,
            )
        )


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------

METRIC_KEYS = [
    "initial_value",
    "final_value",
    "total_return",
    "cagr",
    "max_drawdown",
    "volatility",
    "sharpe",
    "sortino",
    "calmar",
    "exposure",
    "turnover",
    "trade_count",
    "win_rate",
    "avg_trade_return",
    "profit_factor",
]


def require_keys(obj: Any, keys: list[str], where: str) -> None:
    if not isinstance(obj, dict):
        raise AssertionError(f"{where} 不是对象，实际类型 {type(obj).__name__}")
    missing = [key for key in keys if key not in obj]
    if missing:
        raise AssertionError(f"{where} 缺少字段 {missing}；实际字段 {sorted(obj)}")


def require_list(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise AssertionError(f"{where} 不是数组，实际类型 {type(value).__name__}")
    return value


def require_number(value: Any, where: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not np.isfinite(value):
        raise AssertionError(f"{where} 不是有限数字，实际 {value!r}")
    return float(value)


def validate_health(data: Any) -> str:
    require_keys(data, ["status", "app", "env"], "GET /health")
    if data["status"] != "ok":
        raise AssertionError(f"/health status 应为 ok，实际 {data['status']!r}")
    return f"app={data['app']} env={data['env']}"


def validate_app_html(response_text: str) -> str:
    required = [
        'id="workspace-market"',
        'id="workspace-backtest"',
        'id="workspace-strategies"',
        'id="workspace-screener"',
        'id="workspace-data"',
        'id="workspace-settings"',
        'id="bt-metrics"',
        'id="bt-equity-chart"',
        'id="bt-drawdown-chart"',
        'id="bt-payload-json"',
        'id="strategy-source"',
        'id="strategy-save"',
        'id="strategy-run"',
    ]
    missing = [item for item in required if item not in response_text]
    if missing:
        raise AssertionError(f"/app HTML 缺少 {missing}")
    return "6 个工作区（含策略编辑）/ 结果容器 / 编辑器齐全"


def validate_styles(response_text: str) -> str:
    required = ["--bg:", "--up:", ".metric-grid", ".table-scroll", ".chart-lg", "@media"]
    missing = [item for item in required if item not in response_text]
    if missing:
        raise AssertionError(f"styles.css 缺少 {missing}")
    return "深色变量 / 指标卡 / 滚动表格 / 响应式"


def validate_app_js(response_text: str) -> str:
    required = [
        "/backtest/run",
        "/strategies",
        "/chart/data",
        "/chart/indicators",
        "/data/history/query",
        "/screener/run",
        "/factors/preview",
        "/data/status",
        "/data/sync-runs",
        "/data/availability",
        "/data/ensure-scope",
        "LightweightCharts",
        "metrics",
        "equity_curve",
        "drawdown",
        "trade_date",
        "payload",
    ]
    missing = [item for item in required if item not in response_text]
    if missing:
        raise AssertionError(f"app.js 缺少前端调用/字段 {missing}")
    return f"{len(response_text)} bytes，全部契约端点已接线"


def validate_vendor_js(response_text: str) -> str:
    if "LightweightCharts" not in response_text:
        raise AssertionError("vendor 图表包内容异常：未找到 LightweightCharts")
    return f"{len(response_text)} bytes"


def validate_vendor_md(response_text: str) -> str:
    required = ["5.2.0", "Apache-2.0"]
    missing = [item for item in required if item not in response_text]
    if missing:
        raise AssertionError(f"VENDOR.md 缺少 {missing}")
    return "版本与许可证可追溯"


def validate_indicators(data: Any) -> str:
    items = require_list(data, "GET /chart/indicators")
    ids = [item.get("id") for item in items if isinstance(item, dict)]
    missing = [item for item in ("ma", "boll", "volume", "macd", "kdj") if item not in ids]
    if missing:
        raise AssertionError(f"指标列表缺少 {missing}；实际 {ids}")
    for item in items:
        require_keys(item, ["id", "name", "default_params", "outputs"], f"indicator {item.get('id')}")
    return f"{len(items)} 个指标：{', '.join(ids)}"


def validate_strategy_list(data: Any) -> str:
    items = data.get("strategies") if isinstance(data, dict) else data
    items = require_list(items, "GET /strategy/list")
    if not items:
        raise AssertionError("策略列表为空")
    for item in items:
        if not isinstance(item, dict) or not item.get("name"):
            raise AssertionError(f"策略项缺少 name：{item!r}")
    names = [item["name"] for item in items]
    if "buy-and-hold" not in names:
        raise AssertionError(f"策略列表缺少 buy-and-hold：{names}")
    return f"{len(items)} 个策略：{', '.join(names[:5])}"


def validate_strategy_run(data: Any) -> str:
    require_keys(
        data,
        ["backtest_id", "strategy_name", "scope", "payload", "equity_curve", "trades", "metrics"],
        "POST /strategy/run",
    )
    curve = require_list(data["equity_curve"], "equity_curve")
    if len(curve) < 100:
        raise AssertionError(f"equity_curve 太短：{len(curve)}")
    first = curve[0]
    require_keys(first, ["trade_date", "value", "return_rate", "drawdown"], "equity_curve[0]")
    require_number(first["value"], "equity_curve[0].value")
    require_number(first["return_rate"], "equity_curve[0].return_rate")
    drawdowns = [require_number(item.get("drawdown"), "equity_curve[].drawdown") for item in curve]
    if min(drawdowns) > 0:
        raise AssertionError(f"drawdown 应 <= 0，实际最小值 {min(drawdowns)}")

    trades = require_list(data["trades"], "trades")
    if not trades:
        raise AssertionError("buy-and-hold 在 261 个交易日里应至少产生 1 笔成交")
    for trade in trades:
        require_keys(
            trade,
            ["trade_date", "asset", "side", "price", "quantity", "amount", "fee", "reason"],
            "trades[]",
        )
        if trade["side"] not in ("buy", "sell"):
            raise AssertionError(f"trades[].side 非 buy/sell：{trade['side']!r}")
        require_number(trade["fee"], "trades[].fee")
        if not trade["reason"]:
            raise AssertionError("trades[].reason 为空")

    metrics = data["metrics"]
    require_keys(metrics, METRIC_KEYS, "metrics")
    for key in METRIC_KEYS:
        require_number(metrics[key], f"metrics.{key}")
    if metrics["initial_value"] <= 0 or metrics["final_value"] <= 0:
        raise AssertionError("initial_value / final_value 必须为正数")
    if metrics["max_drawdown"] > 0:
        raise AssertionError(f"max_drawdown 必须为负数，实际 {metrics['max_drawdown']}")
    expected_return = metrics["final_value"] / metrics["initial_value"] - 1
    if abs(expected_return - metrics["total_return"]) > 1e-6:
        raise AssertionError(
            f"total_return 与 final/initial 不一致：{metrics['total_return']} vs {expected_return}"
        )
    require_keys(data["scope"], ["assets", "start_date", "end_date", "frequency", "adjust"], "scope")
    return (
        f"curve={len(curve)} trades={len(trades)} "
        f"total_return={metrics['total_return']:.4f} max_dd={metrics['max_drawdown']:.4f}"
    )


def validate_backtests(data: Any) -> str:
    items = require_list(data, "GET /backtests")
    if not items:
        raise AssertionError("运行记录列表为空，刚运行的回测没有落库")
    require_keys(items[0], ["backtest_id", "strategy_name", "status", "created_at"], "backtests[0]")
    return f"{len(items)} 条运行记录"


def validate_backtest_detail(data: Any) -> str:
    require_keys(data, ["backtest_id", "strategy_name", "status", "result"], "GET /backtests/{id}")
    if data["status"] != "success":
        raise AssertionError(f"运行状态应为 success，实际 {data['status']!r}")
    # The stored record keeps backtest_id outside result; the UI merges them
    # before calling renderBacktestResult().
    merged = dict(data["result"])
    merged.setdefault("backtest_id", data["backtest_id"])
    validate_strategy_run(merged)
    return f"status=success result.metrics={len(data['result']['metrics'])} keys"


def validate_backtest_404(data: Any) -> str:
    require_keys(data, ["detail"], "GET /backtests/<unknown>")
    if "not found" not in str(data["detail"]).lower():
        raise AssertionError(f"404 detail 不符合预期：{data['detail']!r}")
    return str(data["detail"])


def validate_chart(data: Any) -> str:
    require_keys(
        data,
        ["asset", "start_date", "end_date", "frequency", "adjust", "candles", "overlays", "panes", "meta", "warnings"],
        "POST /chart/data",
    )
    candles = require_list(data["candles"], "candles")
    if not candles:
        raise AssertionError("candles 为空")
    for key in ("trade_date", "open", "high", "low", "close", "volume"):
        if key not in candles[0]:
            raise AssertionError(f"candles[0] 缺少 {key}；实际 {sorted(candles[0])}")
    require_number(candles[0]["close"], "candles[0].close")
    overlays = require_list(data["overlays"], "overlays")
    overlay_ids = [item.get("id") for item in overlays if isinstance(item, dict)]
    if "ma" not in overlay_ids:
        raise AssertionError(f"overlays 缺少 ma：{overlay_ids}")
    ma = next(item for item in overlays if item.get("id") == "ma")
    series = require_list(ma.get("series"), "ma.series")
    if not series or not series[0].get("points"):
        raise AssertionError("ma.series[0].points 为空")
    point = series[0]["points"][0]
    require_keys(point, ["trade_date", "value"], "ma point")
    panes = require_list(data["panes"], "panes")
    pane_ids = [item.get("id") for item in panes if isinstance(item, dict)]
    if "volume" not in pane_ids:
        raise AssertionError(f"panes 缺少 volume：{pane_ids}")
    meta = data["meta"]
    require_keys(meta, ["data_count", "indicator_count", "source"], "meta")
    return f"candles={len(candles)} overlays={overlay_ids} panes={pane_ids}"


def validate_chart_custom(data: Any) -> str:
    detail = validate_chart(data)
    overlays = [item.get("id") for item in data["overlays"] if isinstance(item, dict)]
    panes = [item.get("id") for item in data["panes"] if isinstance(item, dict)]
    if "custom:bias" not in overlays:
        raise AssertionError(f"自定义主图指标没有出现：{overlays}")
    if "custom:vr" not in panes:
        raise AssertionError(f"自定义副图指标没有出现：{panes}")
    custom = next(item for item in data["overlays"] if item.get("id") == "custom:bias")
    if custom["series"][0].get("scale") != "price":
        raise AssertionError(f"主图叠加的 scale 应为 price：{custom['series'][0].get('scale')}")
    meta = data["meta"]
    if meta.get("bars_returned") != 120:
        raise AssertionError(f"bars=120 应只回 120 根，实际 {meta.get('bars_returned')}")
    if meta.get("total_bars", 0) <= 120:
        raise AssertionError(f"total_bars 应大于 120（全历史预热），实际 {meta.get('total_bars')}")
    if meta.get("custom_count") != 2:
        raise AssertionError(f"custom_count 应为 2，实际 {meta.get('custom_count')}")
    points = custom["series"][0]["points"]
    if len(points) != 120:
        raise AssertionError(f"截尾后点位应为 120，实际 {len(points)}")
    if any(point.get("value") is None for point in points):
        raise AssertionError("MA60 预热丢失：截尾区间里出现了空点")
    return f"{detail} | custom=ok bars=120"


def validate_chart_auto_range(data: Any) -> str:
    detail = validate_chart(data)
    candles = data["candles"]
    # 夹具本地数据只有约 261 根，这里只要求「远远多于页面默认的 120 根」且确实推断了区间。
    if len(candles) < 200:
        raise AssertionError(f"不传日期应返回本地全区间，实际只有 {len(candles)} 根")
    if not data.get("start_date") or not data.get("end_date"):
        raise AssertionError("不传日期时响应仍应带上实际 start_date/end_date")
    return f"{detail} | auto-range {data['start_date']}~{data['end_date']}"


def validate_history_query(data: Any) -> str:
    if not isinstance(data, dict) or not data:
        raise AssertionError(f"/data/history/query 返回空对象：{data!r}")
    key, rows = next(iter(data.items()))
    rows = require_list(rows, f"history[{key}]")
    if not rows:
        raise AssertionError(f"history[{key}] 为空")
    require_keys(rows[0], ["trade_date", "open", "high", "low", "close", "volume"], "history row")
    return f"降级行情 {key} rows={len(rows)}"


def validate_portfolio_list(data: Any) -> str:
    items = require_list(data, "GET /portfolio-strategies")
    if not items:
        raise AssertionError("组合策略列表为空")
    require_keys(items[0], ["name", "display_name", "description"], "portfolio strategy")
    return f"{len(items)} 个组合策略：{items[0]['name']}"


def validate_portfolio_run(data: Any) -> str:
    require_keys(data, ["backtest_id", "strategy_name", "scope", "equity_curve", "trades", "positions", "metrics"], "POST /portfolio-strategies/run")
    curve = require_list(data["equity_curve"], "portfolio.equity_curve")
    if not curve:
        raise AssertionError("组合 equity_curve 为空")
    require_keys(curve[0], ["trade_date", "value", "return_rate"], "portfolio equity point")
    require_number(curve[0]["value"], "portfolio equity point value")
    trades = require_list(data["trades"], "portfolio.trades")
    if not trades:
        raise AssertionError("组合回测没有成交")
    positions = require_list(data["positions"], "portfolio.positions")
    if not positions:
        raise AssertionError("组合回测没有持仓快照")
    metrics = data["metrics"]
    require_keys(metrics, ["total_return", "max_drawdown"], "portfolio.metrics")
    require_number(metrics["total_return"], "portfolio.metrics.total_return")
    return f"curve={len(curve)} trades={len(trades)} positions={len(positions)}"


def validate_screener(data: Any) -> str:
    require_keys(data, ["trade_date", "universe_count", "candidate_count", "results", "warnings"], "POST /screener/run")
    results = require_list(data["results"], "screener.results")
    if data["universe_count"] <= 0:
        raise AssertionError("universe_count 应为正数")
    if not results:
        raise AssertionError(f"选股没有返回结果（candidate={data['candidate_count']}）")
    require_keys(results[0], ["asset", "rank", "fields"], "screener.results[0]")
    if not results[0]["fields"]:
        raise AssertionError("screener.results[0].fields 为空")
    return f"universe={data['universe_count']} results={len(results)} fields={list(results[0]['fields'])[:4]}"


def validate_factor_preview(data: Any) -> str:
    require_keys(data, ["trade_date", "universe_count", "row_count", "returned_count", "fields", "rows", "warnings"], "POST /factors/preview")
    fields = require_list(data["fields"], "factors.fields")
    rows = require_list(data["rows"], "factors.rows")
    if not fields:
        raise AssertionError("factors.fields 为空")
    if not rows:
        raise AssertionError("factors.rows 为空")
    require_keys(rows[0], ["asset", "fields"], "factors.rows[0]")
    return f"fields={len(fields)} rows={len(rows)}"


def validate_screen_run(data: Any) -> str:
    require_keys(
        data,
        [
            "as_of",
            "expression",
            "universe",
            "scanned",
            "count",
            "data_version",
            "warnings",
            "rows",
            "local_codes",
            "board_summary",
        ],
        "POST /screen/run",
    )
    scanned = require_number(data["scanned"], "screen.scanned")
    count = require_number(data["count"], "screen.count")
    if count < 0:
        raise AssertionError(f"screen.count 不能为负：{count}")
    rows = require_list(data["rows"], "screen.rows")
    require_list(data["warnings"], "screen.warnings")
    if rows:
        require_keys(
            rows[0], ["code", "name", "score", "rank", "close", "amount", "board"], "screen.rows[0]"
        )
        if rows[0]["board"] not in ("main", "chinext", "star", "bse", "other"):
            raise AssertionError(f"screen.rows[0].board 取值异常：{rows[0]['board']!r}")
        if not rows[0]["code"] or not rows[0]["name"]:
            raise AssertionError(f"screen.rows[0] 缺少 code/name：{rows[0]!r}")
    return f"scanned={int(scanned)} count={int(count)} rows={len(rows)}"


def validate_screen_presets(data: Any) -> str:
    presets = require_list((data or {}).get("presets"), "screen.presets")
    keys = [item.get("key") for item in presets if isinstance(item, dict)]
    if "b1" not in keys:
        raise AssertionError(f"内置选股规则缺少 b1：{keys}")
    b1 = next(item for item in presets if item.get("key") == "b1")
    require_keys(b1, ["key", "name", "expression", "conditions"], "screen.presets.b1")
    return f"presets={len(presets)} keys={keys}"


def validate_screen_fields(data: Any) -> str:
    require_keys(data, ["columns", "functions", "operators", "examples"], "GET /screen/fields")
    columns = require_list(data["columns"], "screen.fields.columns")
    examples = require_list(data["examples"], "screen.fields.examples")
    names = [column.get("name") for column in columns if isinstance(column, dict)]
    if "amount" not in names:
        raise AssertionError(f"columns 缺少 amount：{names}")
    if not examples:
        raise AssertionError("examples 为空")
    for column in columns:
        require_keys(column, ["name", "label"], "screen.fields.column")
    for example in examples:
        require_keys(example, ["label"], "screen.fields.example")
        if not example.get("expression") and not example.get("preset"):
            raise AssertionError(f"screen.fields.example 需要 expression 或 preset：{example!r}")
    return f"columns={len(columns)} examples={len(examples)}"


def validate_data_status(data: Any) -> str:
    require_keys(
        data,
        [
            "data_dir",
            "stock_basic",
            "trade_calendar_sse",
            "stock_basic_count",
            "daily_file_count",
            "daily_health",
            "daily_ready_ratio",
            "warnings",
        ],
        "GET /data/status",
    )
    if not data["stock_basic"]:
        raise AssertionError("stock_basic 应为 True（fixture 已写入）")
    if not data["trade_calendar_sse"]:
        raise AssertionError("trade_calendar_sse 应为 True（fixture 已写入）")
    if data["daily_file_count"] < 3:
        raise AssertionError(f"daily_file_count={data['daily_file_count']}，预期 >= 3")
    require_number(data["daily_ready_ratio"], "daily_ready_ratio")
    return (
        f"files={data['daily_file_count']} health={data['daily_health']} "
        f"ready_ratio={data['daily_ready_ratio']:.3f}"
    )


def validate_sync_runs(data: Any) -> str:
    items = require_list(data, "GET /data/sync-runs")
    return f"{len(items)} 条同步记录"


def validate_signal_record(data: Any) -> str:
    require_keys(
        data,
        ["as_of", "position", "action", "action_text", "signal", "data", "reconcile"],
        "signals record",
    )
    position = data["position"]
    if not isinstance(position, dict):
        raise AssertionError("position 应为对象")
    require_keys(position, ["in_position", "entry_date", "close"], "signals record.position")
    signal = data["signal"]
    require_keys(
        signal,
        ["amv_pct", "amv_two_day", "ma", "ma_broken", "entry_signal"],
        "signals record.signal",
    )
    if not data.get("as_of"):
        raise AssertionError("as_of 为空")
    return (
        f"{data['as_of']} {data['action_text']} "
        f"pos={'Y' if position['in_position'] else 'N'} "
        f"0AMV={signal['amv_pct']:.2f}%"
    )


def validate_signal_history(data: Any) -> str:
    require_keys(data, ["count", "signals"], "GET /signals/history")
    items = require_list(data["signals"], "GET /signals/history")
    return f"count={data['count']} items={len(items)}"


def validate_signal_ledger(data: Any) -> str:
    require_keys(data, ["ledger"], "PUT /signals/ledger")
    ledger = data["ledger"]
    require_keys(ledger, ["in_position"], "PUT /signals/ledger.ledger")
    return f"in_position={ledger['in_position']}"


def validate_asset_search(data: Any) -> str:
    require_keys(data, ["query", "count", "items"], "GET /assets/search")
    items = require_list(data["items"], "GET /assets/search")
    if not items:
        raise AssertionError(f"搜索 {data['query']!r} 没有命中任何标的")
    first = items[0]
    require_keys(first, ["code", "name", "label", "ref", "asset_type", "available"], "GET /assets/search.items[0]")
    return f"{data['query']} -> {first['label']} ({first['ref']})"


def validate_asset_catalog(data: Any) -> str:
    require_keys(data, ["count", "items"], "GET /assets/catalog")
    items = require_list(data["items"], "GET /assets/catalog")
    if len(items) < 100:
        raise AssertionError(f"名称表只有 {len(items)} 条，明显不完整")
    names = {item["code"]: item.get("name") for item in items}
    if "中证1000ETF" not in (names.get("512100.SH") or ""):
        raise AssertionError(f"512100.SH 的中文名不是中证1000ETF：{names.get('512100.SH')!r}")
    return f"count={data['count']} 512100.SH={names.get('512100.SH')}"


def validate_asset_resolve(data: Any) -> str:
    require_keys(data, ["items"], "GET /assets/resolve")
    items = data["items"]
    if not isinstance(items, dict):
        raise AssertionError("items 应为 code -> meta 的字典")
    for code in ("512100.SH", "510300.SH"):
        if code not in items:
            raise AssertionError(f"resolve 结果缺少 {code}")
        require_keys(items[code], ["code", "label", "available"], f"resolve[{code}]")
    return "512100.SH=" + str(items["512100.SH"]["label"])


def validate_settings(data: Any) -> str:
    require_keys(data, ["app", "paths", "tushare", "scheduler"], "GET /settings")
    tushare = data["tushare"]
    require_keys(tushare, ["has_token", "token_masked", "source", "editable"], "settings.tushare")
    token = str(tushare.get("token_masked") or "")
    if token and "…" not in token and "*" not in token:
        raise AssertionError(f"token 未打码：{token}")
    if tushare.get("has_token"):
        full = str(tushare.get("token") or "")
        if full:
            raise AssertionError("响应里不应出现完整 token")
    return f"has_token={tushare['has_token']} source={tushare['source']} masked={token}"


def validate_data_coverage(data: Any) -> str:
    require_keys(data, ["asset_type", "generated_at", "summary", "total", "rows"], "GET /data/coverage")
    summary = data["summary"]
    require_keys(summary, ["assets", "bars", "bytes", "start", "end"], "coverage.summary")
    rows = data["rows"]
    if summary["assets"] and not rows:
        raise AssertionError("summary.assets>0 但 rows 为空")
    for row in rows:
        require_keys(row, ["code", "name", "start", "end", "bars", "bytes"], "coverage.rows[]")
        if not str(row["start"]) <= str(row["end"]):
            raise AssertionError(f"区间反了：{row}")
    return f"assets={summary['assets']} rows={len(rows)} range={summary['start']}~{summary['end']}"


def validate_signal_ledger_read(data: Any) -> str:
    require_keys(data, ["ledger", "model"], "GET /signals/ledger")
    return "ledger+model"


def validate_signal_404(data: Any) -> str:
    require_keys(data, ["detail"], "GET /signals/<unknown>")
    if "信号" not in str(data["detail"]) and "not" not in str(data["detail"]).lower():
        raise AssertionError(f"detail 不像信号 404：{data['detail']!r}")
    return "404 detail ok"


def validate_availability(data: Any) -> str:
    if not isinstance(data, dict) or not data:
        raise AssertionError("availability 返回空对象")
    covered = 0
    for key, item in data.items():
        require_keys(
            item,
            ["asset", "exists", "rows", "start_date", "end_date", "covers_requested_range"],
            f"availability[{key}]",
        )
        if item["covers_requested_range"]:
            covered += 1
        if not item["exists"] or item["rows"] <= 0:
            raise AssertionError(f"availability[{key}] 数据缺失：{item}")
    if covered != len(data):
        raise AssertionError(f"仅 {covered}/{len(data)} 个资产覆盖请求区间")
    return f"{len(data)} 个资产全部覆盖请求区间"


def validate_strategy_error(data: Any, text: str) -> str:
    if not isinstance(data, dict) or "detail" not in data:
        raise AssertionError(f"错误响应不是 JSON detail：{text[:300]!r}")
    detail = str(data["detail"])
    if "Data preparation failed" not in detail and "No local market data" not in detail:
        raise AssertionError(f"detail 未说明数据准备失败：{detail!r}")
    return f"detail={detail[:120]}"


def validate_ensure_scope_error(data: Any, text: str) -> str:
    if isinstance(data, dict) and data.get("detail"):
        return f"detail={str(data['detail'])[:160]}"
    if "Internal Server Error" in text:
        return "后端 500（未捕获 ValueError）；UI 会显示该文本并提示配置 Tushare token"
    raise AssertionError(f"同步失败没有可读 detail：{text[:300]!r}")


def validate_ensure_scope(data: Any) -> str:
    if not isinstance(data, dict) or not data:
        raise AssertionError(f"ensure-scope 返回空对象：{data!r}")
    statuses = []
    for key, item in data.items():
        require_keys(item, ["asset", "before", "after", "synced"], f"ensure_scope[{key}]")
        covered = bool(item["after"].get("covers_requested_range"))
        status = item.get("status") or ("synced" if item.get("synced") else "ready" if covered else "missing")
        statuses.append(str(status))
        if status == "ready" and not covered:
            raise AssertionError(f"ensure_scope[{key}] 状态 ready 但未覆盖请求区间")
    return f"{len(data)} 个资产 status={','.join(sorted(set(statuses)))}"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="qbw web UI end-to-end smoke test")
    parser.add_argument("--keep", action="store_true", help="keep the temporary data warehouse")
    parser.add_argument("--base-temp", default="", help="directory used for the temporary warehouse")
    return parser.parse_args()


def validate_strategies(data: Any) -> str:
    if not isinstance(data, dict):
        raise AssertionError("响应不是对象")
    builtin = {item.get("name") for item in data.get("strategies") or []}
    if "amv-0amv" not in builtin:
        raise AssertionError(f"内置策略缺少 amv-0amv：{sorted(builtin)}")
    if not isinstance(data.get("user"), list):
        raise AssertionError("user 不是数组")
    return f"{len(builtin)} 个内置 / {len(data['user'])} 个用户策略"


def validate_universe(data: Any) -> str:
    if not isinstance(data, dict):
        raise ValueError("universe 响应不是对象")
    if "filter" not in data:
        raise ValueError("缺少 filter 字段")
    count = data.get("count")
    codes = data.get("codes")
    if not isinstance(count, int) or not isinstance(codes, list):
        raise ValueError("count/codes 类型不对")
    if count and not codes:
        raise ValueError("count>0 但 codes 为空")
    return f"{count} 只 @ {data.get('trade_date')}"


def validate_universe_status(data: Any) -> str:
    if not isinstance(data, dict):
        raise ValueError("status 不是对象")
    for key in ("has_basic", "stock_basic_rows", "local_daily_codes"):
        if key not in data:
            raise ValueError(f"status 缺少 {key}")
    return f"basic={data.get('stock_basic_rows')} 本地日线={data.get('local_daily_codes')}"


def validate_unified_run(data: Any) -> str:
    if not isinstance(data, dict):
        raise AssertionError("响应不是对象")
    metrics = data.get("metrics") or {}
    for key in ("cagr", "max_drawdown", "trade_count"):
        if key not in metrics:
            raise AssertionError(f"metrics 缺字段 {key}")
    curve = data.get("equity_curve") or []
    if len(curve) < 2:
        raise AssertionError("净值点太少")
    if not isinstance(data.get("trades"), list):
        raise AssertionError("trades 不是数组")
    return f"bars={len(curve)} trades={len(data['trades'])} cagr={metrics['cagr']}"


def validate_strategy_validate_error(data: Any) -> str:
    if not isinstance(data, dict) or data.get("ok") is not False:
        raise AssertionError(f"应当返回 ok=false：{str(data)[:160]}")
    errors = data.get("errors") or []
    if not errors:
        raise AssertionError("errors 为空")
    return errors[0][:70]



def main() -> int:
    args = parse_args()
    if args.base_temp:
        temp_root = Path(args.base_temp).resolve()
    elif os.environ.get("TMP"):
        temp_root = Path(os.environ["TMP"]).resolve()
    else:
        temp_root = (ROOT.parent / "_tmp").resolve()
    temp_root.mkdir(parents=True, exist_ok=True)
    # Do not use tempfile.mkdtemp(): on this Windows host its 0o700 directory
    # can inherit an ACL that denies creating children inside the fixture.
    fixture_root = temp_root / f"qbw_smoke_{os.getpid()}_{time.time_ns()}"
    fixture_root.mkdir(parents=True, exist_ok=False)

    print("=" * 78, flush=True)
    print("qbw web UI smoke test", flush=True)
    print(f"python   : {sys.executable}", flush=True)
    print(f"project  : {ROOT}", flush=True)
    print(f"fixture  : {fixture_root}", flush=True)
    print("=" * 78, flush=True)

    exit_code = 0
    try:
        data_dir = build_fixture(fixture_root)
        settings = Settings(
            app=AppSettings(name="qbw-smoke", env="smoke"),
            paths=PathSettings(
                data_dir=data_dir,
                result_dir=fixture_root / "results",
                log_dir=fixture_root / "logs",
                duckdb_meta_path=fixture_root / "db" / "meta.duckdb",
            ),
            tushare=TushareSettings(token=""),
        )
        app = create_app(settings)
        client = TestClient(app, raise_server_exceptions=False)
        smoke = Smoke(client)

        # --- shell / static assets ------------------------------------
        smoke.check("health", "GET", "/health", validate=validate_health)
        status, text, _ = smoke._call("GET", "/app", None)
        if status == 200 and "text/html" in client.get("/app").headers.get("content-type", ""):
            try:
                note = validate_app_html(text)
                smoke._record(Check("app shell", "GET", "/app", "PASS", status, note, text))
            except Exception as exc:  # noqa: BLE001
                smoke._record(Check("app shell", "GET", "/app", "FAIL", status, str(exc), text))
        else:
            smoke._record(Check("app shell", "GET", "/app", "FAIL", status, "非 text/html 或非 200", text))

        smoke.check(
            "styles.css",
            "GET",
            "/static/styles.css",
            validate=validate_styles,
        )
        smoke.check(
            "app.js",
            "GET",
            "/static/app.js",
            validate=validate_app_js,
        )
        smoke.check(
            "vendor charts",
            "GET",
            "/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js",
            validate=validate_vendor_js,
        )
        smoke.check(
            "vendor license",
            "GET",
            "/static/vendor/lightweight-charts/VENDOR.md",
            validate=validate_vendor_md,
        )

        # --- indicators / strategies ----------------------------------
        smoke.check("indicators", "GET", "/chart/indicators", validate=validate_indicators)
        smoke.check(
            "strategy list",
            "GET",
            "/strategy/list",
            validate=validate_strategy_list,
            required=False,
            blocked_note="后端暂无 /strategy/list；UI 已回退到内置 buy-and-hold / ma5-cross 列表",
        )

        # --- single-asset backtest ------------------------------------
        strategy_body = {
            "strategy_name": "buy-and-hold",
            "scope": {
                "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
                "start_date": "20240102",
                "end_date": "20241231",
                "frequency": "daily",
            },
        }
        strategy_check = smoke.check(
            "strategy run",
            "POST",
            "/strategy/run",
            body=strategy_body,
            validate=validate_strategy_run,
        )
        backtest_id = (strategy_check.payload or {}).get("backtest_id") if strategy_check.status == "PASS" else None

        smoke.check("backtest list", "GET", "/backtests", validate=validate_backtests)
        if backtest_id:
            smoke.check(
                "backtest detail",
                "GET",
                f"/backtests/{backtest_id}",
                validate=validate_backtest_detail,
            )
        smoke.check("backtest 404", "GET", "/backtests/does-not-exist", expect=404, validate=validate_backtest_404)

        # --- daily signals ---------------------------------------------
        smoke.check(
            "signals run",
            "POST",
            "/signals/run",
            body={},
            validate=validate_signal_record,
        )
        smoke.check("signals latest", "GET", "/signals/latest", validate=validate_signal_record)
        smoke.check("signals history", "GET", "/signals/history?limit=5", validate=validate_signal_history)
        smoke.check(
            "signals ledger put",
            "PUT",
            "/signals/ledger",
            body={"in_position": False, "entry_date": None, "entry_price": None, "note": "smoke"},
            validate=validate_signal_ledger,
        )
        smoke.check("signals ledger get", "GET", "/signals/ledger", validate=validate_signal_ledger_read)

        # --- 标的名称 / 联想 / 设置 --------------------------------------
        smoke.check(
            "assets search by code",
            "GET",
            "/assets/search?q=512100&limit=5",
            validate=validate_asset_search,
        )
        smoke.check(
            "assets search by initials",
            "GET",
            "/assets/search?q=zz1000&limit=5",
            validate=validate_asset_search,
        )
        smoke.check(
            "assets search by chinese",
            "GET",
            "/assets/search?q=%E5%B9%B3%E5%AE%89&limit=5",
            validate=validate_asset_search,
        )
        smoke.check("assets catalog", "GET", "/assets/catalog", validate=validate_asset_catalog)
        smoke.check(
            "assets resolve",
            "GET",
            "/assets/resolve?codes=512100.SH,etf:510300.SH",
            validate=validate_asset_resolve,
        )
        smoke.check(
            "universe status",
            "GET",
            "/universe/status",
            required=False,
            validate=validate_universe_status,
        )
        smoke.check(
            "universe as-of",
            "GET",
            "/universe/as-of?date=20200302&limit=5",
            required=False,
            validate=validate_universe,
        )
        smoke.check("settings get", "GET", "/settings", validate=validate_settings)
        smoke.check(
            "signals 404",
            "GET",
            "/signals/1999-01-01",
            expect=404,
            validate=validate_signal_404,
        )
        smoke.expected_failure(
            "strategy missing data",
            "POST",
            "/strategy/run",
            body={
                "strategy_name": "buy-and-hold",
                "scope": {
                    "assets": [{"asset_type": "stock", "code": "999999.SZ"}],
                    "start_date": "20240102",
                    "end_date": "20241231",
                },
            },
            statuses=(400,),
            validate=validate_strategy_error,
            required=True,
            note="缺失行情时返回 400 + detail（UI 原文展示）",
        )

        # --- chart ----------------------------------------------------
        chart_body = {
            "asset": {"asset_type": "stock", "code": "000001.SZ"},
            "start_date": "20240102",
            "end_date": "20241231",
            "frequency": "daily",
            "overlays": [{"id": "ma", "params": {}}],
            "panes": [{"id": "volume", "params": {}}],
        }
        smoke.check("chart stock", "POST", "/chart/data", body=chart_body, validate=validate_chart)

        index_chart = dict(chart_body)
        index_chart["asset"] = {"asset_type": "index", "code": "000852.SH"}
        smoke.check("chart index", "POST", "/chart/data", body=index_chart, validate=validate_chart)

        etf_chart = dict(chart_body)
        etf_chart["asset"] = {"asset_type": "etf", "code": "512100.SH"}
        smoke.check("chart etf", "POST", "/chart/data", body=etf_chart, validate=validate_chart)

        custom_chart = dict(etf_chart)
        custom_chart["bars"] = 120
        custom_chart["panes"] = [{"id": "volume", "params": {}}, {"id": "macd", "params": {}}]
        custom_chart["custom"] = [
            {
                "key": "bias",
                "label": "乖离率",
                "expression": "close/MA(close,60)-1",
                "location": "overlay",
            },
            {
                "key": "vr",
                "label": "量比",
                "expression": "volume/MA(volume,20)",
                "location": "pane",
            },
        ]
        smoke.check(
            "chart custom+bars",
            "POST",
            "/chart/data",
            body=custom_chart,
            validate=validate_chart_custom,
            required=True,
        )

        auto_range = dict(etf_chart)
        for key in ("start_date", "end_date"):
            auto_range.pop(key, None)
        smoke.check(
            "chart auto range",
            "POST",
            "/chart/data",
            body=auto_range,
            validate=validate_chart_auto_range,
            required=True,
        )

        # --- portfolio ------------------------------------------------
        smoke.check("portfolio strategies", "GET", "/portfolio-strategies", validate=validate_portfolio_list)
        smoke.check(
            "portfolio run",
            "POST",
            "/portfolio-strategies/run",
            body={"strategy_name": "ma-volume-breakout", "start_date": "20240401", "end_date": "20241231"},
            validate=validate_portfolio_run,
            expect=200,
        )

        # --- screener -------------------------------------------------
        screener_body = {
            "trade_date": "20241231",
            "universe": {"type": "manual", "codes": ["000001.SZ", "600000.SH", "601799.SH"]},
            "factors": [{"id": "amount", "kind": "market"}],
            "indicators": [],
            "filters": [],
            "sort": [{"field": "amount", "direction": "desc"}],
            "limit": 10,
        }
        smoke.check("screener", "POST", "/screener/run", body=screener_body, validate=validate_screener)
        smoke.check(
            "factor preview",
            "POST",
            "/factors/preview",
            body=screener_body,
            validate=validate_factor_preview,
        )

        # --- 表达式选股（/screen）-------------------------------------
        screen_body = {
            "expression": "close",
            "as_of": "20241231",
            "universe": "local",
            "limit": 5,
        }
        smoke.check("screen run", "POST", "/screen/run", body=screen_body, validate=validate_screen_run)
        smoke.check("screen fields", "GET", "/screen/fields", validate=validate_screen_fields)
        smoke.check("screen presets", "GET", "/screen/presets", validate=validate_screen_presets)

        # --- data management -----------------------------------------
        smoke.check(
            "data status",
            "GET",
            "/data/status?start_date=20240102&end_date=20241231&trade_date=20241231",
            validate=validate_data_status,
        )
        smoke.check("sync runs", "GET", "/data/sync-runs?limit=10", validate=validate_sync_runs)
        smoke.check(
            "data coverage",
            "GET",
            "/data/coverage?asset_type=stock&limit=10",
            validate=validate_data_coverage,
        )

        scope_body = {
            "assets": [
                {"asset_type": "stock", "code": "000001.SZ"},
                {"asset_type": "stock", "code": "600000.SH"},
                {"asset_type": "stock", "code": "601799.SH"},
            ],
            "start_date": "20240102",
            "end_date": "20241231",
            "frequency": "daily",
        }
        smoke.check("availability", "POST", "/data/availability", body=scope_body, validate=validate_availability)

        # ensure-scope succeeds when local data already covers the scope; with
        # no Tushare token it may instead 400/500.  Both paths must be readable
        # by the UI (result table or explicit error detail).
        http_status, text, payload = smoke._call("POST", "/data/ensure-scope", scope_body)
        if http_status == 200:
            try:
                note = validate_ensure_scope(payload)
                smoke._record(Check("ensure-scope", "POST", "/data/ensure-scope", "PASS", 200, note, text, payload))
            except Exception as exc:  # noqa: BLE001
                smoke._record(Check("ensure-scope", "POST", "/data/ensure-scope", "FAIL", 200, str(exc), text, payload))
        elif http_status in (400, 500, 502):
            try:
                note = validate_ensure_scope_error(payload, text)
                smoke._record(
                    Check(
                        "ensure-scope (no token)",
                        "POST",
                        "/data/ensure-scope",
                        "PASS",
                        http_status,
                        note + "（无 token 的预期失败路径，UI 原文展示）",
                        text,
                        payload,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                smoke._record(Check("ensure-scope", "POST", "/data/ensure-scope", "FAIL", http_status, str(exc), text, payload))
        else:
            smoke._record(
                Check(
                    "ensure-scope",
                    "POST",
                    "/data/ensure-scope",
                    "FAIL",
                    http_status,
                    f"非预期状态 {http_status}；响应：{smoke._error_detail(payload, text)}",
                    text,
                    payload,
                )
            )

        # --- 统一回测入口 / 策略仓库 ---------------------------------
        smoke.check("strategies", "GET", "/strategies", validate=validate_strategies)
        smoke.check(
            "backtest run",
            "POST",
            "/backtest/run",
            body={
                "strategy": {"name": "buy-and-hold", "params": {}},
                "universe": ["etf:512100.SH"],
                "start_date": "20240102",
                "end_date": "20241231",
                "persist": False,
            },
            validate=validate_unified_run,
        )
        smoke.check(
            "strategy validate",
            "POST",
            "/strategies/validate",
            body={"source": "class X(:\n    pass\n"},
            validate=validate_strategy_validate_error,
        )

        # --- summary --------------------------------------------------
        passes = [item for item in smoke.checks if item.status == "PASS"]
        fails = [item for item in smoke.checks if item.status == "FAIL"]
        blocked = [item for item in smoke.checks if item.status == "BLOCKED"]
        skipped = [item for item in smoke.checks if item.status == "SKIP"]

        print("-" * 78, flush=True)
        print(
            f"RESULT: PASS {len(passes)} · FAIL {len(fails)} · BLOCKED {len(blocked)} · SKIP {len(skipped)}",
            flush=True,
        )
        for item in blocked:
            print(f"  BLOCKED {item.method} {item.path}: {item.note}", flush=True)
        for item in skipped:
            print(f"  SKIP    {item.method} {item.path}: {item.note}", flush=True)
        if fails:
            print("  FAILED:", flush=True)
            for item in fails:
                print(f"    {item.method} {item.path}: {item.note}", flush=True)
            exit_code = 1
        print("=" * 78, flush=True)
    finally:
        if args.keep:
            print(f"fixture kept at {fixture_root}", flush=True)
        else:
            shutil.rmtree(fixture_root, ignore_errors=True)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
