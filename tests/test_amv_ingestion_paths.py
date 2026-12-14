from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_build_warehouse():
    script = PROJECT_ROOT / "scripts" / "ingestion" / "build_warehouse.py"
    spec = importlib.util.spec_from_file_location("qbw_test_build_warehouse_paths", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_warehouse_uses_the_same_data_roots_for_local_fallbacks(tmp_path: Path) -> None:
    module = _load_build_warehouse()
    data_dir = tmp_path / "configured-data"
    seen_reference_dirs: list[Path] = []

    def resolve_local(_client, _target, _start, _end, *, local_data_dir):
        seen_reference_dirs.append(local_data_dir)
        return None, "missing"

    with patch.object(module, "MarketDataStore", return_value=object()), patch.object(
        module, "resolve_token", return_value=None
    ), patch.object(module, "write_trade_calendar", return_value=0), patch.object(
        module, "write_stock_basic", return_value=0
    ), patch.object(module, "log_fund_basic"), patch.object(
        module, "write_daily_basic", return_value=0
    ), patch.object(module, "resolve_bars", side_effect=resolve_local):
        assert module.main(["--data-dir", str(data_dir)]) == 1

    assert seen_reference_dirs
    assert set(seen_reference_dirs) == {data_dir / "reference" / "amv"}


def test_offline_trade_calendar_seed_uses_the_amv_paired_calendar_without_changing_labels(
    tmp_path: Path,
) -> None:
    module = _load_build_warehouse()
    calendar_path = tmp_path / "data" / "series" / "amv" / "calendar.json"
    calendar_path.parent.mkdir(parents=True)
    calendar_path.write_text('["2026-01-02", "2026-01-05"]', encoding="utf-8")
    captured: list[pd.DataFrame] = []

    class Store:
        def write_trade_calendar(self, frame: pd.DataFrame, *, exchange: str) -> None:
            assert exchange == "SSE"
            captured.append(frame.copy())

    rows = module.write_trade_calendar(
        None,
        Store(),
        "20260101",
        "20260131",
        amv_calendar_path=calendar_path,
    )

    assert rows == 2
    assert captured[0]["cal_date"].tolist() == ["20260102", "20260105"]
    assert captured[0]["is_open"].tolist() == [1, 1]
    assert captured[0]["pretrade_date"].iloc[0] is None or pd.isna(captured[0]["pretrade_date"].iloc[0])
    assert captured[0]["pretrade_date"].iloc[1] == "20260102"


def test_build_warehouse_prefers_live_trade_calendar_to_amv_seed(tmp_path: Path) -> None:
    module = _load_build_warehouse()
    calendar_path = tmp_path / "data" / "series" / "amv" / "calendar.json"
    calendar_path.parent.mkdir(parents=True)
    calendar_path.write_text('["2026-01-02"]', encoding="utf-8")
    captured: list[pd.DataFrame] = []

    class Store:
        def write_trade_calendar(self, frame: pd.DataFrame, *, exchange: str) -> None:
            assert exchange == "SSE"
            captured.append(frame.copy())

    class Provider:
        def query(self, *_args, **_kwargs) -> pd.DataFrame:
            return pd.DataFrame(
                [{"cal_date": "20260105", "is_open": 1, "exchange": "SSE", "pretrade_date": "20260102"}]
            )

    rows = module.write_trade_calendar(
        Provider(),
        Store(),
        "20260101",
        "20260131",
        amv_calendar_path=calendar_path,
    )

    assert rows == 1
    assert captured[0]["cal_date"].tolist() == ["20260105"]
