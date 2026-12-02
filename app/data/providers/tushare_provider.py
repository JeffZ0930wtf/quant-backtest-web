from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

NOT_CONFIGURED_MSG = (
    "Tushare token 未配置：请在页面「设置 → 数据源」填写，或设置环境变量 TUSHARE_TOKEN。"
)

TUSHARE_ENDPOINT = "http://api.tushare.pro"


class HttpTushareClient:
    """tushare 官方 SDK 的极简替代：直接 POST api.tushare.pro。

    本机没有装 ``tushare`` 包（也不允许临时装包），这里只实现 provider 用到的
    「任意 api_name + 关键字参数 → DataFrame」这一条路径。
    """

    def __init__(self, token: str, endpoint: str = TUSHARE_ENDPOINT) -> None:
        self.token = token
        self.endpoint = endpoint

    def query(self, api_name: str, **params: object) -> pd.DataFrame:
        clean = {key: value for key, value in params.items() if value is not None}
        fields = clean.pop("fields", None)
        payload: dict[str, object] = {"api_name": api_name, "token": self.token, "params": clean}
        if fields:
            payload["fields"] = fields if isinstance(fields, str) else ",".join(fields)
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint, data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - 固定地址
                reply = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ValueError(f"tushare {api_name} 网络失败：{exc}") from exc
        if reply.get("code") != 0:
            raise ValueError(f"tushare {api_name} 失败：{reply.get('msg')}")
        block = reply.get("data") or {}
        return pd.DataFrame(block.get("items") or [], columns=block.get("fields") or [])

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)

        def call(**kwargs: object) -> pd.DataFrame:
            return self.query(name, **kwargs)

        return call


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

        token = (self.token or "").strip()
        if token == "replace-with-your-token":
            # 配置文件里的占位符按「没配」处理，避免拿假 token 去请求
            raise ValueError(NOT_CONFIGURED_MSG)
        if not token:
            # 兜底：环境变量 / config/secrets.json / ../amv_bt/.ts_token
            from app.core.secrets import resolve_tushare_token

            token, _ = resolve_tushare_token()
        if not token:
            raise ValueError(NOT_CONFIGURED_MSG)

        if self._client_cache is None:
            self._client_cache = HttpTushareClient(token)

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
