from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.backtest.data import DataRequirements
from app.core.config import PathSettings, Settings
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AdjustMode, AssetRef, AssetType, Frequency, MarketScope
from app.market.strategy_inputs import prepare_engine_data


def _scope(assets: list[AssetRef], start: str, end: str) -> MarketScope:
    return MarketScope(assets=assets, start_date=start, end_date=end)


def _bars(dates: list[str]) -> pd.DataFrame:
    close = np.arange(len(dates), dtype=float) + 10.0
    return pd.DataFrame(
        {
            "trade_date": dates,
            "open": close - 0.1,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": np.arange(len(dates), dtype=float) + 1000.0,
            "amount": np.arange(len(dates), dtype=float) + 10000.0,
            "adj_factor": np.ones(len(dates), dtype=float),
        }
    )


def _b1_candidate_bars(periods: int = 132) -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=periods).strftime("%Y%m%d").tolist()
    price = 10.0
    rows: list[dict[str, object]] = []
    for index, day in enumerate(dates):
        if index < periods - 2:
            if index % 5 == 4:
                price *= 0.998
                volume = 900.0
            else:
                price *= 1.0075
                volume = 2000.0
        elif index == periods - 2:
            price *= 0.97
            volume = 900.0
        else:
            price *= 0.981
            volume = 300.0
        price = round(price, 4)
        rows.append(
            {
                "trade_date": day,
                "open": price * 0.999,
                "high": price * 1.004,
                "low": price * 0.995,
                "close": price,
                "volume": volume,
                "amount": volume * price,
                "adj_factor": 1.0,
            }
        )
    rows[-1]["close"] = float(rows[-2]["close"]) * 0.981
    rows[-1]["open"] = float(rows[-1]["close"]) * 0.999
    rows[-1]["high"] = float(rows[-1]["close"]) * 1.004
    rows[-1]["low"] = float(rows[-1]["close"]) * 0.995
    rows[-1]["amount"] = float(rows[-1]["volume"]) * float(rows[-1]["close"])
    return pd.DataFrame(rows)


def _store(data_dir: Path) -> MarketDataStore:
    return MarketDataStore(data_dir)


def test_amv_reference_declarations_are_portable_and_keep_prestart_warmup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    amv_root = tmp_path / "amv_bt"
    reference_dir = amv_root / "data"
    reference_dir.mkdir(parents=True)
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(amv_root))

    dates = pd.bdate_range("2024-01-01", periods=7).strftime("%Y-%m-%d").tolist()
    for filename in ("idx2000.csv", "idx500.csv", "idx300.csv"):
        _bars([date.replace("-", "") for date in dates]).rename(columns={"trade_date": "date"}).assign(date=dates).to_csv(
            reference_dir / filename, index=False
        )
    warehouse_dir = tmp_path / "warehouse"
    series_dir = warehouse_dir / "series" / "amv"
    series_dir.mkdir(parents=True)
    np.save(series_dir / "amv_partial.npy", np.arange(100.0, 107.0))
    (series_dir / "calendar.json").write_text(json.dumps(dates), encoding="utf-8")
    # The explicit legacy override remains valid for reference CSVs, but must
    # never replace the active series under the configured data root.
    np.save(reference_dir / "amv_partial.npy", np.arange(900.0, 907.0))
    (reference_dir / "calendar.json").write_text(json.dumps(dates), encoding="utf-8")

    assets = [
        AssetRef(asset_type=AssetType.INDEX, code="932000.CSI"),
        AssetRef(asset_type=AssetType.INDEX, code="000905.SH"),
        AssetRef(asset_type=AssetType.INDEX, code="000300.SH"),
    ]
    requirements = DataRequirements(
        assets=tuple(asset.key for asset in assets),
        universe="explicit",
        price_source="amv_reference",
        warmup_bars=2,
        series=("amv",),
    )
    scope = _scope(assets, dates[3].replace("-", ""), dates[5].replace("-", ""))

    data = prepare_engine_data(requirements, scope, Settings(paths=PathSettings(data_dir=warehouse_dir)))

    expected_dates = [date.replace("-", "") for date in dates[1:6]]
    assert list(data.bars[assets[0].key]["trade_date"]) == expected_dates
    assert data.bars[assets[0].key]["close"].tolist() == [11.0, 12.0, 13.0, 14.0, 15.0]
    assert data.series["amv"].index.strftime("%Y-%m-%d").tolist() == dates[1:6]
    assert data.series["amv"].tolist() == [101.0, 102.0, 103.0, 104.0, 105.0]
    identities = data.provenance["input_identities"]
    assert len(identities) >= 5
    assert all(item["sha256"] and item["path"] for item in identities)


def test_active_amv_series_does_not_fall_back_to_legacy_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    amv_root = tmp_path / "amv_bt"
    reference_dir = amv_root / "data"
    reference_dir.mkdir(parents=True)
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(amv_root))
    dates = ["20240102"]
    pd.DataFrame(
        {"date": dates, "open": [10.0], "high": [10.5], "low": [9.5], "close": [10.0]}
    ).to_csv(reference_dir / "idx2000.csv", index=False)
    # This legacy series must not be accepted as the active configured series.
    np.save(reference_dir / "amv_partial.npy", [100.0])
    (reference_dir / "calendar.json").write_text(json.dumps(dates), encoding="utf-8")

    asset = AssetRef(asset_type=AssetType.INDEX, code="932000.CSI")
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="amv_reference", series=("amv",)
    )
    settings = Settings(paths=PathSettings(data_dir=tmp_path / "warehouse"))

    with pytest.raises(FileNotFoundError, match="required AMV input is missing: amv_partial.npy"):
        prepare_engine_data(requirements, _scope([asset], dates[0], dates[0]), settings)


def test_amv_index_assets_read_their_idx_reference_files_when_csi_files_also_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    amv_root = tmp_path / "amv_bt"
    reference_dir = amv_root / "data"
    reference_dir.mkdir(parents=True)
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(amv_root))
    dates = pd.bdate_range("2024-01-01", periods=2).strftime("%Y-%m-%d").tolist()

    for filename, close in (("idx300.csv", [100.0, 101.0]), ("csi300.csv", [200.0, 201.0])):
        pd.DataFrame(
            {
                "date": dates,
                "open": close,
                "high": [value + 1.0 for value in close],
                "low": [value - 1.0 for value in close],
                "close": close,
                "volume": [1000.0, 1000.0],
                "amount": [10000.0, 10000.0],
            }
        ).to_csv(reference_dir / filename, index=False)

    asset = AssetRef(asset_type=AssetType.INDEX, code="000300.SH")
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="amv_reference"
    )
    scope = _scope([asset], "20240101", "20240102")

    data = prepare_engine_data(
        requirements, scope, Settings(paths=PathSettings(data_dir=tmp_path / "warehouse"))
    )

    assert data.bars[asset.key]["close"].tolist() == [100.0, 101.0]
    assert Path(data.provenance["input_identities"][0]["path"]).name == "idx300.csv"


def test_all_a_universe_uses_only_local_stock_files_and_requested_interval_plus_warmup(tmp_path: Path) -> None:
    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=12).strftime("%Y%m%d").tolist()
    stocks = [
        AssetRef(asset_type=AssetType.STOCK, code="000001.SZ"),
        AssetRef(asset_type=AssetType.STOCK, code="000002.SZ"),
    ]
    for asset in stocks:
        store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
    store.write_daily_bars(_bars(dates), asset_type=AssetType.ETF, code="510300.SH")

    requirements = DataRequirements(universe="all_a", price_source="warehouse", warmup_bars=3)
    scope = _scope(stocks, dates[6], dates[8])
    progress_events: list[tuple[int, int | None, str]] = []

    data = prepare_engine_data(
        requirements,
        scope,
        Settings(paths=PathSettings(data_dir=data_dir)),
        progress=lambda done, total, message: progress_events.append((done, total, message)),
    )

    assert set(data.bars) == {asset.key for asset in stocks}
    for frame in data.bars.values():
        assert list(frame["trade_date"]) == dates[3:9]
        assert frame["trade_date"].max() == dates[8]
    assert all(item["kind"] == "daily" for item in data.provenance["input_identities"])
    assert any(done == 0 and total is None and "读取行情" in message for done, total, message in progress_events)
    assert any(done == 0 and total is None and "标准化行情" in message for done, total, message in progress_events)
    assert all(done == 0 and total is None for done, total, _message in progress_events)
    screened = data.screener.screen(dates[8], "close > 0", universe="local", use_cache=False)
    assert set(screened.codes) == {asset.code for asset in stocks}


def test_prepare_reuses_one_duckdb_connection_for_bars_and_daily_basic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.data.storage import duckdb_market_data

    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=5).strftime("%Y%m%d").tolist()
    assets = [
        AssetRef(asset_type=AssetType.STOCK, code="000001.SZ"),
        AssetRef(asset_type=AssetType.STOCK, code="000002.SZ"),
    ]
    for asset in assets:
        store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
        store.write_daily_basic(
            pd.DataFrame({"trade_date": dates, "turnover_rate": [1.0] * len(dates)}),
            code=asset.code,
        )

    connections = []
    original_connect = duckdb_market_data.duckdb.connect

    class TrackedConnection:
        def __init__(self, connection) -> None:
            self.connection = connection
            self.close_calls = 0

        def execute(self, *args, **kwargs):
            return self.connection.execute(*args, **kwargs)

        def close(self) -> None:
            self.close_calls += 1
            self.connection.close()

    def track_connection(*args, **kwargs):
        connection = TrackedConnection(original_connect(*args, **kwargs))
        connections.append(connection)
        return connection

    monkeypatch.setattr(duckdb_market_data.duckdb, "connect", track_connection)

    data = prepare_engine_data(
        DataRequirements(
            assets=tuple(asset.key for asset in assets),
            universe="explicit",
            price_source="warehouse",
            features=("daily_basic",),
        ),
        _scope(assets, dates[0], dates[-1]),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    assert len(connections) == 1
    assert connections[0].close_calls == 1
    assert set(data.bars) == {asset.key for asset in assets}
    assert len(data.features["daily_basic"]) == len(assets) * len(dates)


def test_all_a_respects_an_explicit_nonempty_scope_subset(tmp_path: Path) -> None:
    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=8).strftime("%Y%m%d").tolist()
    assets = [
        AssetRef(asset_type=AssetType.STOCK, code="000001.SZ"),
        AssetRef(asset_type=AssetType.STOCK, code="000002.SZ"),
    ]
    for asset in assets:
        store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)

    data = prepare_engine_data(
        DataRequirements(
            assets=tuple(asset.key for asset in assets),
            universe="all_a",
            price_source="warehouse",
        ),
        _scope([assets[1]], dates[3], dates[6]),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    assert set(data.bars) == {assets[1].key}


def test_all_a_scope_read_skips_unsupported_out_of_scope_exchange_directories(tmp_path: Path) -> None:
    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=8).strftime("%Y%m%d").tolist()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
    # A raw directory outside the C-resolved effective scope need not be a supported AssetRef.
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code="430001.BJ")

    data = prepare_engine_data(
        DataRequirements(universe="all_a", price_source="warehouse"),
        _scope([asset], dates[2], dates[6]),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    assert set(data.bars) == {asset.key}


def test_all_a_fails_when_an_effective_scope_asset_file_is_missing(tmp_path: Path) -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")

    with pytest.raises(FileNotFoundError, match="000001.SZ"):
        prepare_engine_data(
            DataRequirements(universe="all_a", price_source="warehouse"),
            _scope([asset], "20240102", "20240105"),
            Settings(paths=PathSettings(data_dir=tmp_path / "warehouse")),
        )


def test_raw_vol_schema_maps_to_volume_and_qfq_is_applied_once(tmp_path: Path) -> None:
    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=6).strftime("%Y%m%d").tolist()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    raw = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [20.0, 20.0, 20.0, 10.0, 10.0, 10.0],
            "high": [20.5, 20.5, 20.5, 10.5, 10.5, 10.5],
            "low": [19.5, 19.5, 19.5, 9.5, 9.5, 9.5],
            "close": [20.0, 20.0, 20.0, 10.0, 10.0, 10.0],
            "vol": [10_000.0, 20_000.0, 30_000.0, 40_000.0, 50_000.0, 60_000.0],
            "amount": [200_000.0, 400_000.0, 600_000.0, 400_000.0, 500_000.0, 600_000.0],
            "adj_factor": [1.0, 1.0, 1.0, 2.0, 2.0, 2.0],
        }
    )
    store.write_daily_bars(raw, asset_type=AssetType.STOCK, code=asset.code)

    data = prepare_engine_data(
        DataRequirements(assets=(asset.key,), universe="explicit", price_source="warehouse"),
        MarketScope(assets=[asset], start_date=dates[0], end_date=dates[-1], adjust=AdjustMode.QFQ),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    bars = data.bars[asset.key]
    assert bars["volume"].tolist() == raw["vol"].tolist()
    assert bars["close"].tolist() == [10.0] * len(dates)


def test_b1_fallback_uses_the_prepared_price_view_without_second_qfq(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.screener.b1_panel as b1_panel

    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=8).strftime("%Y%m%d").tolist()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    raw = pd.DataFrame(
        {
            "trade_date": dates,
            "open": [20.0, 20.0, 20.0, 10.0, 10.0, 10.0, 10.0, 10.0],
            "high": [20.5, 20.5, 20.5, 10.5, 10.5, 10.5, 10.5, 10.5],
            "low": [19.5, 19.5, 19.5, 9.5, 9.5, 9.5, 9.5, 9.5],
            "close": [20.0, 20.0, 20.0, 10.0, 10.0, 10.0, 10.0, 10.0],
            "volume": [10_000.0] * len(dates),
            "adj_factor": [1.0, 1.0, 1.0, 2.0, 2.0, 2.0, 2.0, 2.0],
        }
    )
    store.write_daily_bars(raw, asset_type=AssetType.STOCK, code=asset.code)
    seen: list[pd.DataFrame] = []

    def capture_b1_input(frame: pd.DataFrame, **_params) -> pd.DataFrame:
        seen.append(frame.copy())
        return pd.DataFrame(columns=["trade_date", "score"])

    monkeypatch.setattr(b1_panel, "compute_b1_rows", capture_b1_input)
    data = prepare_engine_data(
        DataRequirements(universe="all_a", price_source="warehouse", selection="b1"),
        MarketScope(assets=[asset], start_date=dates[0], end_date=dates[-1], adjust=AdjustMode.QFQ),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    assert len(seen) == 1
    assert seen[0]["close"].tolist() == data.bars[asset.key]["close"].tolist()
    assert seen[0]["close"].tolist() == [10.0] * len(dates)


def test_b1_valid_zero_signal_cache_keeps_coverage_provenance_and_skips_recompute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.screener.b1_panel as b1_panel

    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=85).strftime("%Y%m%d").tolist()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
    b1_panel.build_b1_panel(data_dir, adjust="qfq")

    def unexpected_recompute(*_args, **_kwargs):
        raise AssertionError("a valid covered zero-signal cache must not be recomputed")

    monkeypatch.setattr(b1_panel, "compute_b1_rows", unexpected_recompute)
    requirements = DataRequirements(
        universe="all_a", price_source="warehouse", warmup_bars=2, selection="b1"
    )
    scope = MarketScope(
        assets=[asset], start_date=dates[-2], end_date=dates[-1], adjust=AdjustMode.QFQ
    )

    data = prepare_engine_data(
        requirements, scope, Settings(paths=PathSettings(data_dir=data_dir))
    )

    assert data.selections["b1"].empty
    identity = next(
        item
        for item in data.provenance["input_identities"]
        if item.get("selection_source") == "cache"
    )
    assert identity["coverage_end"] == dates[-1]
    assert identity["codes"] == [asset.code]


def test_b1_stale_source_falls_back_to_full_prefix_through_requested_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.screener.b1_panel as b1_panel

    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=90).strftime("%Y%m%d").tolist()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
    b1_panel.build_b1_panel(data_dir, adjust="qfq")
    panel_bytes = b1_panel.panel_path(data_dir).read_bytes()
    sidecar_bytes = b1_panel.meta_path(data_dir).read_bytes()
    new_date = (pd.Timestamp(dates[-1]) + pd.offsets.BDay()).strftime("%Y%m%d")
    store.write_daily_bars(_bars([new_date]), asset_type=AssetType.STOCK, code=asset.code)

    seen: list[pd.DataFrame] = []

    def capture_full_prefix(frame: pd.DataFrame, **_params) -> pd.DataFrame:
        seen.append(frame.copy())
        return pd.DataFrame(columns=["trade_date", "score"])

    monkeypatch.setattr(b1_panel, "compute_b1_rows", capture_full_prefix)
    requirements = DataRequirements(
        universe="all_a", price_source="warehouse", warmup_bars=2, selection="b1"
    )
    scope = MarketScope(
        assets=[asset], start_date=dates[-2], end_date=new_date, adjust=AdjustMode.QFQ
    )

    data = prepare_engine_data(
        requirements, scope, Settings(paths=PathSettings(data_dir=data_dir))
    )

    assert len(seen) == 1
    assert len(seen[0]) == len(dates) + 1
    assert seen[0]["trade_date"].max() == new_date
    assert data.selections["b1"].empty
    assert b1_panel.panel_path(data_dir).read_bytes() == panel_bytes
    assert b1_panel.meta_path(data_dir).read_bytes() == sidecar_bytes
    identity = next(
        item
        for item in data.provenance["input_identities"]
        if item.get("selection_source") == "derived"
    )
    assert identity["coverage_end"] == new_date


def test_b1_cache_mixed_fallback_and_future_rows_match_real_full_prefix_rules(tmp_path: Path) -> None:
    import app.screener.b1_panel as b1_panel

    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    signal_asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    quiet_asset = AssetRef(asset_type=AssetType.STOCK, code="000002.SZ")
    signal_bars = _b1_candidate_bars()
    dates = signal_bars["trade_date"].astype(str).tolist()
    store.write_daily_bars(signal_bars, asset_type=AssetType.STOCK, code=signal_asset.code)
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=quiet_asset.code)
    built_panel = b1_panel.build_b1_panel(data_dir, adjust="qfq")
    assert not built_panel.empty
    assert signal_asset.code in set(built_panel["code"])

    requirements = DataRequirements(
        universe="all_a", price_source="warehouse", warmup_bars=2, selection="b1"
    )
    scope = MarketScope(
        assets=[signal_asset, quiet_asset],
        start_date=dates[-4],
        end_date=dates[-1],
        adjust=AdjustMode.QFQ,
    )
    settings = Settings(paths=PathSettings(data_dir=data_dir))

    def core_selection(data) -> pd.DataFrame:
        selection = data.selections["b1"]
        return selection.loc[:, ["trade_date", "code", "score"]].reset_index(drop=True)

    cached = prepare_engine_data(requirements, scope, settings)
    cached_rows = core_selection(cached)
    assert signal_asset.code in set(cached_rows["code"])
    assert dates[-1] in set(cached_rows["trade_date"])

    future_date = (pd.Timestamp(dates[-1]) + pd.offsets.BDay()).strftime("%Y%m%d")
    store.write_daily_bars(_bars([future_date]), asset_type=AssetType.STOCK, code=quiet_asset.code)
    mixed = prepare_engine_data(requirements, scope, settings)
    mixed_rows = core_selection(mixed)
    pd.testing.assert_frame_equal(mixed_rows, cached_rows)
    selection_identities = [
        item for item in mixed.provenance["input_identities"]
        if item.get("selection_source") in {"cache", "derived"}
    ]
    cache_identity = next(item for item in selection_identities if item["selection_source"] == "cache")
    derived_identity = next(item for item in selection_identities if item["selection_source"] == "derived")
    assert cache_identity["codes"] == [signal_asset.code]
    assert derived_identity["asset"] == quiet_asset.key
    assert derived_identity["coverage_end"] == dates[-1]

    b1_panel.panel_path(data_dir).unlink()
    b1_panel.meta_path(data_dir).unlink()
    full_fallback = prepare_engine_data(requirements, scope, settings)
    fallback_rows = core_selection(full_fallback)
    pd.testing.assert_frame_equal(fallback_rows, cached_rows)
    assert signal_asset.code in set(fallback_rows["code"])

    future_extreme = pd.DataFrame(
        {
            "trade_date": [future_date],
            "open": [10000.0],
            "high": [20000.0],
            "low": [1.0],
            "close": [15000.0],
            "volume": [1_000_000.0],
            "amount": [15_000_000_000.0],
            "adj_factor": [100.0],
        }
    )
    store.write_daily_bars(future_extreme, asset_type=AssetType.STOCK, code=signal_asset.code)
    future_ignored = prepare_engine_data(requirements, scope, settings)
    future_rows = core_selection(future_ignored)
    pd.testing.assert_frame_equal(future_rows, cached_rows)
    signal_input_identity = next(
        item
        for item in future_ignored.provenance["input_identities"]
        if item.get("selection_source") == "derived" and item.get("asset") == signal_asset.key
    )
    assert signal_input_identity["coverage_end"] == dates[-1]

    rebuilt_with_future_anchor = b1_panel.build_b1_panel(data_dir, adjust="qfq")
    assert signal_asset.code in set(rebuilt_with_future_anchor["code"])
    future_anchored_cache = prepare_engine_data(requirements, scope, settings)
    pd.testing.assert_frame_equal(core_selection(future_anchored_cache), cached_rows)


def test_all_a_excludes_assets_with_no_history_through_scope_end(tmp_path: Path) -> None:
    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=12).strftime("%Y%m%d").tolist()
    mature = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    future_listing = AssetRef(asset_type=AssetType.STOCK, code="000002.SZ")
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=mature.code)
    store.write_daily_bars(
        _bars(dates[9:]), asset_type=AssetType.STOCK, code=future_listing.code
    )

    data = prepare_engine_data(
        DataRequirements(universe="all_a", price_source="warehouse", warmup_bars=3),
        _scope([mature, future_listing], dates[6], dates[8]),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    assert set(data.bars) == {mature.key}
    assert data.provenance["excluded_assets"] == [
        {"asset": future_listing.key, "reason": "no_rows_in_scope"}
    ]
    with pytest.raises(ValueError, match="all local stocks have no daily rows"):
        prepare_engine_data(
            DataRequirements(universe="all_a", price_source="warehouse", warmup_bars=3),
            _scope([future_listing], dates[6], dates[8]),
            Settings(paths=PathSettings(data_dir=data_dir)),
        )

def test_missing_declared_asset_data_fails_clearly(tmp_path: Path) -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    requirements = DataRequirements(assets=(asset.key,), price_source="warehouse")

    with pytest.raises(ValueError, match="No local market data.*000001.SZ"):
        prepare_engine_data(
            requirements,
            _scope([asset], "20240102", "20240105"),
            Settings(paths=PathSettings(data_dir=tmp_path / "empty")),
        )


def test_b1_selection_and_auxiliary_features_stop_at_scope_end_and_follow_local_universe(tmp_path: Path) -> None:
    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=80).strftime("%Y%m%d").tolist()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
    basic = pd.DataFrame(
        {
            "trade_date": [*dates, "20240501"],
            "ts_code": [asset.code] * (len(dates) + 1),
            "circ_mv": [1000.0] * (len(dates) + 1),
            "turnover_rate": [2.5] * (len(dates) + 1),
        }
    )
    store.write_daily_basic(basic, code=asset.code)

    namechange = pd.DataFrame(
        {
            "ts_code": [asset.code],
            "name": ["ST Example"],
            "start_date": [dates[70]],
            "end_date": [dates[74]],
        }
    )
    namechange_path = data_dir / "universe" / "namechange.parquet"
    namechange_path.parent.mkdir(parents=True)
    namechange.to_parquet(namechange_path, index=False)

    panel = pd.DataFrame(
        {
            "trade_date": [dates[74], dates[76], dates[78], dates[76]],
            "code": [asset.code, asset.code, asset.code, "999999.SZ"],
            "score": [1.25, 2.5, 9.0, 8.0],
        }
    )
    screen_dir = data_dir / "screen"
    screen_dir.mkdir()
    panel.to_parquet(screen_dir / "b1_daily.parquet", index=False)

    requirements = DataRequirements(
        universe="all_a",
        price_source="warehouse",
        warmup_bars=3,
        features=("daily_basic", "st_status"),
        selection="b1",
    )
    scope = _scope([asset], dates[75], dates[77])

    data = prepare_engine_data(requirements, scope, Settings(paths=PathSettings(data_dir=data_dir)))

    daily_basic = data.features["daily_basic"]
    st_status = data.features["st_status"]
    selection = data.selections["b1"]
    assert daily_basic["trade_date"].max() == dates[77]
    assert "20240501" not in set(daily_basic["trade_date"])
    assert st_status["trade_date"].max() <= dates[77]
    # A parquet without a versioned sidecar is stale. The local bars here are
    # monotonically rising and do not meet the B1 J condition, so the untrusted
    # hand-written rows are ignored by the read-only fallback.
    assert selection.empty
    assert {"trade_date", "code", "score"}.issubset(selection.columns)
    current_st = st_status.loc[st_status["trade_date"] == dates[75], "is_st"]
    assert current_st.tolist() == [False]
    assert all(item["sha256"] and item["path"] for item in data.provenance["input_identities"])


def test_circulating_market_value_feature_is_bounded_to_prepared_assets_and_dates(tmp_path: Path) -> None:
    data_dir = tmp_path / "warehouse"
    store = _store(data_dir)
    dates = pd.bdate_range("2024-01-01", periods=8).strftime("%Y%m%d").tolist()
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
    circ_mv = pd.DataFrame(
        {
            "ts_code": [asset.code, asset.code, asset.code, "999999.SZ"],
            "trade_date": [dates[3], dates[6], "20240501", dates[6]],
            "circ_mv_yi": [120.0, 180.0, 999.0, 999.0],
        }
    )
    screen_dir = data_dir / "screen"
    screen_dir.mkdir()
    circ_mv.to_parquet(screen_dir / "circ_mv.parquet", index=False)

    data = prepare_engine_data(
        DataRequirements(
            universe="all_a",
            price_source="warehouse",
            warmup_bars=2,
            features=("circ_mv",),
        ),
        _scope([asset], dates[4], dates[6]),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    feature = data.features["circ_mv"]
    assert set(feature["asset"]) == {asset.key}
    assert set(feature["trade_date"]) == {dates[3], dates[6]}
    assert feature["circ_mv_yi"].tolist() == [120.0, 180.0]

def test_amv_reference_preparation_accepts_date_only_and_midnight_dates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    amv_root = tmp_path / "amv_bt"
    reference_dir = amv_root / "data"
    reference_dir.mkdir(parents=True)
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(amv_root))
    dates = ["2024/01/02", "2024-01-03", "2024-01-04 00:00:00", "20240105"]
    frame = pd.DataFrame(
        {
            "date": dates,
            "open": [10.0, 11.0, 12.0, 13.0],
            "high": [10.5, 11.5, 12.5, 13.5],
            "low": [9.5, 10.5, 11.5, 12.5],
            "close": [10.0, 11.0, 12.0, 13.0],
        }
    )
    frame.to_csv(reference_dir / "idx2000.csv", index=False)
    asset = AssetRef(asset_type=AssetType.INDEX, code="932000.CSI")
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="amv_reference", warmup_bars=1
    )
    scope = MarketScope(assets=[asset], start_date="20240103", end_date="20240104")

    data = prepare_engine_data(
        requirements, scope, Settings(paths=PathSettings(data_dir=tmp_path / "warehouse"))
    )

    prepared = data.bars[asset.key]
    assert prepared["trade_date"].tolist() == ["20240102", "20240103", "20240104"]
    assert prepared["close"].tolist() == [10.0, 11.0, 12.0]


def test_amv_reference_rejects_non_midnight_intraday_dates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    amv_root = tmp_path / "amv_bt"
    reference_dir = amv_root / "data"
    reference_dir.mkdir(parents=True)
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(amv_root))
    pd.DataFrame(
        {
            "date": ["2024-01-02 15:00:00"],
            "open": [10.0],
            "high": [10.5],
            "low": [9.5],
            "close": [10.0],
        }
    ).to_csv(reference_dir / "idx2000.csv", index=False)
    asset = AssetRef(asset_type=AssetType.INDEX, code="932000.CSI")
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="amv_reference", warmup_bars=0
    )

    with pytest.raises(ValueError, match="intraday timestamps.*daily"):
        prepare_engine_data(
            requirements,
            _scope([asset], "20240102", "20240102"),
            Settings(paths=PathSettings(data_dir=tmp_path / "warehouse")),
        )


def test_strategy_input_scope_rejects_non_daily_frequency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    amv_root = tmp_path / "amv_bt"
    reference_dir = amv_root / "data"
    reference_dir.mkdir(parents=True)
    monkeypatch.setenv("QBW_AMV_BT_DIR", str(amv_root))
    pd.DataFrame(
        {"date": ["2024-01-02"], "open": [10.0], "high": [10.5], "low": [9.5], "close": [10.0]}
    ).to_csv(reference_dir / "idx2000.csv", index=False)
    asset = AssetRef(asset_type=AssetType.INDEX, code="932000.CSI")
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="amv_reference", warmup_bars=0
    )
    scope = MarketScope(
        assets=[asset], start_date="20240102", end_date="20240102", frequency=Frequency.MINUTE
    )

    with pytest.raises(ValueError, match="daily frequency only"):
        prepare_engine_data(requirements, scope, Settings(paths=PathSettings(data_dir=tmp_path / "warehouse")))


def test_daily_bar_normalization_rejects_duplicate_dates() -> None:
    from app.market.strategy_inputs import _normalize_bars

    frame = pd.concat([_bars(["20240102", "20240103"]), _bars(["20240103"])], ignore_index=True)

    with pytest.raises(ValueError, match="duplicate bar dates.*20240103"):
        _normalize_bars(frame, "stock:000001.SZ")


def test_builtin_warehouse_bars_are_normalized_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.market import strategy_inputs

    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    data_dir = tmp_path / "data"
    store = _store(data_dir)
    dates = ["20240102", "20240103", "20240104"]
    store.write_daily_bars(_bars(dates), asset_type=AssetType.STOCK, code=asset.code)
    calls: list[str] = []
    original = strategy_inputs._normalize_bars

    def count_normalization(frame: pd.DataFrame, key: str, **kwargs: object) -> pd.DataFrame:
        calls.append(key)
        return original(frame, key, **kwargs)

    monkeypatch.setattr(strategy_inputs, "_normalize_bars", count_normalization)
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="warehouse", warmup_bars=1
    )
    data = prepare_engine_data(
        requirements,
        _scope([asset], dates[1], dates[2]),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    assert calls == [asset.key]
    assert data.bars[asset.key]["trade_date"].tolist() == dates


def test_custom_provider_registered_as_warehouse_still_normalizes_and_rejects_duplicates(
    tmp_path: Path,
) -> None:
    from app.market.input_providers import InputProviderRegistry, ProviderResult

    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    duplicate_bars = {asset.key: _bars(["20240102", "20240102"])}
    registry = InputProviderRegistry()
    registry.register(
        "bars",
        "warehouse",
        lambda _context: ProviderResult(
            value=duplicate_bars,
            provider_id="tests.named-warehouse",
            provider_version="1",
        ),
    )
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="warehouse", warmup_bars=0
    )

    with pytest.raises(ValueError, match="duplicate bar dates.*20240102"):
        prepare_engine_data(
            requirements,
            _scope([asset], "20240102", "20240102"),
            Settings(paths=PathSettings(data_dir=tmp_path)),
            registry=registry,
        )


def test_custom_unhashable_warehouse_callback_is_not_mistaken_for_builtin(tmp_path: Path) -> None:
    from app.market.input_providers import InputProviderRegistry, ProviderResult

    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    duplicate_bars = {asset.key: _bars(["20240102", "20240102"])}

    class CustomWarehouseProvider:
        __hash__ = None

        def __eq__(self, _other: object) -> bool:
            return True

        def __call__(self, _context: object) -> ProviderResult:
            return ProviderResult(
                value=duplicate_bars,
                provider_id="tests.unhashable-warehouse",
                provider_version="1",
            )

    registry = InputProviderRegistry()
    registry.register("bars", "warehouse", CustomWarehouseProvider())
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="warehouse", warmup_bars=0
    )

    with pytest.raises(ValueError, match="duplicate bar dates.*20240102"):
        prepare_engine_data(
            requirements,
            _scope([asset], "20240102", "20240102"),
            Settings(paths=PathSettings(data_dir=tmp_path)),
            registry=registry,
        )


def test_builtin_warehouse_projection_keeps_only_normalized_bar_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.data.storage.duckdb_market_data import DuckDBMarketData

    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    data_dir = tmp_path / "data"
    frame = _bars(["20240102"]).assign(
        vol=[10.0],
        ts_code=[asset.code],
        vendor_extra=["ignored"],
        raw_close=[9.5],
        pct_chg=[0.5],
    )
    frame["volume"] = [1000.0]
    _store(data_dir).write_daily_bars(frame, asset_type=AssetType.STOCK, code=asset.code)
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="warehouse", warmup_bars=0
    )
    projections: list[list[str] | None] = []
    original_history = DuckDBMarketData.history

    def capture_projection(self: DuckDBMarketData, **kwargs: Any) -> pd.DataFrame:
        projection = kwargs.get("projection_fields")
        projections.append(list(projection) if projection is not None else None)
        return original_history(self, **kwargs)

    monkeypatch.setattr(DuckDBMarketData, "history", capture_projection)

    data = prepare_engine_data(
        requirements,
        _scope([asset], "20240102", "20240102"),
        Settings(paths=PathSettings(data_dir=data_dir)),
    )

    bars = data.bars[asset.key]
    assert bars.columns.tolist() == ["trade_date", "open", "high", "low", "close", "volume", "amount", "adj_factor", "raw_close", "pct_chg"]
    assert bars.loc[0, "volume"] == 1000.0
    assert "vendor_extra" not in bars and "ts_code" not in bars and "vol" not in bars
    assert projections == [["trade_date", "open", "high", "low", "close", "volume", "amount", "adj_factor", "raw_close", "pct_chg", "vol"]]


def test_warehouse_projection_preserves_required_bar_error_from_normalizer(tmp_path: Path) -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    data_dir = tmp_path / "data"
    _store(data_dir).write_daily_bars(
        _bars(["20240102"]).drop(columns=["open"]),
        asset_type=AssetType.STOCK,
        code=asset.code,
    )
    requirements = DataRequirements(
        assets=(asset.key,), universe="explicit", price_source="warehouse", warmup_bars=0
    )

    with pytest.raises(ValueError, match="daily input for stock:000001.SZ is missing columns: open"):
        prepare_engine_data(
            requirements,
            _scope([asset], "20240102", "20240102"),
            Settings(paths=PathSettings(data_dir=data_dir)),
        )


def test_duckdb_history_empty_fields_keeps_all_columns(tmp_path: Path) -> None:
    from app.data.storage.duckdb_market_data import DuckDBMarketData

    store = _store(tmp_path / "data")
    expected = _bars(["20240102"])
    store.write_daily_bars(expected, asset_type=AssetType.STOCK, code="000001.SZ")

    actual = DuckDBMarketData(store).history(asset_type=AssetType.STOCK, code="000001.SZ", fields=[])

    assert actual.columns.tolist() == expected.columns.tolist()
    assert actual.to_dict("records") == expected.to_dict("records")



def test_screener_feature_grouping_matches_per_asset_merge_exactly() -> None:
    from app.market.strategy_inputs import _prepare_screener

    dates = pd.bdate_range("2024-01-01", periods=6).strftime("%Y%m%d").tolist()
    assets = [
        AssetRef(asset_type=AssetType.STOCK, code="000001.SZ"),
        AssetRef(asset_type=AssetType.STOCK, code="000002.SZ"),
    ]
    bars = {asset.key: _bars(dates) for asset in assets}
    daily_basic = pd.DataFrame(
        {
            "trade_date": [dates[1], dates[3], dates[0], dates[4]],
            "asset": [assets[0].key, assets[0].key, assets[1].key, assets[1].key],
            "code": [asset.code for asset in (assets[0], assets[0], assets[1], assets[1])],
            "ts_code": [asset.code for asset in (assets[0], assets[0], assets[1], assets[1])],
            "turnover_rate": [1.0, 2.0, 3.0, 4.0],
        }
    )
    st_status = pd.DataFrame(
        {
            "trade_date": [dates[2], dates[4], dates[0]],
            "asset": [assets[0].key, assets[0].key, assets[1].key],
            "code": [asset.code for asset in (assets[0], assets[0], assets[1])],
            "is_st": [True, False, True],
        }
    )
    features = {"daily_basic": daily_basic, "st_status": st_status}
    screener = _prepare_screener(bars, features)

    for asset in assets:
        expected = bars[asset.key].copy()
        rows = daily_basic.loc[daily_basic["asset"] == asset.key].drop(
            columns=[column for column in ("asset", "ts_code") if column in daily_basic.columns],
            errors="ignore",
        )
        if not rows.empty:
            expected = expected.merge(rows, on="trade_date", how="left", suffixes=("", "_daily_basic"))
        events = st_status.loc[st_status["asset"] == asset.key, ["trade_date", "is_st"]]
        if not events.empty:
            current_status = pd.DataFrame({"trade_date": expected["trade_date"]}).merge(
                events, on="trade_date", how="left"
            )
            current_status["is_st"] = (
                current_status["is_st"].astype("boolean").ffill().fillna(False).astype(bool)
            )
            expected = expected.merge(current_status, on="trade_date", how="left")
        pd.testing.assert_frame_equal(screener.loader(asset.code), expected)

    detached = screener.loader(assets[0].code)
    detached.loc[0, "close"] = -1.0
    assert screener.loader(assets[0].code).loc[0, "close"] == bars[assets[0].key].loc[0, "close"]


def test_prepared_screener_merges_features_on_first_access_and_uses_snapshots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.market.strategy_inputs import _prepare_screener
    from app.screener.screen import PanelScreener

    dates = pd.bdate_range("2024-01-01", periods=6).strftime("%Y%m%d").tolist()
    assets = [
        AssetRef(asset_type=AssetType.STOCK, code="000001.SZ"),
        AssetRef(asset_type=AssetType.STOCK, code="000002.SZ"),
    ]
    bars = {asset.key: _bars(dates) for asset in assets}
    daily_basic = pd.DataFrame(
        {
            "trade_date": [dates[1], dates[3], dates[0], dates[4]],
            "asset": [assets[0].key, assets[0].key, assets[1].key, assets[1].key],
            "code": [asset.code for asset in (assets[0], assets[0], assets[1], assets[1])],
            "ts_code": [asset.code for asset in (assets[0], assets[0], assets[1], assets[1])],
            "turnover_rate": [1.0, 2.0, 3.0, 4.0],
        }
    )
    st_status = pd.DataFrame(
        {
            "trade_date": [dates[2], dates[4], dates[0]],
            "asset": [assets[0].key, assets[0].key, assets[1].key],
            "code": [asset.code for asset in (assets[0], assets[0], assets[1])],
            "is_st": [True, False, True],
        }
    )
    features = {"daily_basic": daily_basic, "st_status": st_status}

    expected: dict[str, pd.DataFrame] = {}
    for asset in assets:
        expected_frame = bars[asset.key].copy()
        rows = daily_basic.loc[daily_basic["asset"] == asset.key].drop(
            columns=["asset", "ts_code"], errors="ignore"
        )
        if not rows.empty:
            expected_frame = expected_frame.merge(
                rows, on="trade_date", how="left", suffixes=("", "_daily_basic")
            )
        events = st_status.loc[st_status["asset"] == asset.key, ["trade_date", "is_st"]]
        if not events.empty:
            current_status = pd.DataFrame({"trade_date": expected_frame["trade_date"]}).merge(
                events, on="trade_date", how="left"
            )
            current_status["is_st"] = (
                current_status["is_st"].astype("boolean").ffill().fillna(False).astype(bool)
            )
            expected_frame = expected_frame.merge(current_status, on="trade_date", how="left")
        expected[asset.code] = expected_frame

    merge_calls: list[None] = []
    original_merge = pd.DataFrame.merge

    def count_merge(self: pd.DataFrame, *args: object, **kwargs: object) -> pd.DataFrame:
        merge_calls.append(None)
        return original_merge(self, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "merge", count_merge)
    progress_events: list[tuple[int, int | None, str]] = []
    screener = _prepare_screener(
        bars,
        features,
        progress=lambda done, total, message: progress_events.append((done, total, message)),
    )

    assert isinstance(screener, PanelScreener)
    assert merge_calls == []
    assert any("准备筛选行情快照 0/2" in message for _, _, message in progress_events)
    assert any("准备筛选行情快照 1/2" in message for _, _, message in progress_events)
    assert any("准备筛选行情快照 2/2" in message for _, _, message in progress_events)
    assert progress_events[-1][2] == "准备：筛选面板输入快照准备完成"
    assert screener.loader is not None
    assert screener.loader.codes == sorted(asset.code for asset in assets)
    assert screener.local_codes() == sorted(asset.code for asset in assets)

    # Inputs can be mutated after construction without changing the captured view.
    for asset in assets:
        bars[asset.key].loc[0, "close"] = -1.0
    daily_basic.loc[:, "turnover_rate"] = -1.0
    st_status.loc[:, "is_st"] = False

    first = screener.loader(assets[0].code)
    assert first is not None
    pd.testing.assert_frame_equal(first, expected[assets[0].code])
    first_merge_count = len(merge_calls)
    assert first_merge_count > 0

    first.loc[0, "close"] = -2.0
    second = screener.loader(assets[0].code)
    assert second is not None
    pd.testing.assert_frame_equal(second, expected[assets[0].code])
    assert len(merge_calls) == first_merge_count

    result = screener.screen(dates[0], "close > 0", universe="local", tradable=False, use_cache=False)
    assert result.codes == sorted(asset.code for asset in assets)
    assert len(merge_calls) > first_merge_count
    before_cached_reads = len(merge_calls)
    for asset in assets:
        pd.testing.assert_frame_equal(screener.loader(asset.code), expected[asset.code])
    assert len(merge_calls) == before_cached_reads


def test_screener_validates_st_boolean_values_for_prepared_stock_dates() -> None:
    from app.market.strategy_inputs import _prepare_screener

    dates = ["20240102", "20240103"]
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")
    bars = {asset.key: _bars(dates)}
    invalid_st = pd.DataFrame(
        {"trade_date": [dates[0]], "asset": [asset.key], "is_st": ["not-a-boolean"]}
    )

    with pytest.raises((TypeError, ValueError)):
        _prepare_screener(bars, {"st_status": invalid_st})

    out_of_range_st = pd.DataFrame(
        {"trade_date": ["20250101"], "asset": [asset.key], "is_st": ["not-a-boolean"]}
    )
    screener = _prepare_screener(bars, {"st_status": out_of_range_st})
    frame = screener.loader(asset.code)
    assert frame is not None
    assert frame["is_st"].tolist() == [False, False]

