from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow.parquet as pq

from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AdjustMode, AssetType


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _apply_adjustment(
    data: pd.DataFrame,
    adjust_mode: AdjustMode,
    *,
    requested_fields: list[str] | None = None,
) -> pd.DataFrame:
    if "close" not in data.columns:
        return data

    result = data.copy()
    raw_close = result["close"].astype(float)
    if "adj_factor" in result.columns:
        factor = result["adj_factor"].astype(float).ffill().bfill()
    else:
        factor = pd.Series(1.0, index=result.index)
    factor = factor.fillna(1.0)

    anchor = 1.0
    if adjust_mode is AdjustMode.QFQ and not factor.empty:
        last_factor = float(factor.iloc[-1])
        anchor = last_factor if math.isfinite(last_factor) and last_factor != 0 else 1.0

    for column in ("open", "high", "low", "close"):
        if column in result.columns:
            result[column] = result[column].astype(float) * factor / anchor
    result["raw_close"] = raw_close

    if requested_fields is not None:
        keep = set(requested_fields) | {"raw_close", "close"}
        result = result[[column for column in result.columns if column in keep]]

    return result


@dataclass(frozen=True)
class DuckDBMarketData:
    store: MarketDataStore

    def stock_basic(self, *, fields: list[str] | None = None) -> pd.DataFrame:
        return self._select_from_parquet(self.store.stock_basic_path, fields=fields)

    def trade_calendar(
        self,
        *,
        exchange: str = "SSE",
        start_date: str | None = None,
        end_date: str | None = None,
        fields: list[str] | None = None,
    ) -> pd.DataFrame:
        filters: list[tuple[str, str, str]] = []
        if start_date:
            filters.append(("cal_date", ">=", start_date))
        if end_date:
            filters.append(("cal_date", "<=", end_date))

        return self._select_from_parquet(
            self.store.trade_calendar_path(exchange),
            fields=fields,
            filters=filters,
            order_by="cal_date",
        )

    def history(
        self,
        *,
        asset_type: AssetType | str,
        code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        fields: list[str] | None = None,
        projection_fields: list[str] | None = None,
        adjust: AdjustMode | str = AdjustMode.NONE,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> pd.DataFrame:
        if fields is not None and projection_fields is not None:
            raise ValueError("fields and projection_fields cannot be combined")
        adjust_mode = AdjustMode(adjust)
        filters: list[tuple[str, str, str]] = []
        if start_date:
            filters.append(("trade_date", ">=", start_date))
        if end_date:
            filters.append(("trade_date", "<=", end_date))

        path = self.store.daily_bars_path(asset_type, code)
        if adjust_mode is AdjustMode.NONE or not path.exists():
            return self._select_from_parquet(
                path,
                fields=fields,
                projection_fields=projection_fields,
                filters=filters,
                order_by="trade_date",
                connection=connection,
            )

        schema = pq.read_schema(path)
        available_fields = set(schema.names)
        if projection_fields is None:
            requested_fields = list(fields) if fields else list(schema.names)
        else:
            requested_fields = [field for field in projection_fields if field in available_fields]
        unknown_fields = [field for field in requested_fields if field not in available_fields]
        if unknown_fields:
            msg = f"Unknown parquet fields: {', '.join(unknown_fields)}"
            raise ValueError(msg)

        selected_fields = list(requested_fields)
        for extra_field in ("close", "adj_factor"):
            if extra_field in available_fields and extra_field not in selected_fields:
                selected_fields.append(extra_field)

        data = self._select_from_parquet(
            path,
            fields=selected_fields,
            filters=filters,
            order_by="trade_date",
            connection=connection,
        )
        requested = projection_fields if projection_fields is not None else fields
        return _apply_adjustment(data, adjust_mode, requested_fields=requested)

    def daily_basic(
        self,
        *,
        code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        fields: list[str] | None = None,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> pd.DataFrame:
        filters: list[tuple[str, str, str]] = []
        if start_date:
            filters.append(("trade_date", ">=", start_date))
        if end_date:
            filters.append(("trade_date", "<=", end_date))

        return self._select_from_parquet(
            self.store.daily_basic_path(code),
            fields=fields,
            filters=filters,
            order_by="trade_date",
            connection=connection,
        )

    def _select_from_parquet(
        self,
        path: Path,
        *,
        fields: list[str] | None = None,
        projection_fields: list[str] | None = None,
        filters: list[tuple[str, str, str]] | None = None,
        order_by: str | None = None,
        connection: duckdb.DuckDBPyConnection | None = None,
    ) -> pd.DataFrame:
        if not path.exists():
            return pd.DataFrame()

        schema = pq.read_schema(path)
        available_fields = set(schema.names)
        if fields is not None and projection_fields is not None:
            raise ValueError("fields and projection_fields cannot be combined")
        if projection_fields is not None:
            selected_fields = [field for field in projection_fields if field in available_fields]
        else:
            selected_fields = fields or schema.names
            unknown_fields = [field for field in selected_fields if field not in available_fields]
            if unknown_fields:
                msg = f"Unknown parquet fields: {', '.join(unknown_fields)}"
                raise ValueError(msg)

        select_clause = ", ".join(_quote_identifier(field) for field in selected_fields)
        sql = f"SELECT {select_clause} FROM read_parquet(?)"
        params: list[str] = [path.as_posix()]

        if filters:
            clauses = []
            for field, operator, value in filters:
                if field not in available_fields:
                    msg = f"Unknown parquet filter field: {field}"
                    raise ValueError(msg)
                clauses.append(f"{_quote_identifier(field)} {operator} ?")
                params.append(value)
            sql += " WHERE " + " AND ".join(clauses)

        if order_by:
            if order_by not in available_fields:
                msg = f"Unknown parquet order field: {order_by}"
                raise ValueError(msg)
            sql += f" ORDER BY {_quote_identifier(order_by)}"

        if connection is not None:
            return connection.execute(sql, params).df()
        with duckdb.connect(":memory:") as connection:
            return connection.execute(sql, params).df()
