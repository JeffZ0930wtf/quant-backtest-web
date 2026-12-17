"""Daily stock master, ST intervals and publication consistency."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from app.data import reference_sync
from app.data.reference_sync import CatalogWriter
from app.data.stock_facts import collect_stock_facts
from app.data.storage.duckdb_market_data import DuckDBMarketData
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import MarketScope
from app.market.strategy_inputs import _prepare_st_status
from app.universe.models import UniverseDefinition
from app.universe.pit import PitUniverse
from app.universe.service import UniverseService


A, B, C = "000001.SZ", "600001.SH", "600002.SH"
TODAY = "20261216"


def _stocks():
    return pd.DataFrame([
        (A, "*ST甲", "20200101", None, "L"),
        (B, "乙", "20180101", "20261214", "D"),
        (C, "丙", "20261211", None, "L"),
    ], columns=["ts_code", "name", "list_date", "delist_date", "list_status"])


def _names():
    return pd.DataFrame([
        (A, "甲", "20200101", "20261214", "20200101"),
        (A, "*ST甲", "20261215", None, "20261212"),
        (B, "乙", "20180101", None, "20180101"),
        (C, "ST丙", "20261211", "20261214", "20261211"),
        (C, "丙", "20261215", None, "20261214"),
    ], columns=["ts_code", "name", "start_date", "end_date", "ann_date"])


def _query(stocks, names):
    def query(api, **kw):
        if api == "stock_basic":
            return stocks.loc[stocks.list_status == kw["list_status"]]
        assert api == "namechange"
        if "ts_code" in kw:
            return names.loc[names.ts_code == kw["ts_code"]]
        return names.loc[names.ann_date.between(kw["start_date"], kw["end_date"])]
    return query


def _collect(root):
    return collect_stock_facts(root, _query(_stocks(), _names()), TODAY)


def _publish(root, facts):
    writer = CatalogWriter(root)
    writer.add("all:stock", "股票", reference_sync._intervals(facts[0], "stock", "list_date", "delist_date"),
               "按上市退市区间", TODAY)
    writer.publish(facts)


def test_latest_stock_and_st_across_pit_market_and_backtest(tmp_path):
    store = MarketDataStore(tmp_path)
    store.write_stock_basic(_stocks().iloc[:1])
    facts = _collect(tmp_path)
    _publish(tmp_path, facts)
    assert facts[2]["active_st"] == 1 and facts[2]["delisted"] == 1
    assert len(DuckDBMarketData(store).stock_basic()) == 3
    assert len(pd.read_parquet(store.stock_basic_path)) == 1
    pit = PitUniverse.from_dir(tmp_path)
    assert pit.is_listed(B, "20261213") and not pit.is_listed(B, "20261214")
    assert not pit.is_listed(C, "20261210") and pit.is_listed(C, "20261211")
    assert pit.is_st(A, TODAY) and not pit.is_st(A, "20261214")
    assert pit.is_st(C, "20261214") and not pit.is_st(C, "20261215")
    result = UniverseService(DuckDBMarketData(store)).resolve(
        UniverseDefinition(type="all_a", local_data_only=False), trade_date=TODAY)
    assert [a.code for a in result.assets] == [C]
    bars = {"stock:" + code: pd.DataFrame({"trade_date": ["20261214", "20261215", TODAY]})
            for code in [A, C]}
    statuses = _prepare_st_status(bars, MarketScope(assets=result.assets), tmp_path, [])
    for code in [A, C]:
        rows = statuses[statuses.code == code]
        for day in bars["stock:" + code].trade_date:
            visible = rows[rows.trade_date <= day]
            assert (not visible.empty and bool(visible.iloc[-1].is_st)) == pit.is_st(code, day)


def test_no_announcement_date_is_recovered_by_code_and_repeating_is_safe(tmp_path):
    names = _names()
    names.loc[names.ts_code == C, "ann_date"] = None
    for _ in range(2):
        facts = collect_stock_facts(tmp_path, _query(_stocks(), names), TODAY)
        _publish(tmp_path, facts)
        assert len(facts[1]) == 5
    assert facts[2]["new_codes"] == 0


@pytest.mark.parametrize("issue", ["lost_stock", "duplicate", "no_dates", "no_names", "st_mismatch", "lost_history"])
def test_incomplete_provider_data_does_not_destroy_the_previous_tables(tmp_path, issue):
    _publish(tmp_path, _collect(tmp_path))
    original = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    stocks, names = _stocks(), _names()
    if issue == "lost_stock":
        stocks = stocks[stocks.ts_code != C]
    if issue == "duplicate":
        stocks = pd.concat([stocks, stocks.iloc[:1]])
    if issue == "no_dates":
        stocks.loc[stocks.ts_code == B, "delist_date"] = None
    if issue == "no_names":
        names = names.iloc[:0]
    if issue == "st_mismatch":
        stocks.loc[stocks.ts_code == A, "name"] = "甲"
    if issue == "lost_history":
        names = names.iloc[1:]
    with pytest.raises(ValueError):
        collect_stock_facts(tmp_path, _query(stocks, names), TODAY)
    assert all(path.read_bytes() == body for path, body in original.items())


def test_publish_failure_restores_stock_and_names(tmp_path, monkeypatch):
    _publish(tmp_path, _collect(tmp_path))
    prior = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    save = reference_sync._save

    def fail_manifest(path: Path, content):
        if path.name == "catalog.json":
            raise OSError("disk full")
        save(path, content)

    monkeypatch.setattr(reference_sync, "_save", fail_manifest)
    stocks, names, report = _collect(tmp_path)
    stocks.loc[stocks.ts_code == A, "name"] = "*ST甲新"
    names.loc[names.name == "*ST甲", "name"] = "*ST甲新"
    with pytest.raises(OSError):
        _publish(tmp_path, (stocks, names, report))
    assert all(path.read_bytes() == content for path, content in prior.items())


def test_explicit_bse_member_is_a_stock_without_changing_bare_code_inference():
    from app.market.scope import AssetRef

    assert AssetRef.parse("stock:920113.BJ").code == "920113.BJ"
    assert AssetRef.parse("stock:430047.BJ").code == "430047.BJ"
    for key in ("stock:002074.BJ", "etf:920113.BJ"):
        with pytest.raises(ValueError):
            AssetRef.parse(key)


@pytest.mark.parametrize("fail", [False, True])
def test_daily_job_checks_stock_data_even_with_no_new_bar_dates(tmp_path, monkeypatch, fail):
    from app.core.config import PathSettings, Settings
    from app.data import maintenance_adapters as adapters
    from app.data.maintenance import MaintenanceRequest, validate_maintenance_request

    folder = tmp_path / "data"
    settings = Settings(paths=PathSettings(data_dir=folder, result_dir=tmp_path / "results"))
    settings.paths.result_dir.mkdir()
    _publish(folder, _collect(folder))
    monkeypatch.setattr(adapters, "_missing_days", lambda *_: [])
    monkeypatch.setattr(adapters, "_refresh_b1_panel", lambda *_: (None, [], []))
    monkeypatch.setattr(adapters, "_update_amv", lambda *_: {"status": "up-to-date"})
    calls = []

    def refresh(data_dir, query, today):
        calls.append(today)
        if fail:
            raise ValueError("partial history")
        _publish(data_dir, _collect(data_dir))
        return 1

    monkeypatch.setattr(reference_sync, "sync_references", refresh)
    request = validate_maintenance_request(MaintenanceRequest(kind="daily", workflow="daily_update", options={}))
    result = adapters._daily_update(settings, request, object(), MarketDataStore(folder), lambda *_: None)
    assert len(calls) == 1
    stage = next(s for s in result.stages if s["name"] == "references")
    assert stage["failed"] == int(fail)
    if fail:
        assert result.errors
        assert result.legacy_payload["references"]["status"] == "failed"
    else:
        assert not result.errors
        assert result.legacy_payload["references"]["stock_facts"]["active_st"] == 1
        assert "universe/namechange.parquet" in result.outputs
