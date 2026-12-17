"""Built-in local-file adapters for strategy input providers."""

from __future__ import annotations

from typing import Any

from app.market.input_providers.registry import InputProviderRegistry, ProviderContext, ProviderResult


def build_builtin_registry() -> InputProviderRegistry:
    """Return the default local warehouse and AMV provider set."""
    registry = InputProviderRegistry()
    registry.register("bars", "warehouse", _warehouse_bars)
    registry.register("bars", "amv_reference", _amv_reference_bars)
    registry.register("series", "amv", _amv_series)
    registry.register("feature", "daily_basic", _daily_basic)
    registry.register("feature", "st_status", _st_status)
    registry.register("feature", "circ_mv", _circ_mv)
    registry.register("dataset", "daily_basic", _observations)
    registry.register("dataset", "financials", _observations)
    registry.register("selection", "b1", _b1_selection)
    return registry


def _result(
    *,
    name: str,
    value: Any,
    identities: list[dict[str, Any]],
    excluded_assets: list[dict[str, str]] | None = None,
) -> ProviderResult:
    return ProviderResult(
        value=value,
        input_identities=tuple(identities),
        excluded_assets=tuple(excluded_assets or ()),
        provider_id=f"qbw.local.{name}",
        provider_version="1",
    )


def _warehouse_bars(context: ProviderContext) -> ProviderResult:
    from app.data.storage.parquet_store import MarketDataStore
    from app.market.input_providers.warehouse import PinnedFile, WarehouseBars
    from app.market.strategy_inputs import (
        _prepare_warehouse_bars, _resolve_data_dir, _warehouse_assets, _report_progress,
    )

    req = context.requirements
    if req.bars and req.universe == "all_a":
        directory = _resolve_data_dir(context.settings)
        store = MarketDataStore(directory)
        files = {
            asset.key: PinnedFile.pin(store.daily_bars_path(asset.asset_type, asset.code))
            for asset in _warehouse_assets(req, context.scope, directory)
        }
        source = WarehouseBars(files, context.scope, req.bars)
        calendars = source.calendars(_report_progress, directory=directory)
        return ProviderResult(
            value=calendars, bar_source=source, provider_id="qbw.local.warehouse.bars", provider_version="2",
            input_identities=tuple(f.identity(k, "daily") for k, f in files.items()),
        )
    identities: list[dict[str, Any]] = []
    bars, excluded = _prepare_warehouse_bars(
        context.requirements,
        context.scope,
        _resolve_data_dir(context.settings),
        identities,
        connection=context.read_context,
    )
    return _result(name="warehouse.bars", value=bars, identities=identities, excluded_assets=excluded)


def _observations(context: ProviderContext) -> ProviderResult:
    from app.backtest.data import FinancialRequest
    from app.data.storage.parquet_store import MarketDataStore
    from app.market.input_providers.datasets import Observations
    from app.market.scope import AssetRef, AssetType
    from app.market.strategy_inputs import _resolve_data_dir

    request = next(item for item in context.requirements.datasets if item.name == context.name)
    if isinstance(request, FinancialRequest) != (context.name == "financials"):
        raise ValueError("financials requires FinancialRequest, daily_basic requires FeatureRequest")
    store = MarketDataStore(_resolve_data_dir(context.settings))
    path = store.financials_path if context.name == "financials" else store.daily_basic_path
    assets = (AssetRef.parse(key) for key in context.bars)
    paths = {asset.key: path(asset.code) for asset in assets if asset.asset_type == AssetType.STOCK}
    reader = Observations(paths, request, context.scope)
    return _result(name=context.name, value=reader, identities=[
        file.identity(key, context.name) for key, file in reader.files.items()
    ])


def _amv_reference_bars(context: ProviderContext) -> ProviderResult:
    from app.market.strategy_inputs import _prepare_amv_reference, _resolve_data_dir

    identities: list[dict[str, Any]] = []
    bars = _prepare_amv_reference(
        context.requirements,
        context.scope,
        _resolve_data_dir(context.settings),
        identities,
    )
    return _result(name="amv_reference.bars", value=bars, identities=identities)


def _amv_series(context: ProviderContext) -> ProviderResult:
    from app.market.strategy_inputs import _prepare_series, _resolve_data_dir

    identities: list[dict[str, Any]] = []
    series = _prepare_series(
        context.requirements,
        context.scope,
        _resolve_data_dir(context.settings),
        identities,
    )["amv"]
    return _result(name="amv.series", value=series, identities=identities)


def _daily_basic(context: ProviderContext) -> ProviderResult:
    from app.market.strategy_inputs import _prepare_daily_basic, _resolve_data_dir

    identities: list[dict[str, Any]] = []
    frame = _prepare_daily_basic(
        dict(context.bars),
        context.scope,
        _resolve_data_dir(context.settings),
        identities,
        connection=context.read_context,
    )
    return _result(name="daily_basic", value=frame, identities=identities)


def _st_status(context: ProviderContext) -> ProviderResult:
    from app.market.strategy_inputs import _prepare_st_status, _resolve_data_dir

    identities: list[dict[str, Any]] = []
    frame = _prepare_st_status(dict(context.bars), context.scope, _resolve_data_dir(context.settings), identities)
    return _result(name="st_status", value=frame, identities=identities)


def _circ_mv(context: ProviderContext) -> ProviderResult:
    from app.market.strategy_inputs import _prepare_circ_mv, _resolve_data_dir

    identities: list[dict[str, Any]] = []
    frame = _prepare_circ_mv(dict(context.bars), _resolve_data_dir(context.settings), identities)
    return _result(name="circ_mv", value=frame, identities=identities)


def _b1_selection(context: ProviderContext) -> ProviderResult:
    from app.market.strategy_inputs import _prepare_b1_selection, _resolve_data_dir

    identities: list[dict[str, Any]] = []
    frame = _prepare_b1_selection(
        dict(context.bars),
        context.scope,
        _resolve_data_dir(context.settings),
        identities,
        connection=context.read_context,
    )
    return _result(name="b1", value=frame, identities=identities)


__all__ = ["build_builtin_registry"]
