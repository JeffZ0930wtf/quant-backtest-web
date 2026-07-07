from __future__ import annotations

import math

import pandas as pd

from app.factors.engine import FactorEngine
from app.factors.models import FactorRequest
from app.market.scope import AssetRef, AssetType


def test_factor_engine_outputs_base_fields_with_normalized_units() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[],
        market_data={asset.key: _bars([10, 11, 12], amounts=[1, 2, 3], vols=[100, 200, 300])},
    )

    fields = result.rows[0].fields
    assert fields["close"] == 12.0
    assert fields["volume"] == 30000.0
    assert fields["amount"] == 3000.0
    assert fields["trade_date"] == "20260703"


def test_factor_engine_calculates_return_and_average_amount() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[
            FactorRequest(id="return_pct", kind="window", params={"window": 2}, alias="ret2"),
            FactorRequest(id="avg_amount", kind="window", params={"window": 2}, alias="avg_amount2"),
        ],
        market_data={asset.key: _bars([10, 11, 12], amounts=[1, 2, 3], vols=[100, 200, 300])},
    )

    fields = result.rows[0].fields
    assert fields["ret2"] == 0.2
    assert fields["avg_amount2"] == 2500.0


def test_factor_engine_converts_nan_to_none() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[],
        market_data={asset.key: _bars([10, 11, math.nan], amounts=[1, 2, 3], vols=[100, 200, 300])},
    )

    assert result.rows[0].fields["close"] is None


def test_factor_engine_reads_daily_basic_factors() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[
            FactorRequest(id="total_mv", kind="static", alias="mv"),
            FactorRequest(id="circ_mv", kind="static"),
        ],
        market_data={asset.key: _bars([10, 11, 12], amounts=[1, 2, 3], vols=[100, 200, 300])},
        daily_basic_data={asset.key: {"total_mv": 15000.0, "circ_mv": 10000.0}},
    )

    fields = result.rows[0].fields
    assert fields["mv"] == 15000.0
    assert fields["circ_mv"] == 10000.0
    assert result.warnings == []


def test_factor_engine_outputs_none_when_daily_basic_factor_is_missing() -> None:
    asset = AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")

    result = FactorEngine().calculate(
        trade_date="20260703",
        assets=[asset],
        factor_requests=[FactorRequest(id="total_mv", kind="static")],
        market_data={asset.key: _bars([10, 11, 12], amounts=[1, 2, 3], vols=[100, 200, 300])},
        daily_basic_data={},
    )

    assert result.rows[0].fields["total_mv"] is None
    assert result.warnings == ["No daily basic data on 20260703 for asset: stock:000001.SZ"]


def _bars(closes: list[float], *, amounts: list[float], vols: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "trade_date": f"2026070{index}",
                "open": close,
                "high": close,
                "low": close,
                "close": close,
                "amount": amount,
                "vol": vol,
            }
            for index, (close, amount, vol) in enumerate(zip(closes, amounts, vols), start=1)
        ]
    )
