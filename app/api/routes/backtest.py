"""统一回测入口 + 策略仓库（网页上直接编辑策略代码）。

* ``POST /backtest/run`` —— **唯一的回测入口**。标的数量由 ``universe``
  决定（1 个就是单标的，N 个就是组合），引擎只有一条代码路径；
  具体买卖什么、何时买卖由策略决定。
* ``GET/PUT/DELETE /strategies/*`` —— 用户策略的读写；保存前先编译校验。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.backtest.runs import BacktestRunStatus, BacktestRunStore
from app.backtest.unified import UnifiedBacktest
from app.backtest.analysis import analyze_trades
from app.core.config import Settings
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.history import MarketHistoryService
from app.market.scope import AdjustMode, AssetRef, AssetType, MarketScope
from app.screener.screen import build_screener
from app.strategy import loader
from app.strategy.base import BaseStrategy, StrategyContext, StrategyResult
from app.strategy.registry import get_strategy, list_strategies

router = APIRouter(tags=["backtest"])


class StrategyRefIn(BaseModel):
    name: Optional[str] = None
    source: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)


class BacktestRunIn(BaseModel):
    strategy: StrategyRefIn
    universe: List[str] = Field(default_factory=list, max_length=8000)
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    initial_cash: float = 1_000_000.0
    adjust: AdjustMode = AdjustMode.HFQ
    persist: bool = True


class StrategySourceIn(BaseModel):
    source: str


@router.post("/backtest/run")
def backtest_run(request: Request, body: BacktestRunIn) -> Any:  # noqa: ANN401 - 成功/失败都返回 JSON
    settings: Settings = request.app.state.settings
    try:
        items = _expand_universe(body.universe, settings)
        assets = _parse_universe(items)
        scope = MarketScope(
            assets=assets,
            start_date=body.start_date,
            end_date=body.end_date,
            adjust=body.adjust,
        )
        strategy_kind, strategy = _resolve_strategy(body.strategy)
        market_data = _load_market_data(settings, scope)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    run_store = BacktestRunStore(settings.paths.result_dir)
    run_record = run_store.create(strategy_kind, scope.model_dump(mode="json"))
    try:
        result = _execute(
            strategy_kind,
            strategy,
            scope,
            market_data,
            body.initial_cash,
            str(getattr(request.app.state.settings.paths, "data_dir", "")),
        )
    except ValueError as exc:
        failed = run_store.save_failure(run_record, exc)
        return JSONResponse(status_code=400, content={"detail": str(exc), "backtest_id": failed.backtest_id})
    except Exception as exc:  # noqa: BLE001
        failed = run_store.save_failure(run_record, exc)
        return JSONResponse(status_code=500, content={"detail": str(exc), "backtest_id": failed.backtest_id})

    payload = result.to_dict()
    payload["trade_analysis"] = analyze_trades(result.trades)
    payload["payload"]["entry"] = "backtest/run"
    payload["payload"]["universe"] = [asset.key for asset in assets]
    if body.persist:
        saved = run_store.save_success(run_record, payload)
        if saved.status is BacktestRunStatus.FAILED:
            return JSONResponse(status_code=500, content={"detail": "结果写盘失败"})
        return {"backtest_id": saved.backtest_id, **payload}
    return payload


@router.get("/strategies")
def strategies_list() -> Dict[str, Any]:
    return {"strategies": list_strategies(), "user": loader.list_user_strategies()}


@router.post("/strategies/validate")
def strategies_validate(body: StrategySourceIn) -> Dict[str, Any]:
    return loader.validate_source(body.source)


@router.get("/strategies/{key}")
def strategies_read(key: str) -> Any:  # noqa: ANN401
    try:
        source = loader.read_source(key)
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    return {"key": key, "source": source}


@router.put("/strategies/{key}")
def strategies_save(key: str, body: StrategySourceIn) -> Any:  # noqa: ANN401
    try:
        info = loader.save_source(key, body.source)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    return {"ok": True, "strategy": info.to_dict()}


@router.delete("/strategies/{key}")
def strategies_delete(key: str) -> Any:  # noqa: ANN401
    try:
        loader.delete_strategy(key)
    except ValueError as exc:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
    return {"ok": True, "deleted": key}


# ---------------------------------------------------------------- helpers
def _execute(
    strategy_kind: str,
    strategy: Any,
    scope: MarketScope,
    market_data: Dict[str, Any],
    initial_cash: float,
    data_dir: Optional[str] = None,
) -> StrategyResult:
    from app.strategy.base import StrategySpec, StrategyType

    if isinstance(strategy, StrategySpec):
        if strategy.strategy_type is StrategyType.SIGNAL:
            from app.backtest.engine import BacktestEngine

            return BacktestEngine(initial_cash=initial_cash).run(strategy.strategy, scope, market_data)
        return strategy.strategy.run(StrategyContext(scope=scope, market_data=market_data))
    if isinstance(strategy, BaseStrategy):
        # 内置策略（如 amv-0amv）走它自己的逐日状态机，保持历史结果可复现
        return strategy.run(StrategyContext(scope=scope, market_data=market_data))
    screener = build_screener(data_dir)
    engine = UnifiedBacktest(initial_cash=initial_cash, screener=screener)
    assets = {asset.key: asset for asset in scope.assets}
    return engine.run(strategy, market_data, scope, assets)


def _resolve_strategy(ref: StrategyRefIn) -> tuple[str, Any]:
    if ref.source:
        return "inline", loader.compile_strategy(ref.source, key=ref.name or "inline", params=ref.params)
    if not ref.name:
        msg = "strategy.name 与 strategy.source 至少要给一个"
        raise ValueError(msg)
    try:
        return ref.name, get_strategy(ref.name, ref.params)
    except ValueError:
        pass
    try:
        source = loader.read_source(ref.name)
    except ValueError as exc:
        raise ValueError(f"策略不存在：{ref.name}") from exc
    return ref.name, loader.compile_strategy(source, key=ref.name, params=ref.params)


def _expand_universe(items: List[str], settings: Settings) -> List[str]:
    """把 ``all`` / ``all:stock`` 展开成本地已有的全部标的（供全市场回测）。"""
    from pathlib import Path

    from app.data.storage.parquet_store import MarketDataStore

    base = Path(MarketDataStore(settings.paths.data_dir).base_dir)
    expanded: List[str] = []
    for raw in items:
        value = (raw or "").strip().lower()
        if value in {"all", "all:stock", "all:etf", "all:index"}:
            wanted = ["stock", "etf", "index"] if value == "all" else [value.split(":", 1)[1]]
            for asset_type in wanted:
                for item in sorted((base / asset_type / "daily").glob("code=*")):
                    code = item.name.split("=", 1)[1]
                    if (item / "data.parquet").exists() and not code.endswith(".BJ"):
                        expanded.append(f"{asset_type}:{code}")
            continue
        expanded.append(raw)
    return expanded


def _parse_universe(items: List[str]) -> List[AssetRef]:
    if not items:
        msg = "universe 不能为空：至少给一个标的（例如 etf:512100.SH）"
        raise ValueError(msg)
    assets: List[AssetRef] = []
    seen = set()
    for raw in items:
        text = (raw or "").strip()
        if not text:
            continue
        asset = _parse_asset(text)
        if asset.key in seen:
            continue
        seen.add(asset.key)
        assets.append(asset)
    if not assets:
        msg = "universe 没有可解析的标的"
        raise ValueError(msg)
    return assets


def _parse_asset(text: str) -> AssetRef:
    if ":" in text:
        head, code = text.split(":", 1)
        try:
            asset_type = AssetType(head.strip().lower())
        except ValueError as exc:
            raise ValueError(f"不认识的标的类型：{head}") from exc
        return AssetRef(asset_type=asset_type, code=code.strip())
    code = text.upper().replace("SH.", "").replace("SZ.", "")
    if code.isdigit() and len(code) == 6:
        if code.startswith(("51", "56", "58", "159")):
            return AssetRef(asset_type=AssetType.ETF, code=f"{code}.SH" if code[0] == "5" else f"{code}.SZ")
        if code.startswith(("000", "399", "932")):
            return AssetRef(asset_type=AssetType.INDEX, code=f"{code}.SH" if code.startswith("000") else f"{code}.SZ")
        return AssetRef(asset_type=AssetType.STOCK, code=f"{code}.SH" if code[0] in "56" else f"{code}.SZ")
    msg = f"标的写法不对：{text}（用 etf:512100.SH 或 512100.SH）"
    raise ValueError(msg)


def _load_market_data(settings: Settings, scope: MarketScope) -> Dict[str, Any]:
    store = MarketDataStore(settings.paths.data_dir)
    missing = [asset.key for asset in scope.assets if not store.has_daily_bars(asset.asset_type, asset.code)]
    if missing:
        msg = f"本地缺少日线数据：{', '.join(missing)}。请先在「数据」页同步，或改用已有标的。"
        raise ValueError(msg)
    return MarketHistoryService(DuckDBMarketData(store)).query(scope)
