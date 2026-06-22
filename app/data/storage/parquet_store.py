from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from app.market.scope import AssetType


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

    def daily_bars_path(self, asset_type: AssetType | str, code: str) -> Path:
        asset_type_value = asset_type.value if isinstance(asset_type, AssetType) else asset_type
        return self.base_dir / asset_type_value / "daily" / f"code={code}" / "data.parquet"

    def write_stock_basic(self, data: pd.DataFrame) -> Path:
        return self._write(data, self.stock_basic_path)

    def write_trade_calendar(self, data: pd.DataFrame, *, exchange: str = "SSE") -> Path:
        return self._write(data, self.trade_calendar_path(exchange))

    def write_daily_bars(
        self,
        data: pd.DataFrame,
        *,
        asset_type: AssetType | str,
        code: str,
    ) -> Path:
        return self._write(data, self.daily_bars_path(asset_type, code))

    def has_stock_basic(self) -> bool:
        return self.stock_basic_path.exists()

    def has_trade_calendar(self, exchange: str = "SSE") -> bool:
        return self.trade_calendar_path(exchange).exists()

    def has_daily_bars(self, asset_type: AssetType | str, code: str) -> bool:
        return self.daily_bars_path(asset_type, code).exists()

    def _write(self, data: pd.DataFrame, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        data.to_parquet(path, index=False)
        return path
