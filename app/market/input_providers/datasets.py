"""Projected observations for one run, with explicit financial publication times."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from app.backtest.data import EventTime, FeatureRequest, FinancialRequest, normalize_daily_date
from app.market.scope import MarketScope
from app.market.input_providers.warehouse import PinnedFile, read_batch


class Observations:
    """Cache only requested assets/columns. Every query applies its own visibility cutoff."""

    def __init__(self, paths: dict[str, Path], request: FeatureRequest | FinancialRequest, scope: MarketScope):
        self.request = request
        self.scope = scope
        self.financial = isinstance(request, FinancialRequest)
        keys = ("report_period", "available_date", "available_phase", "revision") if self.financial else ("trade_date",)
        if set(request.fields).intersection((*keys, "asset")):
            raise ValueError("identity and date fields are supplied automatically")
        self.columns = [*keys, *request.fields]
        self.files = {key: PinnedFile.pin(path) for key, path in paths.items() if path.is_file()}
        self.cache: dict[str, pd.DataFrame] = {}

    def _read(self, key: str) -> pd.DataFrame:
        pinned = self.files.get(key)
        if pinned is None:
            raise FileNotFoundError(f"missing declared {self.request.name} input for {key}")
        pinned.check()
        with pq.ParquetFile(pinned.path) as file:
            missing = set(self.columns) - set(file.schema_arrow.names)
            if missing:
                raise ValueError(f"{self.request.name} for {key} missing fields: {sorted(missing)}")
            rows = file.read(columns=self.columns, use_threads=False).to_pandas(use_threads=False)
        pinned.check()
        if self.financial:
            for name in ("report_period", "available_date"):
                rows[name] = rows[name].map(normalize_daily_date)
            if not rows["available_phase"].isin(["open", "close"]).all():
                raise ValueError("available_phase must be open or close")
            if not pd.api.types.is_integer_dtype(rows.revision) or rows.revision.isna().any():
                raise ValueError("revision must be an integer")
            if rows.duplicated(["report_period", "revision"]).any():
                raise ValueError(f"duplicate report revision for {key}")
            # Keep earlier releases, including those before the price warm-up.
            return rows.sort_values(["report_period", "revision"]).reset_index(drop=True)

        rows["trade_date"] = rows["trade_date"].map(normalize_daily_date)
        rows = rows.sort_values("trade_date").drop_duplicates("trade_date", keep="last")
        days = rows["trade_date"].to_numpy()
        first = max(0, bisect_left(days, self.scope.start_date) - self.request.lookback) if self.scope.start_date else 0
        last = bisect_right(days, self.scope.end_date) if self.scope.end_date else len(days)
        return rows.iloc[first:last].reset_index(drop=True)

    def prefetch(self, assets: list[str]) -> None:
        missing = [key for key in dict.fromkeys(assets) if key not in self.cache]
        self.cache.update(zip(missing, read_batch(missing, self._read)))

    def screen_rows(self, key: str) -> pd.DataFrame:
        """Internal date-keyed input to the existing cutoff-aware expression screener."""
        self.prefetch([key])
        return self.cache[key]

    def cross_section(self, keys: list[str], cutoff: str | None, event: EventTime) -> pd.DataFrame:
        records = []
        if cutoff is not None or (self.financial and event.phase in ("open", "intrabar")):
            self.prefetch(keys)
            for key in keys:
                if self.financial:
                    rows = self.history(key, cutoff, event)
                    if not rows.empty:
                        records.append([key, *rows.iloc[-1].tolist()])
                else:
                    rows = self.cache[key]
                    end = bisect_right(rows["trade_date"].to_numpy(), cutoff)
                    if end:
                        records.append([key, *(rows[c].iat[end - 1] for c in self.columns)])
        return pd.DataFrame(records, columns=["asset", *self.columns])

    def history(self, key: str, cutoff: str | None, event: EventTime) -> pd.DataFrame:
        if cutoff is None and not (self.financial and event.phase in ("open", "intrabar")):
            return pd.DataFrame(columns=self.columns)
        self.prefetch([key])
        rows = self.cache[key]
        if not self.financial:
            end = bisect_right(rows["trade_date"].to_numpy(), cutoff)
            return rows.iloc[max(0, end - self.request.lookback):end].copy().reset_index(drop=True)

        # Public at open can be seen before today's close. Weekend releases are
        # not joined to the asset calendar and survive weekends/suspensions.
        day = cutoff if event.phase == "start" else event.trade_date
        visible = rows.available_date < day
        today = rows.available_date == day
        if event.phase in ("open", "intrabar"):
            today &= rows.available_phase == "open"
        current = rows.loc[visible | today].drop_duplicates("report_period", keep="last")
        return current.tail(self.request.periods).copy().reset_index(drop=True)
