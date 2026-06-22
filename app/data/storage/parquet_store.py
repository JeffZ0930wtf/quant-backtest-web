from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass(frozen=True)
class MarketDataStore:
    base_dir: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_dir", Path(self.base_dir))

    @property
    def stock_basic_path(self) -> Path:
        return self.base_dir / "stock" / "basic" / "data.parquet"

    def trade_calendar_path(self, exchange: str = "SSE") -> Path:
        return self.base_dir / "stock" / "trade_cal" / f"exchange={exchange}" / "data.parquet"

    def write_stock_basic(self, data: pd.DataFrame) -> Path:
        return self._write(data, self.stock_basic_path)

    def write_trade_calendar(self, data: pd.DataFrame, *, exchange: str = "SSE") -> Path:
        return self._write(data, self.trade_calendar_path(exchange))

    def has_stock_basic(self) -> bool:
        return self.stock_basic_path.exists()

    def has_trade_calendar(self, exchange: str = "SSE") -> bool:
        return self.trade_calendar_path(exchange).exists()

    def _write(self, data: pd.DataFrame, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        data.to_parquet(path, index=False)
        return path
