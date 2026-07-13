from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from app.data.storage.parquet_store import MarketDataStore


@dataclass
class TradingCalendarService:
    store: MarketDataStore
    exchange: str = "SSE"
    _calendar_cache: pd.DataFrame | None = field(default=None, init=False, repr=False)

    def is_trade_date(self, date: str) -> bool:
        calendar = self._open_dates()
        return date in set(calendar["cal_date"])

    def previous_trade_date(self, date: str) -> str:
        dates = [item for item in self.trade_dates(end_date=date) if item < date]
        if not dates:
            msg = f"no previous trade date before {date}"
            raise ValueError(msg)
        return dates[-1]

    def trade_dates(self, start_date: str | None = None, end_date: str | None = None) -> list[str]:
        calendar = self._open_dates()
        if start_date:
            calendar = calendar[calendar["cal_date"] >= start_date]
        if end_date:
            calendar = calendar[calendar["cal_date"] <= end_date]
        return calendar["cal_date"].tolist()

    def lookback_trade_date(self, date: str, bars: int) -> str:
        if bars < 1:
            msg = "bars must be >= 1"
            raise ValueError(msg)
        dates = self.trade_dates(end_date=date)
        if len(dates) <= bars:
            msg = f"not enough trade dates before {date}"
            raise ValueError(msg)
        return dates[-bars - 1]

    def latest_trade_date(self, on_or_before: str | None = None) -> str:
        dates = self.trade_dates(end_date=on_or_before)
        if not dates:
            msg = "no trade dates available"
            raise ValueError(msg)
        return dates[-1]

    def count_trade_days(self, start_date: str, end_date: str) -> int:
        return len(self.trade_dates(start_date=start_date, end_date=end_date))

    def _open_dates(self) -> pd.DataFrame:
        calendar = self._calendar()
        return calendar[calendar["is_open"] == 1].reset_index(drop=True)

    def _calendar(self) -> pd.DataFrame:
        if self._calendar_cache is None:
            path = self.store.trade_calendar_path(self.exchange)
            if not path.exists():
                msg = f"trade calendar is missing: {self.exchange}"
                raise ValueError(msg)
            calendar = pd.read_parquet(path)
            calendar["cal_date"] = calendar["cal_date"].astype(str)
            calendar = calendar.sort_values("cal_date").reset_index(drop=True)
            self._calendar_cache = calendar
        return self._calendar_cache
