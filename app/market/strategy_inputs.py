"""Prepare declared local data for the single backtest engine.

This module only reads and normalizes market inputs. It has no simulation loop,
provider calls, or result writes.
"""

from __future__ import annotations

import hashlib
from bisect import bisect_left, bisect_right
import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

import duckdb
import numpy as np
import pandas as pd

from app.backtest.data import DataRequirements, EngineData, normalize_daily_date
from app.universe.catalog import prepare_references
from app.universe.timeline import ReferenceData
from app.core.paths import amv_reference_data_dir, amv_series_dir
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AssetRef, AssetType, Frequency, MarketScope


_AMV_REFERENCE_FILE_BY_ASSET = {
    "index:932000.CSI": "idx2000.csv",
    "index:932000.SH": "idx2000.csv",
    "index:000905.SH": "idx500.csv",
    "index:000300.SH": "idx300.csv",
    "etf:512100.SH": "etf512100_qfq.csv",
    "etf:510300.SH": "etf510300.csv",
    "etf:510500.SH": "etf510500.csv",
}
_REQUIRED_BAR_COLUMNS = ("trade_date", "open", "high", "low", "close")
_OPTIONAL_BAR_COLUMNS = ("volume", "amount", "adj_factor", "raw_close", "pct_chg")
_WAREHOUSE_BAR_PROJECTION_FIELDS = (*_REQUIRED_BAR_COLUMNS, *_OPTIONAL_BAR_COLUMNS, "vol")
_ACTIVE_PROGRESS: ContextVar[Callable[[int, int | None, str], None] | None] = ContextVar(
    "strategy_input_progress", default=None
)


@dataclass(frozen=True)
class _ProviderInvocation:
    value: Any
    normalized_bars: bool = False
    bar_source: Any | None = None


def _report_progress(message: str, progress: Callable[[int, int | None, str], None] | None = None) -> None:
    reporter = progress if progress is not None else _ACTIVE_PROGRESS.get()
    if reporter is not None:
        reporter(0, None, message if message.startswith("准备：") else f"准备：{message}")


def prepare_engine_data(
    requirements: DataRequirements,
    scope: MarketScope,
    settings: Any,
    *,
    registry: Any | None = None,
    progress: Callable[[int, int | None, str], None] | None = None,
) -> EngineData:
    """Prepare only the declared inputs through named, read-only providers."""
    from app.market.input_providers.builtin import build_builtin_registry
    from app.market.input_providers.registry import InputProviderRegistry

    _validate_requirements(requirements, scope)
    active_registry = build_builtin_registry() if registry is None else registry
    if not isinstance(active_registry, InputProviderRegistry):
        raise TypeError("registry must be an InputProviderRegistry")
    identities: list[dict[str, Any]] = []
    excluded_assets: list[dict[str, str]] = []
    provider_runs: list[dict[str, Any]] = []
    _report_progress("初始化回测输入", progress)
    references = ReferenceData()
    pricing = requirements
    if requirements.pools or requirements.valuation_indices:
        _report_progress("读取历史标的池与估值", progress)
        references = prepare_references(_resolve_data_dir(settings), requirements, identities)
        if requirements.assets and references.listed_from and scope.end_date:
            unborn = {key for key in requirements.assets if references.listed_from.get(key, "") > scope.end_date}
            if unborn:
                assets = tuple(k for k in requirements.assets if k not in unborn)
                if not assets:
                    raise ValueError("回测结束日前所选标的均未上市，请调整日期或权重")
                pricing = replace(requirements, assets=assets)
                excluded_assets.extend({"asset": k, "reason": "not_yet_listed"} for k in sorted(unborn))
    needs_warehouse_connection = (
        requirements.price_source == "warehouse" or "daily_basic" in requirements.features
    )
    with _prepare_connection(needs_warehouse_connection) as connection:
        _report_progress(f"读取行情 {requirements.price_source}", progress)
        bars_result = _invoke_provider(
            active_registry,
            "bars",
            requirements.price_source,
            pricing,
            scope,
            settings,
            bars={},
            features={},
            connection=connection,
            provider_runs=provider_runs,
            identities=identities,
            excluded_assets=excluded_assets,
            progress=progress,
        )
        bars, scope_excluded = _prepare_provider_bars(
            bars_result.value,
            pricing,
            scope,
            already_prepared=bars_result.normalized_bars,
            progress=progress,
        )
        excluded_assets.extend(scope_excluded)

        series: dict[str, pd.Series] = {}
        for name in requirements.series:
            _report_progress(f"读取序列 {name}", progress)
            provider_result = _invoke_provider(
                active_registry,
                "series",
                name,
                requirements,
                scope,
                settings,
                bars=bars,
                features={},
                connection=connection,
                provider_runs=provider_runs,
                identities=identities,
                excluded_assets=excluded_assets,
                progress=progress,
            )
            series[name] = _prepare_provider_series(
                provider_result.value, name, scope, requirements.warmup_bars
            )

        features: dict[str, pd.DataFrame] = {}
        for name in requirements.features:
            _report_progress(f"读取特征 {name}", progress)
            provider_result = _invoke_provider(
                active_registry,
                "feature",
                name,
                requirements,
                scope,
                settings,
                bars=bars,
                features=features,
                connection=connection,
                provider_runs=provider_runs,
                identities=identities,
                excluded_assets=excluded_assets,
                progress=progress,
            )
            features[name] = _prepare_provider_frame(
                "feature", name, provider_result.value, bars, scope, progress=progress
            )

        datasets = {}
        for request in requirements.datasets:
            _report_progress(f"登记按需数据 {request.name}", progress)
            datasets[request.name] = _invoke_provider(
                active_registry, "dataset", request.name, requirements, scope, settings,
                bars=bars, features=features, connection=connection, provider_runs=provider_runs,
                identities=identities, excluded_assets=excluded_assets, progress=progress,
            ).value

        selections: dict[str, pd.DataFrame] = {}
        if requirements.selection is not None:
            _report_progress(f"读取选股面板 {requirements.selection}", progress)
            provider_result = _invoke_provider(
                active_registry,
                "selection",
                requirements.selection,
                requirements,
                scope,
                settings,
                bars=bars,
                features=features,
                connection=connection,
                provider_runs=provider_runs,
                identities=identities,
                excluded_assets=excluded_assets,
                progress=progress,
            )
            selections[requirements.selection] = _prepare_provider_frame(
                "selection", requirements.selection, provider_result.value, bars, scope, progress=progress
            )

        prepared = EngineData(
            references=references,
            bars=bars,
            series=series,
            features=features,
            selections=selections,
            bar_source=bars_result.bar_source,
            datasets=datasets,
            screener=_prepare_screener(bars, features, progress=progress, bar_source=bars_result.bar_source,
                                       daily_data=datasets.get("daily_basic")),
            provenance={
                "requirements": asdict(requirements),
                "excluded_assets": excluded_assets,
                "provider_runs": provider_runs,
                "input_identities": sorted(
                    identities,
                    key=lambda item: (str(item.get("kind")), str(item.get("asset")), str(item.get("path"))),
                ),
            },
        )
    _report_progress("回测输入准备完成", progress)
    return prepared


@contextmanager
def _prepare_connection(enabled: bool) -> Iterator[duckdb.DuckDBPyConnection | None]:
    if not enabled:
        yield None
        return
    connection = duckdb.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def _validate_requirements(requirements: DataRequirements, scope: MarketScope) -> None:
    if requirements.universe not in {"explicit", "all_a"}:
        raise ValueError(f"unsupported data universe: {requirements.universe}")
    if requirements.price_source == "amv_reference" and requirements.universe != "explicit":
        raise ValueError("AMV reference prices require an explicit asset list")
    if scope.frequency is not Frequency.DAILY:
        raise ValueError(f"strategy inputs currently support daily frequency only, got {scope.frequency.value}")
    if requirements.warmup_bars < 0:
        raise ValueError("warmup_bars must be nonnegative")


def _invoke_provider(
    registry: Any,
    kind: str,
    name: str,
    requirements: DataRequirements,
    scope: MarketScope,
    settings: Any,
    *,
    bars: Mapping[str, pd.DataFrame],
    features: Mapping[str, pd.DataFrame],
    connection: duckdb.DuckDBPyConnection | None,
    provider_runs: list[dict[str, Any]],
    identities: list[dict[str, Any]],
    excluded_assets: list[dict[str, str]],
    progress: Callable[[int, int | None, str], None] | None = None,
) -> Any:
    from app.market.input_providers.registry import ProviderResult, provider_context
    from app.market.input_providers.builtin import _amv_reference_bars, _warehouse_bars

    provider = registry.resolve(kind, name)
    normalized_bars = kind == "bars" and (
        provider is _warehouse_bars or provider is _amv_reference_bars
    )
    context = provider_context(
        name=name,
        requirements=requirements,
        scope=scope,
        settings=settings,
        bars=bars,
        features=features,
        read_context=connection,
    )
    token = _ACTIVE_PROGRESS.set(progress if progress is not None else _ACTIVE_PROGRESS.get())
    try:
        result = provider(context)
    finally:
        _ACTIVE_PROGRESS.reset(token)
    if not isinstance(result, ProviderResult):
        raise TypeError(f"{kind} provider {name!r} must return ProviderResult")
    _validate_provider_value(kind, name, result.value)
    provider_runs.append(
        {
            "kind": kind,
            "name": name,
            "provider_id": result.provider_id,
            "provider_version": result.provider_version,
            "input_identities": [dict(item) for item in result.input_identities],
            "excluded_assets": [dict(item) for item in result.excluded_assets],
        }
    )
    identities.extend(dict(item) for item in result.input_identities)
    excluded_assets.extend(dict(item) for item in result.excluded_assets)
    return _ProviderInvocation(value=result.value, normalized_bars=normalized_bars, bar_source=result.bar_source)


def _validate_provider_value(kind: str, name: str, value: Any) -> None:
    if kind == "dataset":
        if not callable(getattr(value, "history", None)) or not callable(getattr(value, "cross_section", None)):
            raise TypeError(f"dataset {name!r} must support history and cross_section")
        return
    if kind == "bars":
        if not isinstance(value, Mapping):
            raise TypeError(f"bars provider {name!r} must return a mapping of asset keys to DataFrames")
        for asset, frame in value.items():
            if not isinstance(frame, pd.DataFrame):
                raise TypeError(f"bars provider {name!r} value for {asset!r} must be a DataFrame")
        return
    if kind == "series":
        if not isinstance(value, pd.Series):
            raise TypeError(f"series provider {name!r} must return a pandas Series")
        return
    if kind not in {"feature", "selection"}:
        raise ValueError(f"unsupported provider kind: {kind!r}")
    if not isinstance(value, pd.DataFrame):
        raise TypeError(f"{kind} provider {name!r} must return a DataFrame")
    required = {"trade_date", "asset"} if kind == "feature" else {"trade_date", "code", "score"}
    missing = required - set(value.columns)
    if missing:
        raise ValueError(f"{kind} provider {name!r} is missing columns: {', '.join(sorted(missing))}")


def _prepare_provider_bars(
    value: Mapping[str, pd.DataFrame],
    requirements: DataRequirements,
    scope: MarketScope,
    *,
    already_prepared: bool = False,
    progress: Callable[[int, int | None, str], None] | None = None,
) -> tuple[dict[str, pd.DataFrame], list[dict[str, str]]]:
    declared = {asset.key for asset in _declared_assets(requirements, scope)}
    prepared: dict[str, pd.DataFrame] = {}
    excluded: list[dict[str, str]] = []
    total = len(value)
    _report_progress(f"标准化行情 0/{total} 资产", progress)
    for index, (raw_key, source) in enumerate(value.items(), start=1):
        asset = AssetRef.parse(str(raw_key))
        if asset.key not in declared:
            raise ValueError(f"bars provider returned undeclared asset {asset.key}")
        if requirements.universe == "all_a" and asset.asset_type is not AssetType.STOCK:
            raise ValueError(f"all_a bars provider returned non-stock asset {asset.key}")
        if already_prepared:
            frame = source
        else:
            frame = _normalize_bars(source, asset.key)
            frame = _window_sorted_frame(frame, scope, requirements.bar_warmup)
        if frame.empty:
            if requirements.universe == "all_a":
                excluded.append({"asset": asset.key, "reason": "no_rows_in_scope"})
                continue
            raise ValueError(f"required daily data has no rows through the requested scope for {asset.key}")
        prepared[asset.key] = frame
        _report_progress(f"标准化行情 {index}/{total} 资产", progress)
    if not prepared:
        raise ValueError("bar provider returned no daily bars for the requested scope")
    missing_explicit = declared - set(prepared)
    if requirements.universe == "explicit" and missing_explicit:
        raise ValueError("bar provider omitted declared assets: " + ", ".join(sorted(missing_explicit)))
    return prepared, excluded


def _prepare_provider_series(
    value: pd.Series, name: str, scope: MarketScope, warmup_bars: int
) -> pd.Series:
    dates = _date_text_series(pd.Series(value.index))
    frame = pd.DataFrame({"trade_date": dates.to_numpy(), "value": value.to_numpy()})
    if frame["trade_date"].duplicated().any():
        raise ValueError(f"series provider {name!r} returned duplicate daily dates")
    frame = frame.sort_values("trade_date").reset_index(drop=True)
    frame = _window_frame(frame, scope, warmup_bars)
    if frame.empty:
        raise ValueError(f"series provider {name!r} has no observations through the requested scope")
    return pd.Series(
        pd.to_numeric(frame["value"], errors="coerce").to_numpy(dtype=float),
        index=pd.to_datetime(frame["trade_date"], format="%Y%m%d"),
        name=value.name or name,
    )


def _prepare_provider_frame(
    kind: str,
    name: str,
    value: pd.DataFrame,
    bars: Mapping[str, pd.DataFrame],
    scope: MarketScope,
    *,
    progress: Callable[[int, int | None, str], None] | None = None,
) -> pd.DataFrame:
    _report_progress(f"归一化{kind} {name}", progress)
    frame = value.copy()
    frame["trade_date"] = _date_text_series(frame["trade_date"])
    frame = frame.loc[frame["trade_date"] != ""].copy()
    # Sparse features and selections touch only a fraction of all asset/days.
    # Search the already sorted calendars, without building a market-wide set per input.
    calendars = {key: source["trade_date"].to_numpy(copy=False) for key, source in bars.items()}

    def valid_day(asset: str, day: str) -> bool:
        dates = calendars.get(asset)
        if dates is None:
            return False
        pos = bisect_left(dates, day)
        return pos < len(dates) and dates[pos] == day
    if kind == "feature":
        unknown_assets = set(frame["asset"].astype(str)) - set(bars)
        if unknown_assets:
            raise ValueError(f"feature provider {name!r} returned undeclared assets: {', '.join(sorted(unknown_assets))}")
        frame = frame.loc[
            [valid_day(str(asset), day) for asset, day in zip(frame["asset"], frame["trade_date"])]
        ].copy()
        order = ["trade_date", "asset"]
        ascending = [True, True]
    else:
        assets_by_code: dict[str, list[str]] = {}
        for key in bars:
            asset = AssetRef.parse(key)
            assets_by_code.setdefault(asset.code, []).append(asset.key)
        frame["code"] = frame["code"].astype(str)
        frame["score"] = pd.to_numeric(frame["score"], errors="coerce")
        frame = frame.dropna(subset=["score"])
        resolved_assets: list[str | None] = []
        for _, row in frame.iterrows():
            code = str(row["code"]).strip()
            explicit = row.get("asset")
            explicit_text = str(explicit).strip() if pd.notna(explicit) else ""
            if explicit_text:
                if ":" not in explicit_text:
                    raise ValueError(
                        f"selection provider {name!r} asset identity must include its asset type: {explicit_text!r}"
                    )
                try:
                    asset = AssetRef.parse(explicit_text)
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"selection provider {name!r} returned invalid asset identity {explicit_text!r}"
                    ) from exc
                if asset.code != code:
                    raise ValueError(
                        f"selection provider {name!r} asset identity {asset.key!r} does not match code {code!r}"
                    )
                resolved_assets.append(asset.key)
                continue
            candidates = assets_by_code.get(code, [])
            if len(candidates) > 1:
                raise ValueError(
                    f"selection provider {name!r} returned ambiguous asset code {code!r}; "
                    "include explicit asset identity"
                )
            resolved_assets.append(candidates[0] if candidates else None)
        frame["asset"] = resolved_assets
        frame = frame.loc[
            [
                valid_day(asset, day)
                for asset, day in zip(frame["asset"], frame["trade_date"])
            ]
        ].copy()
        order = ["trade_date", "score", "code"]
        ascending = [True, False, True]
    if scope.end_date:
        frame = frame.loc[frame["trade_date"] <= str(scope.end_date)]
    return frame.sort_values(order, ascending=ascending).reset_index(drop=True)


def _resolve_data_dir(settings: Any) -> Path:
    path = Path(settings.paths.data_dir).expanduser()
    if not path.is_absolute():
        path = Path(settings.project_root) / path
    return path.resolve()


def _declared_assets(requirements: DataRequirements, scope: MarketScope) -> list[AssetRef]:
    source = requirements.assets or tuple(asset.key for asset in scope.assets)
    assets: list[AssetRef] = []
    seen: set[str] = set()
    for value in source:
        asset = AssetRef.parse(str(value))
        if asset.key not in seen:
            assets.append(asset)
            seen.add(asset.key)
    return assets


def _warehouse_assets(
    requirements: DataRequirements,
    scope: MarketScope,
    data_dir: Path,
) -> list[AssetRef]:
    if requirements.universe == "explicit":
        assets = _declared_assets(requirements, scope)
    else:
        scoped = [asset for asset in scope.assets if asset.asset_type is AssetType.STOCK]
        declared = set(requirements.assets)
        assets = [asset for asset in scoped if not declared or asset.key in declared]
        store = MarketDataStore(data_dir)
        missing = [
            asset.key
            for asset in assets
            if not store.daily_bars_path(asset.asset_type, asset.code).is_file()
        ]
        if missing:
            raise FileNotFoundError(
                "required local daily data file is missing for " + ", ".join(sorted(missing))
            )
    if not assets:
        raise FileNotFoundError(f"no local assets found for universe {requirements.universe!r}")
    return assets


def _prepare_warehouse_bars(
    requirements: DataRequirements,
    scope: MarketScope,
    data_dir: Path,
    identities: list[dict[str, Any]],
    *,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> tuple[dict[str, pd.DataFrame], list[dict[str, str]]]:
    from app.market.input_providers.warehouse import projected_fields

    store = MarketDataStore(data_dir)
    projection = projected_fields(requirements.bars) if requirements.bars else list(_WAREHOUSE_BAR_PROJECTION_FIELDS)
    market_data = DuckDBMarketData(store)
    bars: dict[str, pd.DataFrame] = {}
    excluded: list[dict[str, str]] = []
    assets = _warehouse_assets(requirements, scope, data_dir)
    total = len(assets)
    _report_progress(f"读取行情 0/{total} 资产")
    for index, asset in enumerate(assets, start=1):
        path = store.daily_bars_path(asset.asset_type, asset.code)
        if not path.is_file():
            if requirements.universe == "explicit":
                raise ValueError(f"No local market data is available for requested asset {asset.key}")
            raise FileNotFoundError(f"required daily data is missing for {asset.key}: {path}")
        source = market_data.history(
            asset_type=asset.asset_type,
            code=asset.code,
            end_date=scope.end_date,
            projection_fields=projection,
            adjust=scope.adjust,
            connection=connection,
        )
        frame = _normalize_bars(source, asset.key)
        if requirements.bars:
            if "raw_close" in projection and "raw_close" not in frame:
                frame["raw_close"] = frame["close"]
            missing = set(requirements.bars.fields) - set(frame)
            if missing:
                raise ValueError(f"missing requested bar fields for {asset.key}: {sorted(missing)}")
        frame = _window_sorted_frame(frame, scope, requirements.bar_warmup)
        if frame.empty:
            if requirements.universe == "all_a":
                excluded.append({"asset": asset.key, "reason": "no_rows_in_scope"})
                continue
            raise ValueError(f"required daily data has no rows through the requested scope for {asset.key}")
        bars[asset.key] = frame
        identities.append(_frame_identity(path, frame, source="warehouse", kind="daily", asset=asset.key))
        _report_progress(f"读取行情 {index}/{total} 资产")
    if not bars:
        if excluded:
            assets = ", ".join(item["asset"] for item in excluded)
            raise ValueError(
                f"all local stocks have no daily rows through the requested scope: {assets}"
            )
        raise FileNotFoundError(f"no local assets found for universe {requirements.universe!r}")
    return bars, excluded


def _prepare_amv_reference(
    requirements: DataRequirements,
    scope: MarketScope,
    data_dir: Path,
    identities: list[dict[str, Any]],
) -> dict[str, pd.DataFrame]:
    directory = amv_reference_data_dir(data_dir).resolve()
    bars: dict[str, pd.DataFrame] = {}
    assets = _declared_assets(requirements, scope)
    total = len(assets)
    _report_progress(f"读取AMV行情 0/{total} 资产")
    for index, asset in enumerate(assets, start=1):
        filename = _AMV_REFERENCE_FILE_BY_ASSET.get(asset.key)
        if filename is None:
            raise ValueError(f"no portable AMV reference mapping for {asset.key}")
        path = directory / filename
        if not path.is_file():
            raise FileNotFoundError(f"required AMV reference price file is missing for {asset.key}: {path.name}")
        source = pd.read_csv(path)
        frame = _normalize_bars(source, asset.key, date_column="date")
        frame = _window_sorted_frame(frame, scope, requirements.bar_warmup)
        if frame.empty:
            raise ValueError(f"AMV reference prices have no rows through the requested scope for {asset.key}")
        bars[asset.key] = frame
        identities.append(_frame_identity(path, frame, source="amv_reference", kind="daily", asset=asset.key))
        _report_progress(f"读取AMV行情 {index}/{total} 资产")
    if not bars:
        raise ValueError("AMV reference requirements must declare at least one asset")
    return bars


def _prepare_series(
    requirements: DataRequirements,
    scope: MarketScope,
    data_dir: Path,
    identities: list[dict[str, Any]],
) -> dict[str, pd.Series]:
    directory = amv_series_dir(data_dir).resolve()
    values_path = directory / "amv_partial.npy"
    calendar_path = directory / "calendar.json"
    for path in (values_path, calendar_path):
        if not path.is_file():
            raise FileNotFoundError(f"required AMV input is missing: {path.name}")
    values = np.asarray(np.load(values_path, allow_pickle=False), dtype=float)
    dates_raw = json.loads(calendar_path.read_text(encoding="utf-8"))
    if len(values) != len(dates_raw):
        raise ValueError(f"AMV series/calendar length mismatch: {len(values)} values for {len(dates_raw)} dates")
    frame = pd.DataFrame(
        {
            "trade_date": _date_text_series(pd.Series(dates_raw)).to_list(),
            "value": values,
        }
    )
    frame = frame.loc[pd.to_numeric(frame["value"], errors="coerce") > 0].copy()
    frame = _window_frame(frame, scope, requirements.warmup_bars)
    if frame.empty:
        raise ValueError("AMV series has no observations through the requested scope")
    identities.extend(
        [
            _file_identity(values_path, source="amv_reference", kind="series", asset=None),
            _file_identity(calendar_path, source="amv_reference", kind="calendar", asset=None),
        ]
    )
    values_series = pd.Series(
        frame["value"].to_numpy(dtype=float),
        index=pd.to_datetime(frame["trade_date"], format="%Y%m%d"),
        name="amv",
    )
    return {"amv": values_series}


def _with_volume_column(frame: pd.DataFrame) -> pd.DataFrame:
    """Use the canonical field when both aliases are present. Never copy price buffers here."""
    if "volume" not in frame and "vol" in frame:
        return frame.rename(columns={"vol": "volume"}, copy=False)
    return frame


def _normalize_bars(source: pd.DataFrame, asset: str, *, date_column: str = "trade_date") -> pd.DataFrame:
    if source.empty:
        return pd.DataFrame(columns=[*_REQUIRED_BAR_COLUMNS, *_OPTIONAL_BAR_COLUMNS])
    frame = _with_volume_column(source).copy()
    if date_column not in frame.columns:
        if "trade_date" in frame.columns:
            date_column = "trade_date"
        else:
            raise ValueError(f"daily input for {asset} is missing {date_column!r}")
    frame["trade_date"] = _date_text_series(frame[date_column])
    missing = [column for column in _REQUIRED_BAR_COLUMNS[1:] if column not in frame.columns]
    if missing:
        raise ValueError(f"daily input for {asset} is missing columns: {', '.join(missing)}")
    keep = [*_REQUIRED_BAR_COLUMNS, *(column for column in _OPTIONAL_BAR_COLUMNS if column in frame.columns)]
    frame = frame.loc[:, keep]
    for column in keep[1:]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["trade_date"])
    duplicate_dates = frame.loc[frame["trade_date"].duplicated(keep=False), "trade_date"].astype(str).unique()
    if len(duplicate_dates):
        joined = ", ".join(sorted(duplicate_dates))
        raise ValueError(f"daily input for {asset} has duplicate bar dates: {joined}")
    return frame.sort_values("trade_date").reset_index(drop=True)


def _window_frame(frame: pd.DataFrame, scope: MarketScope, warmup_bars: int) -> pd.DataFrame:
    if frame.empty:
        return frame.copy()
    end = scope.end_date
    start = scope.start_date
    eligible = frame.copy()
    if end:
        eligible = eligible.loc[eligible["trade_date"] <= str(end)]
    if start:
        before = eligible.loc[eligible["trade_date"] < str(start)].tail(warmup_bars)
        active = eligible.loc[eligible["trade_date"] >= str(start)]
        eligible = pd.concat([before, active], ignore_index=True)
    return eligible.drop_duplicates("trade_date", keep="last").sort_values("trade_date").reset_index(drop=True)


def _window_sorted_frame(frame: pd.DataFrame, scope: MarketScope, warmup_bars: int) -> pd.DataFrame:
    """Clip a normalized, sorted, deduplicated date frame without sorting it again."""
    if frame.empty:
        return frame.copy()
    end = scope.end_date
    start = scope.start_date
    eligible = frame
    if end:
        eligible = eligible.loc[eligible["trade_date"] <= str(end)]
    if start:
        before = eligible.loc[eligible["trade_date"] < str(start)].tail(warmup_bars)
        active = eligible.loc[eligible["trade_date"] >= str(start)]
        eligible = pd.concat([before, active], ignore_index=True)
    return eligible.reset_index(drop=True)


def _prepare_daily_basic(
    bars: dict[str, pd.DataFrame],
    scope: MarketScope,
    data_dir: Path,
    identities: list[dict[str, Any]],
    *,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> pd.DataFrame:
    market_data = DuckDBMarketData(MarketDataStore(data_dir))
    chunks: list[pd.DataFrame] = []
    assets = [
        (key, frame)
        for key, frame in bars.items()
        if AssetRef.parse(key).asset_type is AssetType.STOCK
    ]
    total = len(assets)
    _report_progress(f"读取每日指标 0/{total} 资产")
    for index, (key, bars_frame) in enumerate(assets, start=1):
        asset = AssetRef.parse(key)
        path = MarketDataStore(data_dir).daily_basic_path(asset.code)
        if not path.is_file():
            raise FileNotFoundError(f"required daily_basic feature is missing for {asset.key}: {path}")
        source = market_data.daily_basic(
            code=asset.code, end_date=scope.end_date, connection=connection
        )
        if source.empty or "trade_date" not in source.columns:
            raise FileNotFoundError(f"required daily_basic rows are missing for {asset.key}")
        frame = source.copy()
        frame["trade_date"] = _date_text_series(frame["trade_date"])
        frame = _window_frame(frame, scope, _warmup_count(bars_frame, scope))
        if frame.empty:
            raise FileNotFoundError(f"required daily_basic rows are outside the requested interval for {asset.key}")
        frame["asset"] = asset.key
        chunks.append(frame)
        identities.append(_frame_identity(path, frame, source="warehouse", kind="daily_basic", asset=asset.key))
        _report_progress(f"读取每日指标 {index}/{total} 资产")
    columns = sorted({column for frame in chunks for column in frame.columns})
    if not chunks:
        return pd.DataFrame(columns=["trade_date", "asset"])
    return pd.concat(chunks, ignore_index=True).reindex(columns=columns).sort_values(["trade_date", "asset"]).reset_index(drop=True)


def _prepare_st_status(
    bars: dict[str, pd.DataFrame],
    scope: MarketScope,
    data_dir: Path,
    identities: list[dict[str, Any]],
) -> pd.DataFrame:
    path = data_dir / "universe" / "namechange.parquet"
    if not path.is_file():
        raise FileNotFoundError(f"required st_status feature source is missing: {path}")
    source = pd.read_parquet(path)
    required = {"ts_code", "name", "start_date", "end_date"}
    if required - set(source.columns):
        raise ValueError(f"namechange input is missing columns: {', '.join(sorted(required - set(source.columns)))}")
    stock_codes = {AssetRef.parse(key).code for key in bars if AssetRef.parse(key).asset_type is AssetType.STOCK}
    relevant = source.loc[
        source["ts_code"].astype(str).isin(stock_codes)
        & source["name"].astype(str).str.contains("ST", case=False, na=False)
    ].copy()
    relevant["start_date"] = _optional_date_series(relevant["start_date"])
    relevant["end_date"] = _optional_date_series(relevant["end_date"])
    visible_dates = [day for frame in bars.values() if not frame.empty
                     for day in (frame["trade_date"].iat[0], frame["trade_date"].iat[-1])]
    if visible_dates:
        first_visible, last_visible = min(visible_dates), max(visible_dates)
        relevant = relevant.loc[
            relevant["start_date"].isna() | (relevant["start_date"] <= last_visible)
        ]
        relevant = relevant.loc[
            relevant["end_date"].isna() | (relevant["end_date"] >= first_visible)
        ]
    intervals_by_code = {
        str(code): [
            (start or "00000000", end or "99999999")
            for start, end in rows[["start_date", "end_date"]].itertuples(index=False, name=None)
        ]
        for code, rows in relevant.groupby(relevant["ts_code"].astype(str), sort=False)
    }
    rows: list[dict[str, Any]] = []
    stock_items = [
        (key, bars_frame)
        for key, bars_frame in bars.items()
        if AssetRef.parse(key).asset_type is AssetType.STOCK and not bars_frame.empty
    ]
    total = len(stock_items)
    _report_progress(f"归一化ST状态 0/{total} 资产")
    for index, (key, bars_frame) in enumerate(stock_items, start=1):
        asset = AssetRef.parse(key)
        intervals = intervals_by_code.get(asset.code, [])
        if intervals:
            dates = bars_frame["trade_date"].to_numpy(copy=False)
            spans = []
            for start, end in sorted(intervals):
                first, last = bisect_left(dates, start), bisect_right(dates, end)
                if first >= last:
                    continue
                if spans and first <= spans[-1][1]:
                    spans[-1] = (spans[-1][0], max(last, spans[-1][1]))
                else:
                    spans.append((first, last))
            for first, last in spans:
                rows.append({"trade_date": dates[first], "asset": asset.key, "code": asset.code, "is_st": True})
                if last < len(dates):
                    rows.append({"trade_date": dates[last], "asset": asset.key, "code": asset.code, "is_st": False})
        _report_progress(f"归一化ST状态 {index}/{total} 资产")
    frame = pd.DataFrame(rows, columns=["trade_date", "asset", "code", "is_st"])
    if not frame.empty:
        frame = frame.sort_values(["trade_date", "asset"]).reset_index(drop=True)
    identities.append(_frame_identity(path, relevant, source="warehouse", kind="st_status", asset=None))
    return frame


def _prepare_circ_mv(
    bars: dict[str, pd.DataFrame],
    data_dir: Path,
    identities: list[dict[str, Any]],
) -> pd.DataFrame:
    path = data_dir / "screen" / "circ_mv.parquet"
    if not path.is_file():
        raise FileNotFoundError(f"required circ_mv feature source is missing: {path}")
    source = pd.read_parquet(path)
    required = {"ts_code", "trade_date", "circ_mv_yi"}
    if required - set(source.columns):
        raise ValueError(f"circ_mv input is missing columns: {', '.join(sorted(required - set(source.columns)))}")
    date_sets = {
        AssetRef.parse(key).code: set(frame["trade_date"])
        for key, frame in bars.items()
        if AssetRef.parse(key).asset_type is AssetType.STOCK
    }
    frame = source.loc[source["ts_code"].astype(str).isin(date_sets)].copy()
    frame["trade_date"] = _date_text_series(frame["trade_date"])
    frame["circ_mv_yi"] = pd.to_numeric(frame["circ_mv_yi"], errors="coerce")
    frame = frame.dropna(subset=["circ_mv_yi"])
    frame = frame.loc[
        [day in date_sets.get(str(code), set()) for code, day in zip(frame["ts_code"], frame["trade_date"])]
    ].copy()
    frame["code"] = frame["ts_code"].astype(str)
    frame["asset"] = frame["code"].map(
        lambda code: AssetRef(asset_type=AssetType.STOCK, code=code).key
    )
    frame = frame[["trade_date", "asset", "code", "circ_mv_yi"]]
    frame = frame.drop_duplicates(["trade_date", "asset"], keep="last")
    frame = frame.sort_values(["trade_date", "asset"]).reset_index(drop=True)
    identities.append(_frame_identity(path, frame, source="warehouse", kind="circ_mv", asset=None))
    return frame


def _prepare_b1_selection(
    bars: dict[str, pd.DataFrame],
    scope: MarketScope,
    data_dir: Path,
    identities: list[dict[str, Any]],
    *,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> pd.DataFrame:
    from app.screener.b1_panel import (
        B1_DEFAULTS,
        B1_RULES_VERSION,
        _normalized_bars,
        compute_b1_rows,
        panel_path,
        read_b1_panel_cache,
    )

    path = panel_path(data_dir)
    store = MarketDataStore(data_dir)
    market_data = DuckDBMarketData(store)
    stock_items = [
        (key, bars_frame)
        for key, bars_frame in bars.items()
        if AssetRef.parse(key).asset_type is AssetType.STOCK
    ]
    cached = read_b1_panel_cache(data_dir, adjust=scope.adjust.value, params=B1_DEFAULTS)
    cache_frame, metadata = cached if cached is not None else (pd.DataFrame(columns=["trade_date", "code", "score"]), {})
    cached_by_code = {
        str(code): group
        for code, group in cache_frame.groupby("code", sort=False)
    } if not cache_frame.empty else {}
    code_inputs = metadata.get("code_inputs", {})
    chunks: list[pd.DataFrame] = []
    cached_codes: list[str] = []
    cached_used: list[pd.DataFrame] = []
    total = len(stock_items)
    _report_progress(f"准备B1选股面板 0/{total} 资产")
    for index, (key, bars_frame) in enumerate(stock_items, start=1):
        asset = AssetRef.parse(key)
        source_path = store.daily_bars_path(asset.asset_type, asset.code)
        bar_dates = bars_frame["trade_date"]
        needed_start = bar_dates.iat[0] if not bar_dates.empty else ""
        needed_end = bar_dates.iat[-1] if not bar_dates.empty else ""
        record = code_inputs.get(asset.code, {}) if isinstance(code_inputs, dict) else {}
        source_matches = False
        try:
            stat = source_path.stat()
            relative_path = source_path.relative_to(data_dir).as_posix()
            source_matches = (
                cached is not None
                and record.get("path") == relative_path
                and record.get("size") == stat.st_size
                and record.get("mtime_ns") == stat.st_mtime_ns
                and bool(record.get("coverage_start"))
                and bool(record.get("coverage_end"))
                and record["coverage_start"] <= needed_start
                and record["coverage_end"] >= needed_end
            )
        except OSError:
            source_matches = False

        if source_matches:
            cached_codes.append(asset.code)
            rows = cached_by_code.get(asset.code)
            if rows is not None:
                rows = rows.loc[rows["trade_date"].isin(bar_dates), ["trade_date", "code", "score"]]
                if not rows.empty:
                    chunks.append(rows)
                    cached_used.append(rows)
        else:
            # A miss needs the complete local prefix so EMA/KDJ state matches the
            # precomputed panel; only the final returned selection is scope-clipped.
            source_before = source_path.stat()
            raw = market_data.history(
                asset_type=asset.asset_type,
                code=asset.code,
                end_date=scope.end_date,
                projection_fields=[
                    "trade_date", "open", "high", "low", "close", "volume", "vol", "adj_factor",
                ],
                adjust=scope.adjust,
                connection=connection,
            )
            if raw.empty:
                raise FileNotFoundError(f"required B1 source rows are missing for {asset.key}")
            raw = _normalized_bars(raw, asset.code)
            rows = compute_b1_rows(raw, **B1_DEFAULTS)
            source_after = source_path.stat()
            if (source_before.st_size, source_before.st_mtime_ns) != (
                source_after.st_size,
                source_after.st_mtime_ns,
            ):
                raise RuntimeError(f"B1行情源在读取期间发生变化：{asset.code}")
            if not rows.empty:
                allowed_dates = set(bar_dates.tolist())
                rows = rows.loc[rows["trade_date"].astype(str).isin(allowed_dates)]
                if not rows.empty:
                    chunks.append(rows.assign(code=asset.code)[["trade_date", "code", "score"]])
            identities.append(
                _frame_identity(
                    source_path,
                    raw,
                    source="warehouse",
                    kind="selection_b1_derived_input",
                    asset=asset.key,
                )
            )
            identities[-1].update(
                {
                    "selection_source": "derived",
                    "rules_version": B1_RULES_VERSION,
                    "params": dict(B1_DEFAULTS),
                    "adjust": scope.adjust.value,
                    "coverage_start": str(raw["trade_date"].min()),
                    "coverage_end": str(raw["trade_date"].max()),
                }
            )
        _report_progress(f"准备B1选股面板 {index}/{total} 资产")

    if cached_codes:
        cached_subset = (pd.concat(cached_used, ignore_index=True) if cached_used
                         else pd.DataFrame(columns=["trade_date", "code", "score"]))
        cache_identity = _frame_identity(path, cached_subset, source="warehouse", kind="selection_b1_cache", asset=None)
        source_records = {
            code: dict(code_inputs[code])
            for code in cached_codes
            if code in code_inputs
        }
        cache_identity.update(
            {
                "selection_source": "cache",
                "rules_version": metadata.get("rules_version"),
                "params": dict(metadata.get("params", {})),
                "adjust": metadata.get("adjust"),
                "coverage_start": metadata.get("coverage_start", ""),
                "coverage_end": metadata.get("coverage_end", ""),
                "panel_sha256": metadata.get("panel_identity", {}).get("sha256"),
                "codes": cached_codes,
                "code_inputs": source_records,
            }
        )
        identities.append(cache_identity)
    frame = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame(columns=["trade_date", "code", "score"])
    if scope.end_date:
        frame = frame.loc[frame["trade_date"] <= str(scope.end_date)]
    return frame.sort_values(["trade_date", "score", "code"], ascending=[True, False, True]).reset_index(drop=True)


class _PreparedStockLoader:
    def __init__(
        self,
        bars: Mapping[str, pd.DataFrame],
        features: Mapping[str, pd.DataFrame],
        *,
        progress: Callable[[int, int | None, str], None] | None = None,
        bar_source: Any | None = None,
        daily_data: Any | None = None,
    ) -> None:
        self._bar_source = bar_source
        self._daily_data = daily_data
        self.expression_fields = daily_data.request.fields if daily_data is not None else ()
        self.frames: dict[str, pd.DataFrame] = {}
        stock_sources: list[tuple[str, str, pd.DataFrame]] = []
        for key, source in bars.items():
            if not isinstance(source, pd.DataFrame):
                raise TypeError(f"bars value for {key!r} must be a DataFrame")
            asset = AssetRef.parse(str(key))
            if asset.asset_type is AssetType.STOCK:
                if "trade_date" not in source.columns:
                    raise ValueError(f"bars for {asset.key} are missing columns: trade_date")
                stock_sources.append((asset.code, asset.key, source))
        self._bars_by_code: dict[str, tuple[str, pd.DataFrame]] = {}
        self.codes = sorted(code for code, _, _ in stock_sources)
        total = len(stock_sources)
        _report_progress(f"准备筛选行情快照 0/{total} 资产", progress)
        for index, (code, asset_key, source) in enumerate(stock_sources, start=1):
            self._bars_by_code[code] = (asset_key, source.copy(deep=True))
            _report_progress(f"准备筛选行情快照 {index}/{total} 资产", progress)
        self._features: dict[str, pd.DataFrame] = {}
        required_columns = {
            "daily_basic": {"trade_date", "asset"},
            "st_status": {"trade_date", "asset", "is_st"},
        }
        for name in ("daily_basic", "st_status"):
            if name not in features:
                continue
            frame = features[name]
            if not isinstance(frame, pd.DataFrame):
                raise TypeError(f"feature {name!r} must be a DataFrame")
            missing = required_columns[name] - set(frame.columns)
            if not frame.empty and missing:
                raise ValueError(f"feature {name!r} is missing columns: {', '.join(sorted(missing))}")
            self._features[name] = frame.copy(deep=True)
        self._validate_st_status()
        self._daily_basic_by_asset: dict[str, pd.DataFrame] | None = None
        self._st_status_by_asset: dict[str, pd.DataFrame] | None = None
        _report_progress("筛选面板输入快照准备完成", progress)

    def _validate_st_status(self) -> None:
        st_status = self._features.get("st_status")
        if st_status is None or st_status.empty or not self._bars_by_code:
            return
        values = st_status["is_st"]
        if pd.api.types.is_bool_dtype(values.dtype):
            return
        try:
            values.astype("boolean")
            return
        except (TypeError, ValueError):
            pass
        needed = set(st_status["asset"])
        dates_by_asset = {
            asset_key: set(frame["trade_date"])
            for asset_key, frame in self._bars_by_code.values() if asset_key in needed
        }
        candidates = st_status.loc[st_status["asset"].isin(dates_by_asset)]
        in_range = [
            day in dates_by_asset.get(asset_key, set())
            for asset_key, day in zip(candidates["asset"], candidates["trade_date"])
        ]
        candidates.loc[in_range, "is_st"].astype("boolean")

    def _group_features(self) -> None:
        if self._daily_basic_by_asset is not None:
            return
        daily_basic = self._features.get("daily_basic", pd.DataFrame())
        st_status = self._features.get("st_status", pd.DataFrame())
        self._daily_basic_by_asset = {
            asset_key: rows.drop(
                columns=[column for column in ("asset", "ts_code") if column in daily_basic.columns],
                errors="ignore",
            )
            for asset_key, rows in daily_basic.groupby("asset", sort=False)
        } if not daily_basic.empty else {}
        self._st_status_by_asset = {
            asset_key: rows[["trade_date", "is_st"]]
            for asset_key, rows in st_status.groupby("asset", sort=False)
        } if not st_status.empty else {}
        self._features.clear()

    def __call__(self, code: str) -> pd.DataFrame | None:
        frame = self.frames.get(code)
        if frame is not None:
            return frame.copy(deep=True)
        source_item = self._bars_by_code.get(code)
        if source_item is None:
            return None

        asset_key, source = source_item
        self._group_features()
        if self._bar_source is not None:
            _, source = next(self._bar_source.load([asset_key]))
        frame = source.copy(deep=True)
        rows = self._daily_basic_by_asset.get(asset_key) if self._daily_basic_by_asset is not None else None
        if self._daily_data is not None:
            rows = self._daily_data.screen_rows(asset_key)
        if rows is not None and not rows.empty:
            frame = frame.merge(rows, on="trade_date", how="left", suffixes=("", "_daily_basic"))
        events = self._st_status_by_asset.get(asset_key) if self._st_status_by_asset is not None else None
        if events is not None and not events.empty:
            current_status = pd.DataFrame({"trade_date": frame["trade_date"]}).merge(
                events, on="trade_date", how="left"
            )
            current_status["is_st"] = (
                current_status["is_st"].astype("boolean").ffill().fillna(False).astype(bool)
            )
            frame = frame.merge(current_status, on="trade_date", how="left")
        self.frames[code] = frame
        if self._daily_basic_by_asset is not None:
            self._daily_basic_by_asset.pop(asset_key, None)
        if self._st_status_by_asset is not None:
            self._st_status_by_asset.pop(asset_key, None)
        self._bars_by_code.pop(code, None)
        return frame.copy(deep=True)


def _prepare_screener(
    bars: dict[str, pd.DataFrame],
    features: dict[str, pd.DataFrame],
    *,
    progress: Callable[[int, int | None, str], None] | None = None,
    bar_source: Any | None = None,
    daily_data: Any | None = None,
) -> Any:
    from app.screener.screen import PanelScreener

    if not isinstance(bars, Mapping):
        raise TypeError("bars must be a mapping of asset keys to DataFrames")
    if not isinstance(features, Mapping):
        raise TypeError("features must be a mapping of feature names to DataFrames")
    loader = _PreparedStockLoader(bars, features, progress=progress, bar_source=bar_source, daily_data=daily_data)
    return PanelScreener(loader=loader)

def _warmup_count(frame: pd.DataFrame, scope: MarketScope) -> int:
    if not scope.start_date:
        return 0
    return int((frame["trade_date"] < scope.start_date).sum())


def _date_text_series(values: pd.Series) -> pd.Series:
    """Normalize source dates through the backtest's single daily-date contract."""
    source = pd.Series(values, copy=False)
    normalized: list[str] = []
    for value in source.to_numpy(copy=False):
        if pd.isna(value):
            normalized.append("")
            continue
        if isinstance(value, str) and not value.strip():
            normalized.append("")
            continue
        if isinstance(value, np.datetime64):
            value = pd.Timestamp(value)
        normalized.append(normalize_daily_date(value))
    return pd.Series(normalized, index=source.index, dtype=object)


def _optional_date_series(values: pd.Series) -> pd.Series:
    text = _date_text_series(values)
    return text.mask(text == "", None).astype(object)


def _frame_identity(
    path: Path,
    frame: pd.DataFrame,
    *,
    source: str,
    kind: str,
    asset: str | None,
) -> dict[str, Any]:
    identity = _file_identity(path, source=source, kind=kind, asset=asset, require_file=False, hash_file=False)
    identity["sha256"] = _dataframe_sha256(frame)
    identity["rows"] = int(len(frame))
    identity["columns"] = list(frame.columns)
    return identity


def _file_identity(
    path: Path,
    *,
    source: str,
    kind: str,
    asset: str | None,
    require_file: bool = True,
    hash_file: bool = True,
) -> dict[str, Any]:
    if path.is_file():
        stat = path.stat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if hash_file else ""
        size, modified = stat.st_size, stat.st_mtime_ns
    elif require_file:
        raise FileNotFoundError(path)
    else:
        digest = hashlib.sha256(str(path).encode("utf-8")).hexdigest()
        size, modified = 0, 0
    return {
        "source": source,
        "kind": kind,
        "asset": asset,
        "path": str(path.resolve()),
        "size": size,
        "mtime_ns": modified,
        "sha256": digest,
    }


def _dataframe_sha256(frame: pd.DataFrame) -> str:
    header = json.dumps(
        {"columns": list(frame.columns), "dtypes": [str(dtype) for dtype in frame.dtypes]},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    values = pd.util.hash_pandas_object(frame, index=False, categorize=True).to_numpy(dtype="uint64").tobytes()
    return hashlib.sha256(header + values).hexdigest()


__all__ = ["prepare_engine_data"]





