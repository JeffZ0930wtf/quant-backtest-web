from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from app.backtest.data import DataRequirements
from app.backtest.engine import BacktestEngine
from app.backtest.strategy import DecisionStrategy
from app.core.config import PathSettings, Settings
from app.market.scope import AssetRef, AssetType, MarketScope


def _execution_policy():
    from app.backtest.costs import TradeCost
    from app.backtest.orders import ExecutionPolicy

    return ExecutionPolicy(cost=TradeCost(
        commission_bps=0,
        fixed_fee=0,
        min_commission=0,
        stamp_duty_bps=0,
        lot_size=1,
        allow_fractional=True,
    ))


def _provider_api():
    module_name = "app.market.input_providers.registry"
    try:
        registry_spec = importlib.util.find_spec(module_name)
    except ModuleNotFoundError:
        registry_spec = None
    assert registry_spec is not None, "input provider registry is not implemented"
    from app.market.input_providers import InputProviderRegistry, ProviderResult

    return InputProviderRegistry, ProviderResult


def _bars(dates: list[str]) -> pd.DataFrame:
    close = [10.0 + index for index in range(len(dates))]
    return pd.DataFrame(
        {
            "trade_date": dates,
            "open": close,
            "high": [value + 0.2 for value in close],
            "low": [value - 0.2 for value in close],
            "close": close,
            "volume": [1000.0] * len(dates),
        }
    )


def test_custom_series_and_selection_providers_feed_a_generic_strategy(tmp_path: Path) -> None:
    InputProviderRegistry, ProviderResult = _provider_api()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    dates = pd.bdate_range("2024-01-02", periods=3).strftime("%Y%m%d").tolist()
    observed: list[tuple[str, float, list[dict[str, Any]]]] = []

    class GenericStrategy(DecisionStrategy):
        key = "provider-fixture"
        label = "Provider fixture"
        default_params = {}

        def requirements(self) -> DataRequirements:
            return DataRequirements(
                assets=(asset.key,),
                universe="explicit",
                price_source="fixture_bars",
                warmup_bars=0,
                series=("fixture_series",),
                selection="fixture_selection",
            )

        def on_bar(self, ctx) -> None:
            observed.append(
                (
                    ctx.trade_date,
                    float(ctx.series("fixture_series").iloc[-1]),
                    ctx.selection("fixture_selection"),
                )
            )

    registry = InputProviderRegistry()
    registry.register(
        "bars",
        "fixture_bars",
        lambda context: ProviderResult(
            value={asset.key: _bars(dates)},
            input_identities=({"kind": "fixture_bars", "path": "memory://bars"},),
            provider_id="tests.fixture-bars",
            provider_version="1",
        ),
    )
    registry.register(
        "series",
        "fixture_series",
        lambda context: ProviderResult(
            value=pd.Series([100.0, 101.0, 103.0], index=pd.to_datetime(dates), name="fixture_series"),
            input_identities=({"kind": "fixture_series", "path": "memory://series"},),
            provider_id="tests.fixture-series",
            provider_version="1",
        ),
    )

    def selection_provider(context):
        assert context.name == "fixture_selection"
        assert context.scope.assets == [asset]
        assert context.settings.paths.data_dir == tmp_path
        assert context.bars[asset.key]["trade_date"].tolist() == dates
        return ProviderResult(
            value=pd.DataFrame({"trade_date": dates, "code": [asset.code] * len(dates), "score": [1.0] * len(dates)}),
            input_identities=({"kind": "fixture_selection", "path": "memory://selection"},),
            provider_id="tests.fixture-selection",
            provider_version="1",
        )

    registry.register("selection", "fixture_selection", selection_provider)
    strategy = GenericStrategy()
    scope = MarketScope(assets=[asset], start_date=dates[0], end_date=dates[-1])
    settings = Settings(paths=PathSettings(data_dir=tmp_path))

    from app.market.strategy_inputs import prepare_engine_data

    data = prepare_engine_data(strategy.requirements(), scope, settings, registry=registry)
    BacktestEngine().run(strategy, data, scope, initial_cash=1000.0, execution_policy=_execution_policy())

    assert [row[0] for row in observed] == dates
    assert [row[1] for row in observed] == [100.0, 101.0, 103.0]
    assert all(row[2][0]["code"] == asset.code for row in observed)
    provider_runs = data.provenance["provider_runs"]
    assert {item["provider_id"] for item in provider_runs} == {
        "tests.fixture-bars",
        "tests.fixture-series",
        "tests.fixture-selection",
    }
    assert all(item["provider_version"] == "1" for item in provider_runs)
    assert {item["kind"] for item in data.provenance["input_identities"]} >= {
        "fixture_bars",
        "fixture_series",
        "fixture_selection",
    }


def test_provider_registry_rejects_duplicate_names_and_unknown_declarations(tmp_path: Path) -> None:
    InputProviderRegistry, ProviderResult = _provider_api()
    registry = InputProviderRegistry()
    provider = lambda _context: ProviderResult(
        value=pd.Series(dtype=float), provider_id="tests.empty", provider_version="1"
    )
    registry.register("series", "fixture", provider)

    with pytest.raises(ValueError, match="duplicate.*series.*fixture"):
        registry.register("series", "fixture", provider)

    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="not_registered", warmup_bars=0
    )
    scope = MarketScope(assets=[asset], start_date="20240102", end_date="20240102")
    from app.market.strategy_inputs import prepare_engine_data

    with pytest.raises(ValueError, match="unknown.*bars.*not_registered"):
        prepare_engine_data(requirements, scope, Settings(paths=PathSettings(data_dir=tmp_path)), registry=registry)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"stock:000001.SZ": "not-a-dataframe"}, "DataFrame"),
        ({"stock:000001.SZ": pd.DataFrame({"trade_date": ["20240102"], "open": [10.0]})}, "close"),
    ],
)
def test_provider_rejects_wrong_bar_result_shapes(value, message: str, tmp_path: Path) -> None:
    InputProviderRegistry, ProviderResult = _provider_api()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    dates = ["20240102"]
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="fixture_bars", warmup_bars=0
    )
    scope = MarketScope(assets=[asset], start_date=dates[0], end_date=dates[0])
    registry = InputProviderRegistry()
    registry.register(
        "bars",
        "fixture_bars",
        lambda _context: ProviderResult(value=value, provider_id="tests.bad-bars", provider_version="1"),
    )

    from app.market.strategy_inputs import prepare_engine_data

    with pytest.raises((TypeError, ValueError), match=message):
        prepare_engine_data(requirements, scope, Settings(paths=PathSettings(data_dir=tmp_path)), registry=registry)


@pytest.mark.parametrize("kind", ["bars", "series", "feature", "selection"])
@pytest.mark.parametrize(
    "date_value",
    [
        "20240102153000",
        20240102153000,
        "20240102junk",
        pd.Timestamp("2024-01-02 00:00:00.000000001"),
        "2024-01-02 00:00:00.000000001",
    ],
)
def test_daily_providers_reject_non_daily_and_malformed_dates(
    kind: str,
    date_value: object,
    tmp_path: Path,
) -> None:
    InputProviderRegistry, ProviderResult = _provider_api()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    day = "20240102"
    settings = Settings(paths=PathSettings(data_dir=tmp_path))
    scope = MarketScope(assets=[asset], start_date=day, end_date=day)
    registry = InputProviderRegistry()

    def result(value, provider_name: str):
        return ProviderResult(
            value=value,
            provider_id=f"tests.{provider_name}",
            provider_version="1",
        )

    valid_bars = {asset.key: _bars([day])}
    invalid_bars = {
        asset.key: pd.DataFrame(
            {
                "trade_date": [date_value],
                "open": [10.0],
                "high": [10.2],
                "low": [9.8],
                "close": [10.0],
            }
        )
    }
    registry.register(
        "bars",
        "fixture_bars",
        lambda _context: result(invalid_bars if kind == "bars" else valid_bars, "bars"),
    )
    series_names = ()
    feature_names = ()
    selection_name = None
    if kind == "series":
        series_names = ("fixture_series",)
        registry.register(
            "series",
            "fixture_series",
            lambda _context: result(pd.Series([1.0], index=pd.Index([date_value])), "series"),
        )
    elif kind == "feature":
        feature_names = ("fixture_feature",)
        registry.register(
            "feature",
            "fixture_feature",
            lambda _context: result(pd.DataFrame({"trade_date": [date_value], "asset": [asset.key]}), "feature"),
        )
    elif kind == "selection":
        selection_name = "fixture_selection"
        registry.register(
            "selection",
            "fixture_selection",
            lambda _context: result(
                pd.DataFrame({"trade_date": [date_value], "code": [asset.code], "score": [1.0]}),
                "selection",
            ),
        )
    requirements = DataRequirements(
        assets=(asset.key,),
        universe="explicit",
        price_source="fixture_bars",
        warmup_bars=0,
        series=series_names,
        features=feature_names,
        selection=selection_name,
    )

    from app.market.strategy_inputs import prepare_engine_data

    with pytest.raises(ValueError, match="daily date|intraday timestamps"):
        prepare_engine_data(requirements, scope, settings, registry=registry)


@pytest.mark.parametrize("kind", ["bars", "series", "feature", "selection"])
def test_daily_providers_keep_slash_separated_calendar_dates(kind: str, tmp_path: Path) -> None:
    InputProviderRegistry, ProviderResult = _provider_api()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    date_value = "2024/01/02"
    day = "20240102"
    settings = Settings(paths=PathSettings(data_dir=tmp_path))
    scope = MarketScope(assets=[asset], start_date=day, end_date=day)
    registry = InputProviderRegistry()

    def result(value, provider_name: str):
        return ProviderResult(value=value, provider_id=f"tests.{provider_name}", provider_version="1")

    bars = _bars([date_value]) if kind == "bars" else _bars([day])
    registry.register(
        "bars",
        "fixture_bars",
        lambda _context: result({asset.key: bars}, "bars"),
    )
    series_names = ()
    feature_names = ()
    selection_name = None
    if kind == "series":
        series_names = ("fixture_series",)
        registry.register(
            "series",
            "fixture_series",
            lambda _context: result(pd.Series([1.0], index=pd.Index([date_value])), "series"),
        )
    elif kind == "feature":
        feature_names = ("fixture_feature",)
        registry.register(
            "feature",
            "fixture_feature",
            lambda _context: result(pd.DataFrame({"trade_date": [date_value], "asset": [asset.key]}), "feature"),
        )
    elif kind == "selection":
        selection_name = "fixture_selection"
        registry.register(
            "selection",
            "fixture_selection",
            lambda _context: result(
                pd.DataFrame({"trade_date": [date_value], "code": [asset.code], "score": [1.0]}),
                "selection",
            ),
        )
    requirements = DataRequirements(
        assets=(asset.key,),
        universe="explicit",
        price_source="fixture_bars",
        warmup_bars=0,
        series=series_names,
        features=feature_names,
        selection=selection_name,
    )

    from app.market.strategy_inputs import prepare_engine_data

    data = prepare_engine_data(requirements, scope, settings, registry=registry)

    assert data.bars[asset.key]["trade_date"].tolist() == [day]
    if kind == "series":
        assert data.series["fixture_series"].index.strftime("%Y%m%d").tolist() == [day]
    elif kind == "feature":
        assert data.features["fixture_feature"]["trade_date"].tolist() == [day]
    elif kind == "selection":
        assert data.selections["fixture_selection"]["trade_date"].tolist() == [day]


def test_custom_selection_maps_etf_into_real_engine_and_requires_explicit_ambiguous_identity(
    tmp_path: Path,
) -> None:
    InputProviderRegistry, ProviderResult = _provider_api()
    stock = AssetRef(asset_type=AssetType.STOCK, code="512100.SH")
    etf = AssetRef(asset_type=AssetType.ETF, code="512100.SH")
    day = "20240102"
    dates = [day]
    scope = MarketScope(assets=[stock, etf], start_date=day, end_date=day)
    requirements = DataRequirements(
        assets=(stock.key, etf.key),
        universe="explicit",
        price_source="fixture_bars",
        warmup_bars=0,
        selection="fixture_selection",
    )
    selection_rows = pd.DataFrame({"trade_date": dates, "code": [etf.code], "score": [1.0]})
    registry = InputProviderRegistry()
    registry.register(
        "bars",
        "fixture_bars",
        lambda _context: ProviderResult(
            value={stock.key: _bars(dates), etf.key: _bars(dates)},
            provider_id="tests.multi-asset-bars",
            provider_version="1",
        ),
    )

    def selection_provider(_context):
        return ProviderResult(
            value=selection_rows,
            input_identities=({"kind": "fixture_selection", "path": "memory://selection"},),
            provider_id="tests.multi-asset-selection",
            provider_version="1",
        )

    registry.register("selection", "fixture_selection", selection_provider)
    settings = Settings(paths=PathSettings(data_dir=tmp_path))

    from app.market.strategy_inputs import prepare_engine_data

    with pytest.raises(ValueError, match="ambiguous.*512100.SH.*explicit asset"):
        prepare_engine_data(requirements, scope, settings, registry=registry)

    selection_rows = pd.DataFrame({
        "trade_date": dates,
        "asset": [etf.key],
        "code": [etf.code],
        "score": [1.0],
    })
    observed: list[list[dict[str, Any]]] = []

    class ETFSelectionStrategy(DecisionStrategy):
        key = "etf-selection-fixture"
        label = "ETF selection fixture"

        def requirements(self) -> DataRequirements:
            return requirements

        def on_bar(self, ctx) -> None:
            rows = ctx.selection("fixture_selection")
            observed.append(rows)
            if ctx.trade_date == day and rows:
                ctx.buy(etf.key, quantity=100, timing="same_close")

    strategy = ETFSelectionStrategy()
    data = prepare_engine_data(requirements, scope, settings, registry=registry)
    result = BacktestEngine().run(
        strategy, data, scope, initial_cash=5000.0, execution_policy=_execution_policy()
    ).to_dict()

    assert data.selections["fixture_selection"]["asset"].tolist() == [etf.key]
    assert observed[0][0]["asset"] == etf.key
    assert result["trades"][0]["asset"] == {"asset_type": "etf", "code": etf.code}
    provider_run = next(item for item in data.provenance["provider_runs"] if item["kind"] == "selection")
    assert provider_run["provider_id"] == "tests.multi-asset-selection"
    assert provider_run["input_identities"] == [{"kind": "fixture_selection", "path": "memory://selection"}]
