from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd


DEFAULT_STOCK_BASIC_FIELDS = ",".join(
    [
        "ts_code",
        "symbol",
        "name",
        "area",
        "industry",
        "market",
        "exchange",
        "list_status",
        "list_date",
        "delist_date",
        "is_hs",
    ]
)

DEFAULT_DAILY_FIELDS = ",".join(
    [
        "ts_code",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "change",
        "pct_chg",
        "vol",
        "amount",
    ]
)

DEFAULT_SECTOR_DAILY_FIELDS = ",".join(
    [
        "ts_code",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "change",
        "pct_change",
        "vol",
        "amount",
    ]
)

DEFAULT_DAILY_BASIC_FIELDS = ",".join(
    [
        "ts_code",
        "trade_date",
        "turnover_rate",
        "turnover_rate_f",
        "volume_ratio",
        "pe",
        "pe_ttm",
        "pb",
        "ps",
        "ps_ttm",
        "dv_ratio",
        "dv_ttm",
        "total_share",
        "float_share",
        "free_share",
        "total_mv",
        "circ_mv",
    ]
)


@dataclass
class TushareProvider:
    token: str
    client: Any | None = None
    _client_cache: Any | None = field(default=None, init=False, repr=False)

    def _client(self) -> Any:
        if self.client is not None:
            return self.client

        if not self.token or self.token == "replace-with-your-token":
            msg = "Tushare token is not configured."
            raise ValueError(msg)

        if self._client_cache is None:
            import tushare as ts

            self._client_cache = ts.pro_api(self.token)

        return self._client_cache

    def fetch_trade_calendar(
        self,
        *,
        exchange: str = "SSE",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pd.DataFrame:
        params = {"exchange": exchange}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date

        return self._client().trade_cal(**params)

    def fetch_stock_basic(
        self,
        *,
        exchange: str = "",
        list_status: str = "L",
        fields: str = DEFAULT_STOCK_BASIC_FIELDS,
    ) -> pd.DataFrame:
        return self._client().stock_basic(
            exchange=exchange,
            list_status=list_status,
            fields=fields,
        )

    def fetch_stock_daily(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        fields: str = DEFAULT_DAILY_FIELDS,
    ) -> pd.DataFrame:
        return self._client().daily(
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            fields=fields,
        )

    def fetch_daily_by_trade_date(
        self,
        *,
        trade_date: str,
        fields: str = DEFAULT_DAILY_FIELDS,
    ) -> pd.DataFrame:
        return self._client().daily(
            trade_date=trade_date,
            fields=fields,
        )

    def fetch_stock_daily_basic(
        self,
        *,
        ts_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        fields: str = DEFAULT_DAILY_BASIC_FIELDS,
    ) -> pd.DataFrame:
        return self._client().daily_basic(
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            fields=fields,
        )

    def fetch_daily_basic_by_trade_date(
        self,
        *,
        trade_date: str,
        fields: str = DEFAULT_DAILY_BASIC_FIELDS,
    ) -> pd.DataFrame:
        return self._client().daily_basic(
            trade_date=trade_date,
            fields=fields,
        )

    def fetch_index_daily(
        self,
        *,
        index_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        fields: str = DEFAULT_DAILY_FIELDS,
    ) -> pd.DataFrame:
        return self._client().index_daily(
            ts_code=index_code,
            start_date=start_date,
            end_date=end_date,
            fields=fields,
        )

    def fetch_sector_daily(
        self,
        *,
        sector_code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        fields: str = DEFAULT_SECTOR_DAILY_FIELDS,
    ) -> pd.DataFrame:
        return self._client().sw_daily(
            ts_code=sector_code,
            start_date=start_date,
            end_date=end_date,
            fields=fields,
        )
