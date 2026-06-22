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
        "list_date",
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
