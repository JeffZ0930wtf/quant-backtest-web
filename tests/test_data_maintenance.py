from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.core.config import PathSettings, Settings
from app.data.coverage_index import CoverageIndex
from app.data.storage.parquet_store import MarketDataStore
from app.data.sync.runs import SyncRunStore
from app.tasks.service import TaskService


class FakeRawProvider:
    def __init__(self, *, fail_code: str | None = None) -> None:
        self.fail_code = fail_code
        self.calls: list[tuple[str, dict[str, object]]] = []

    def query(self, api_name: str, **params: object) -> pd.DataFrame:
        self.calls.append((api_name, dict(params)))
        code = str(params.get("ts_code", ""))
        if code and code == self.fail_code:
            raise ValueError("token=sentinel-maintenance-secret")
        if api_name == "daily":
            return pd.DataFrame(
                [
                    {
                        "ts_code": code,
                        "trade_date": "20260102",
                        "open": 10.0,
                        "high": 12.0,
                        "low": 9.0,
                        "close": 11.0,
                        "pre_close": 10.0,
                        "change": 1.0,
                        "pct_chg": 10.0,
                        "vol": 37.0,
                        "amount": 23.0,
                    },
                    {
                        "ts_code": code,
                        "trade_date": "20260102",
                        "open": 20.0,
                        "high": 22.0,
                        "low": 19.0,
                        "close": 21.0,
                        "pre_close": 20.0,
                        "change": 1.0,
                        "pct_chg": 5.0,
                        "vol": 99.0,
                        "amount": 77.0,
                    },
                ]
            )
        if api_name == "adj_factor":
            return pd.DataFrame([{"ts_code": code, "trade_date": "20260102", "adj_factor": 2.5}])
        raise AssertionError(f"unexpected API {api_name}")


def _settings(tmp_path: Path) -> Settings:
    return Settings(paths=PathSettings(data_dir=tmp_path / "data", result_dir=tmp_path / "results"))


def _write_universe(store: MarketDataStore, codes: list[str]) -> None:
    path = store.base_dir / "universe" / "stock_basic.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"ts_code": code} for code in codes]).to_parquet(path, index=False)


def test_stock_history_uses_raw_profile_and_keeps_partial_success(tmp_path: Path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters

    from app.data.maintenance import MaintenanceRequest, run_maintenance

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    _write_universe(store, ["000001.SZ", "000002.SZ"])
    provider = FakeRawProvider(fail_code="000002.SZ")
    panel_checks = []
    monkeypatch.setattr(
        adapters,
        "b1_panel_is_current",
        lambda data_dir, *, adjust="qfq": panel_checks.append((data_dir, adjust)) or True,
    )
    monkeypatch.setattr(adapters, "build_b1_panel", lambda *_args, **_kwargs: pytest.fail("current panel must be reused"))

    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="full_history",
            workflow="stock_history",
            options={
                "codes": ["000001.SZ", "000002.SZ"],
                "workers": 2,
                "rate": 0,
            },
        ),
        provider=provider,
        store=store,
    )

    assert result.status == "partial"
    assert result.counts == {
        "unit": "asset",
        "requested": 2,
        "completed": 2,
        "success": 1,
        "skipped": 0,
        "empty": 0,
        "failed": 1,
        "rows": 1,
    }
    written = pd.read_parquet(store.daily_bars_path("stock", "000001.SZ"))
    row = written.iloc[0]
    assert row["vol"] == 37.0
    assert row["amount"] == 23.0
    assert row["adj_factor"] == 2.5
    assert "volume" not in written.columns
    assert result.errors[0]["item"] == "000002.SZ"
    assert "sentinel-maintenance-secret" not in json.dumps(result.to_dict())
    assert result.legacy_payload["failed"] == 1
    panel_stage = next(stage for stage in result.stages if stage["name"] == "b1_panel")
    assert panel_checks == [(store.base_dir, "qfq")]
    assert panel_stage["skipped"] == 1 and panel_stage["failed"] == 0
    assert TaskService(settings.paths.result_dir).get(result.task_id).status == "failed"
    assert CoverageIndex(settings.paths.data_dir).summary(
        CoverageIndex(settings.paths.data_dir).load(refresh=True), "stock"
    )["assets"] == 1
    disk_result = settings.paths.result_dir / "data_updates" / f"{result.maintenance_id}.json"
    assert disk_result.exists()
    assert "sentinel-maintenance-secret" not in disk_result.read_text(encoding="utf-8")
    assert SyncRunStore(settings.paths.data_dir).list() == []


def test_invalid_request_is_rejected_before_provider_calls(tmp_path: Path) -> None:
    from app.data.maintenance import MaintenanceRequest, run_maintenance

    settings = _settings(tmp_path)
    provider = FakeRawProvider()

    with pytest.raises(ValueError, match="option"):
        run_maintenance(
            settings,
            MaintenanceRequest(
                kind="full_history",
                workflow="stock_history",
                options={"provider_url": "http://example.invalid"},
            ),
            provider=provider,
            store=MarketDataStore(settings.paths.data_dir),
        )

    assert provider.calls == []
    assert not (settings.paths.result_dir / "tasks").exists()


def test_ensure_scope_keeps_local_data_fast_path(tmp_path: Path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters

    from app.data.maintenance import MaintenanceRequest, run_maintenance

    from app.market.scope import MarketScope

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    store.write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260102", "open": 10, "high": 10, "low": 10, "close": 10, "volume": 1, "amount": 2},
                {"ts_code": "000001.SZ", "trade_date": "20260105", "open": 11, "high": 11, "low": 11, "close": 11, "volume": 1, "amount": 2},
            ]
        ),
        asset_type="stock",
        code="000001.SZ",
        overwrite=True,
    )
    provider = FakeRawProvider()
    monkeypatch.setattr(adapters, "b1_panel_is_current", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(adapters, "build_b1_panel", lambda *_args, **_kwargs: pytest.fail("current panel must be reused"))

    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="ensure_scope",
            workflow="ensure_scope",
            scope={
                "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
                "start_date": "20260102",
                "end_date": "20260105",
                "frequency": "daily",
                "adjust": "none",
            },
        ),
        provider=provider,
        store=store,
    )

    assert result.status == "success"
    assert provider.calls == []
    assert result.counts["requested"] == 1
    assert result.counts["success"] == 0
    assert result.counts["skipped"] == 1
    assert result.counts["success"] + result.counts["skipped"] == result.counts["completed"]
    panel_stage = next(stage for stage in result.stages if stage["name"] == "b1_panel")
    assert panel_stage["skipped"] == 1
    item = result.legacy_payload["stock:000001.SZ"]
    assert item.synced is False
    assert item.before.covers_requested_range is True


def test_ensure_scope_etf_does_not_refresh_b1_panel(tmp_path: Path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters

    from app.data.maintenance import MaintenanceRequest, run_maintenance

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    store.write_daily_bars(
        pd.DataFrame(
            [
                {"ts_code": "510300.SH", "trade_date": day, "open": 4.0, "high": 4.1,
                 "low": 3.9, "close": 4.0, "volume": 100.0, "amount": 400.0}
                for day in ("20260102", "20260105")
            ]
        ),
        asset_type="etf",
        code="510300.SH",
        overwrite=True,
    )
    monkeypatch.setattr(adapters, "b1_panel_is_current", lambda *_args, **_kwargs: pytest.fail("ETF updates do not validate B1"))
    monkeypatch.setattr(adapters, "build_b1_panel", lambda *_args, **_kwargs: pytest.fail("ETF updates do not build B1"))

    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="ensure_scope",
            workflow="ensure_scope",
            scope={
                "assets": [{"asset_type": "etf", "code": "510300.SH"}],
                "start_date": "20260102",
                "end_date": "20260105",
                "frequency": "daily",
                "adjust": "none",
            },
        ),
        provider=FakeRawProvider(),
        store=store,
    )

    assert result.status == "success"
    assert all(stage["name"] != "b1_panel" for stage in result.stages)


def test_daily_basic_date_preserves_exact_one_date_merge_and_has_no_other_work(tmp_path, monkeypatch) -> None:
    import app.data.sync.market_data as market_data

    from app.data.maintenance import MaintenanceRequest, run_maintenance

    class ExactDateProvider:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
            self.calls.append(trade_date)
            return pd.DataFrame(
                [
                    {
                        "ts_code": "000001.SZ",
                        "trade_date": trade_date,
                        "total_mv": 1.234,
                        "circ_mv": 2.345,
                        "total_share": 3.456,
                        "source_marker": "incoming",
                    }
                ]
            )

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    store.write_daily_basic(
        pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": 9.0, "source_marker": "old"},
                {"ts_code": "000001.SZ", "trade_date": "20260105", "total_mv": 7.0},
            ]
        ),
        code="000001.SZ",
        overwrite=True,
    )
    provider = ExactDateProvider()
    normalize_calls = 0
    original_normalize = market_data._normalize_daily_basic

    def count_normalize(frame: pd.DataFrame) -> pd.DataFrame:
        nonlocal normalize_calls
        normalize_calls += 1
        return original_normalize(frame)

    monkeypatch.setattr(market_data, "_normalize_daily_basic", count_normalize)

    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="daily",
            workflow="daily_basic_date",
            options={"trade_date": "20260102"},
        ),
        provider=provider,
        store=store,
    )

    saved = pd.read_parquet(store.daily_basic_path("000001.SZ")).set_index("trade_date")
    assert provider.calls == ["20260102"]
    assert normalize_calls == 1
    assert set(saved.index) == {"20260102", "20260105"}
    assert saved.loc["20260102", "total_mv"] == 12340.0
    assert saved.loc["20260102", "circ_mv"] == pytest.approx(23450.0)
    assert saved.loc["20260102", "total_share"] == pytest.approx(34560.0)
    assert saved.loc["20260102", "source_marker"] == "incoming"
    assert saved.loc["20260105", "total_mv"] == 7.0
    assert result.status == "success"
    assert result.sync_ids == []
    assert not (settings.paths.result_dir / "last_update.json").exists()
    assert SyncRunStore(settings.paths.data_dir).list() == []
    assert not store.trade_calendar_path("SSE").exists()
    assert not store.daily_bars_path("stock", "000001.SZ").exists()


def test_daily_basic_date_failure_is_safe_and_marks_task_failed(tmp_path) -> None:
    from app.data.maintenance import MaintenanceRequest, run_maintenance

    class FailingProvider:
        def fetch_daily_basic_by_trade_date(self, *, trade_date: str) -> pd.DataFrame:
            raise ValueError("token=sentinel-daily-basic-secret")

    settings = _settings(tmp_path)
    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="daily",
            workflow="daily_basic_date",
            options={"trade_date": "20260102"},
        ),
        provider=FailingProvider(),
        store=MarketDataStore(settings.paths.data_dir),
    )

    safe = json.dumps(result.to_dict())
    stored = (settings.paths.result_dir / "data_updates" / f"{result.maintenance_id}.json").read_text(
        encoding="utf-8"
    )
    assert result.status == "failed"
    assert TaskService(settings.paths.result_dir).get(result.task_id).status == "failed"
    assert "sentinel-daily-basic-secret" not in safe
    assert "sentinel-daily-basic-secret" not in stored
    assert not (settings.paths.data_dir / "stock" / "daily_basic").exists()
    assert SyncRunStore(settings.paths.data_dir).list() == []

def test_stock_daily_basic_history_preserves_raw_values_duplicates_and_overwrite(tmp_path) -> None:
    from app.data.maintenance import MaintenanceRequest, run_maintenance

    class DailyBasicProvider:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object]]] = []

        def query(self, api_name: str, **params: object) -> pd.DataFrame:
            self.calls.append((api_name, dict(params)))
            assert api_name == "daily_basic"
            return pd.DataFrame(
                [
                    {"ts_code": "000001.SZ", "trade_date": "20260102", "close": 10.0, "total_mv": 1.5, "float_share": 2.5, "provider_extra": "first"},
                    {"ts_code": "000001.SZ", "trade_date": "20260102", "close": 99.0, "total_mv": 99.0, "float_share": 99.0, "provider_extra": "duplicate"},
                    {"ts_code": "000001.SZ", "trade_date": "20260105", "close": 11.0, "total_mv": 2.5, "float_share": 3.5, "provider_extra": "later"},
                ]
            )

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    _write_universe(store, ["000001.SZ"])
    store.write_daily_basic(
        pd.DataFrame([{"ts_code": "000001.SZ", "trade_date": "20251231", "total_mv": 777.0}]),
        code="000001.SZ",
        overwrite=True,
    )
    provider = DailyBasicProvider()

    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="full_history",
            workflow="stock_daily_basic_history",
            options={"codes": ["000001.SZ"], "workers": 1, "rate": 0},
        ),
        provider=provider,
        store=store,
    )

    frame = pd.read_parquet(store.daily_basic_path("000001.SZ")).set_index("trade_date")
    assert [api for api, _params in provider.calls] == ["daily_basic"]
    assert provider.calls[0][1]["ts_code"] == "000001.SZ"
    assert set(frame.index) == {"20260102", "20260105"}
    assert frame.loc["20260102", "close"] == 10.0
    assert frame.loc["20260102", "total_mv"] == 1.5
    assert frame.loc["20260102", "float_share"] == 2.5
    assert frame.loc["20260102", "provider_extra"] == "first"
    assert result.status == "success"
    assert result.legacy_payload["rows"] == 2


def test_daily_update_skip_bars_still_refreshes_fixture_amv_and_last_update(tmp_path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters

    from app.data.maintenance import MaintenanceRequest, run_maintenance

    class NeverProvider:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def query(self, api_name: str, **params: object) -> pd.DataFrame:
            self.calls.append(api_name)
            raise AssertionError("skip_bars must not query provider")

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    amv_dir = store.base_dir / "series" / "amv"
    amv_dir.mkdir(parents=True)
    (amv_dir / "calendar.json").write_text(json.dumps(["2026-01-02"]), encoding="utf-8")
    np.save(amv_dir / "amv_partial.npy", np.asarray([100.0]))
    monkeypatch.setattr(
        adapters,
        "amv_sums",
        lambda _store: pd.Series(
            [200.0, 300.0],
            index=pd.Index(["20260102", "20260105"]),
        ),
    )
    provider = NeverProvider()

    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="daily",
            workflow="daily_update",
            options={"date": "20260105", "skip_bars": True},
        ),
        provider=provider,
        store=store,
    )

    last_update = json.loads((settings.paths.result_dir / "last_update.json").read_text(encoding="utf-8"))
    calendar = json.loads((amv_dir / "calendar.json").read_text(encoding="utf-8"))
    amv_values = np.load(amv_dir / "amv_partial.npy")
    assert provider.calls == []
    assert last_update["days_updated"] == []
    assert last_update["amv"]["status"] == "appended"
    assert last_update["amv"]["scale"] == 0.5
    assert calendar == ["2026-01-02", "2026-01-05"]
    assert amv_values.tolist() == [100.0, 150.0]
    assert result.status == "success"
    assert result.outputs == ["last_update.json", "series/amv/amv_partial.npy", "series/amv/calendar.json"]
    assert result.legacy_payload["amv"]["amv_last"] == 150.0


def test_daily_update_refreshes_stale_b1_panel_without_new_market_days(tmp_path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters

    from app.data.maintenance import MaintenanceRequest, run_maintenance

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    calls = []
    monkeypatch.setattr(adapters, "_missing_days", lambda *_args: [])
    monkeypatch.setattr(adapters, "_update_amv", lambda *_args: {"status": "up-to-date"})
    monkeypatch.setattr(
        adapters,
        "b1_panel_is_current",
        lambda data_dir, *, adjust="qfq": calls.append(("current", data_dir, adjust)) or False,
        raising=False,
    )

    def build_panel(data_dir, *, adjust="qfq", progress=None):
        calls.append(("build", data_dir, adjust))
        if progress is not None:
            progress(0, 0)
        return pd.DataFrame(columns=["trade_date", "code", "score"])

    monkeypatch.setattr(adapters, "build_b1_panel", build_panel, raising=False)

    result = run_maintenance(
        settings,
        MaintenanceRequest(kind="daily", workflow="daily_update", options={"date": "20260105"}),
        provider=object(),
        store=store,
    )

    panel_stage = next(stage for stage in result.stages if stage["name"] == "b1_panel")
    assert calls == [("current", store.base_dir, "qfq"), ("build", store.base_dir, "qfq")]
    assert panel_stage["success"] == 1 and panel_stage["failed"] == 0
    assert panel_stage["rows"] == 0
    assert result.status == "success"
    assert "screen/b1_daily.parquet" in result.outputs
    assert "screen/b1_daily.json" in result.outputs


def test_b1_panel_progress_exception_keeps_previous_pair_and_reports_refresh_failure(tmp_path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters
    from app.data.maintenance import MaintenanceRequest, validate_maintenance_request
    from app.screener.b1_panel import meta_path, panel_path

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    dates = pd.bdate_range("2026-01-02", periods=80).strftime("%Y%m%d").tolist()
    values = np.linspace(10.0, 12.0, len(dates))
    store.write_daily_bars(
        pd.DataFrame(
            {
                "ts_code": "000001.SZ",
                "trade_date": dates,
                "open": values,
                "high": values + 0.1,
                "low": values - 0.1,
                "close": values,
                "volume": np.full(len(dates), 10_000.0),
                "amount": np.full(len(dates), 100_000.0),
                "adj_factor": np.ones(len(dates)),
            }
        ),
        asset_type="stock",
        code="000001.SZ",
        overwrite=True,
    )
    panel_file = panel_path(store.base_dir)
    metadata_file = meta_path(store.base_dir)
    panel_file.parent.mkdir(parents=True, exist_ok=True)
    previous_panel = b"previous-panel-bytes"
    previous_metadata = b'{"previous": true}\n'
    panel_file.write_bytes(previous_panel)
    metadata_file.write_bytes(previous_metadata)
    monkeypatch.setattr(adapters, "_missing_days", lambda *_args: [])
    monkeypatch.setattr(adapters, "_update_amv", lambda *_args: {"status": "up-to-date"})
    progress_calls = 0

    def cancel_at_publish_checkpoint(done, total, message):
        nonlocal progress_calls
        if message == "B1 candidate panel":
            progress_calls += 1
            if progress_calls == 2:
                raise RuntimeError("cancel requested")

    request = validate_maintenance_request(
        MaintenanceRequest(kind="daily", workflow="daily_update", options={"date": "20260105"})
    )
    outcome = adapters.execute_maintenance(
        settings=settings,
        request=request,
        provider=object(),
        store=store,
        progress=cancel_at_publish_checkpoint,
    )

    panel_stage = next(stage for stage in outcome.stages if stage["name"] == "b1_panel")
    assert progress_calls == 2
    assert panel_stage["failed"] == 1 and panel_stage["success"] == 0
    assert outcome.errors[-1]["item"] == "b1_panel"
    assert panel_file.read_bytes() == previous_panel
    assert metadata_file.read_bytes() == previous_metadata


def test_daily_update_keeps_raw_volume_amount_and_basic_values(tmp_path, monkeypatch) -> None:
    import app.data.maintenance_adapters as adapters

    from app.data.maintenance import MaintenanceRequest, run_maintenance

    class DailyUpdateProvider:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object]]] = []

        def query(self, api_name: str, **params: object) -> pd.DataFrame:
            self.calls.append((api_name, dict(params)))
            day = str(params.get("trade_date") or params.get("start_date") or "20260105")
            if api_name == "trade_cal":
                return pd.DataFrame([{"cal_date": "20260105", "is_open": 1}])
            if api_name == "daily":
                return pd.DataFrame([{"ts_code": "600519.SH", "trade_date": day, "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "vol": 37.0, "amount": 23.0}])
            if api_name == "adj_factor":
                return pd.DataFrame([{"ts_code": "600519.SH", "trade_date": day, "adj_factor": 2.5}])
            if api_name == "daily_basic":
                return pd.DataFrame([{
                    "ts_code": "600519.SH", "trade_date": day, "turnover_rate": 1.1,
                    "pe": 2.0, "pe_ttm": 3.0, "pb": 4.0, "ps": 5.0,
                    "total_share": 6.0, "float_share": 7.0, "total_mv": 1.234, "circ_mv": 2.345,
                }])
            if api_name == "index_daily":
                return pd.DataFrame([{"ts_code": "000001.SH", "trade_date": day, "close": 9.0, "open": 8.0, "high": 10.0, "low": 7.0, "vol": 61.0, "amount": 31.0}])
            if api_name == "fund_daily":
                return pd.DataFrame([{"ts_code": "510300.SH", "trade_date": day, "close": 4.0, "open": 3.0, "high": 5.0, "low": 2.0, "vol": 72.0, "amount": 41.0}])
            if api_name == "fund_adj":
                return pd.DataFrame([{"ts_code": "510300.SH", "trade_date": day, "adj_factor": 1.4}])
            raise AssertionError(f"unexpected API {api_name}")

    settings = _settings(tmp_path)
    store = MarketDataStore(settings.paths.data_dir)
    panel_checks = []
    monkeypatch.setattr(
        adapters,
        "b1_panel_is_current",
        lambda data_dir, *, adjust="qfq": panel_checks.append((data_dir, adjust)) or True,
    )
    monkeypatch.setattr(adapters, "build_b1_panel", lambda *_args, **_kwargs: pytest.fail("current panel must be reused"))
    for asset_type, code in [("stock", "600519.SH"), ("index", "000001.SH"), ("etf", "510300.SH")]:
        store.write_daily_bars(
            pd.DataFrame([{
                "ts_code": code, "trade_date": "20260102", "open": 1.0, "high": 1.0,
                "low": 1.0, "close": 1.0, "volume": 1.0, "amount": 1.0, "adj_factor": 1.0,
            }]),
            asset_type=asset_type,
            code=code,
            overwrite=True,
        )
    store.write_daily_basic(
        pd.DataFrame([{
            "ts_code": "600519.SH", "trade_date": "20260102", "turnover_rate": 1.0,
            "pe": 1.0, "pe_ttm": 1.0, "pb": 1.0, "ps": 1.0,
            "total_share": 1.0, "float_share": 1.0, "total_mv": 1.0, "circ_mv": 1.0,
        }]),
        code="600519.SH",
        overwrite=True,
    )
    amv_dir = store.base_dir / "series" / "amv"
    amv_dir.mkdir(parents=True)
    (amv_dir / "calendar.json").write_text(json.dumps(["2026-01-02"]), encoding="utf-8")
    np.save(amv_dir / "amv_partial.npy", np.asarray([100.0]))
    monkeypatch.setattr(
        adapters,
        "amv_sums",
        lambda _store: pd.Series([200.0, 300.0], index=pd.Index(["20260102", "20260105"])),
    )
    provider = DailyUpdateProvider()

    result = run_maintenance(
        settings,
        MaintenanceRequest(
            kind="daily",
            workflow="daily_update",
            options={"date": "20260105"},
        ),
        provider=provider,
        store=store,
    )

    stock_bars = pd.read_parquet(store.daily_bars_path("stock", "600519.SH")).set_index("trade_date")
    stock_basic = pd.read_parquet(store.daily_basic_path("600519.SH")).set_index("trade_date")
    index_bars = pd.read_parquet(store.daily_bars_path("index", "000001.SH")).set_index("trade_date")
    etf_bars = pd.read_parquet(store.daily_bars_path("etf", "510300.SH")).set_index("trade_date")
    assert [api for api, _params in provider.calls] == ["trade_cal", "daily", "adj_factor", "daily_basic", "index_daily", "fund_daily", "fund_adj"]
    assert stock_bars.loc["20260105", "volume"] == 37.0
    assert stock_bars.loc["20260105", "amount"] == 23.0
    assert stock_bars.loc["20260105", "adj_factor"] == 2.5
    assert "vol" not in stock_bars.columns
    assert stock_basic.loc["20260105", "total_mv"] == 1.234
    assert stock_basic.loc["20260105", "circ_mv"] == 2.345
    assert index_bars.loc["20260105", "volume"] == 61.0
    assert index_bars.loc["20260105", "amount"] == 31.0
    assert etf_bars.loc["20260105", "volume"] == 72.0
    assert etf_bars.loc["20260105", "amount"] == 41.0
    assert etf_bars.loc["20260105", "adj_factor"] == 1.4
    assert result.status == "success"
    assert result.legacy_payload["amv"]["status"] == "appended"
    panel_stage = next(stage for stage in result.stages if stage["name"] == "b1_panel")
    assert panel_checks == [(store.base_dir, "qfq")]
    assert panel_stage["skipped"] == 1
