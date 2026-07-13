from __future__ import annotations

import pandas as pd

from app.data.normalize import normalize_daily_bars, normalize_daily_basic, normalize_stock_basic


def test_normalize_daily_bars_converts_volume_amount_and_trade_date() -> None:
    data = normalize_daily_bars(
        pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": 20260102,
                    "close": 10.5,
                    "vol": 1.5,
                    "amount": 2.0,
                }
            ]
        )
    )

    assert data.to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "close": 10.5,
            "volume": 15000.0,
            "amount": 2000.0,
        }
    ]


def test_normalize_daily_basic_converts_units_and_preserves_close() -> None:
    data = normalize_daily_basic(
        pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": 20260102,
                    "close": 10.5,
                    "total_mv": 1.5,
                    "circ_mv": 1.0,
                    "total_share": 2.0,
                    "float_share": 1.2,
                    "free_share": 1.0,
                }
            ]
        )
    )

    assert data.to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260102",
            "close": 10.5,
            "total_mv": 15000.0,
            "circ_mv": 10000.0,
            "total_share": 20000.0,
            "float_share": 12000.0,
            "free_share": 10000.0,
        }
    ]


def test_normalize_stock_basic_converts_date_fields_to_text() -> None:
    data = normalize_stock_basic(
        pd.DataFrame(
            [
                {
                    "ts_code": "000001.SZ",
                    "list_date": 19910403,
                    "delist_date": None,
                }
            ]
        )
    )

    assert data.to_dict("records") == [
        {
            "ts_code": "000001.SZ",
            "list_date": "19910403",
            "delist_date": None,
        }
    ]
