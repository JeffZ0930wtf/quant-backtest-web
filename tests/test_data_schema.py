from __future__ import annotations

import pandas as pd
import pytest

from app.data.schema import validate_daily, validate_daily_basic, validate_stock_basic


def test_validate_daily_accepts_valid_canonical_data() -> None:
    data = pd.DataFrame(
        [
            {
                "ts_code": "000001.SZ",
                "trade_date": "20260102",
                "open": 10.0,
                "high": 11.0,
                "low": 9.8,
                "close": 10.5,
                "volume": 10000.0,
                "amount": 100000.0,
            }
        ]
    )

    assert validate_daily(data).equals(data)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("ts_code", None, "daily.ts_code must not be null"),
        ("trade_date", None, "daily.trade_date must not be null"),
        ("close", 0, "daily.close must be greater than 0"),
    ],
)
def test_validate_daily_rejects_invalid_required_values(field: str, value: object, message: str) -> None:
    data = pd.DataFrame(
        [
            {
                "ts_code": "000001.SZ",
                "trade_date": "20260102",
                "open": 10.0,
                "high": 11.0,
                "low": 9.8,
                "close": 10.5,
                "volume": 10000.0,
                "amount": 100000.0,
            }
        ]
    )
    data.loc[0, field] = value

    with pytest.raises(ValueError, match=message):
        validate_daily(data)


def test_validate_daily_basic_rejects_negative_market_value() -> None:
    data = pd.DataFrame(
        [{"ts_code": "000001.SZ", "trade_date": "20260102", "total_mv": -1.0}]
    )

    with pytest.raises(ValueError, match="daily_basic.total_mv must be non-negative"):
        validate_daily_basic(data)


def test_validate_stock_basic_rejects_missing_ts_code() -> None:
    data = pd.DataFrame([{"name": "平安银行"}])

    with pytest.raises(ValueError, match="stock_basic must include ts_code"):
        validate_stock_basic(data)
