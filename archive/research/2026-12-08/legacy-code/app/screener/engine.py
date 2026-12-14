from __future__ import annotations

from collections.abc import Mapping
from typing import cast

import pandas as pd

from app.assets.normalization import normalize_stock_code
from app.factors.engine import FactorEngine
from app.factors.models import FactorRequest
from app.indicators.registry import get_indicator_definition
from app.market.scope import AssetRef
from app.screener.models import FieldValue, ScreenerCandidate, ScreenerRequest, ScreenerResponse
from app.screener.rules import apply_sort, evaluate_filters


class ScreenerEngine:
    def run(
        self,
        request: ScreenerRequest,
        market_data: dict[str, pd.DataFrame],
        daily_basic_data: dict[str, Mapping[str, FieldValue]] | None = None,
    ) -> ScreenerResponse:
        if request.universe.type != "manual":
            msg = "Universe type all_a is not supported in phase B"
            raise ValueError(msg)

        assets = [normalize_stock_code(code) for code in request.universe.codes]
        rows: list[dict[str, FieldValue | AssetRef]] = []
        factor_requests = self._factor_requests(request)
        factor_result = FactorEngine().calculate(
            trade_date=request.trade_date,
            assets=assets,
            factor_requests=factor_requests,
            market_data=market_data,
            daily_basic_data=daily_basic_data,
        )

        for factor_row in factor_result.rows:
            fields = factor_row.fields
            if evaluate_filters(fields, request.filters):
                rows.append({"asset": factor_row.asset, **fields})

        sorted_rows = apply_sort(cast(list[dict[str, FieldValue]], rows), request.sort)
        candidates = self._build_candidates(cast(list[dict[str, FieldValue | AssetRef]], sorted_rows), request.limit)

        return ScreenerResponse(
            trade_date=request.trade_date,
            universe_count=len(assets),
            candidate_count=len(candidates),
            results=candidates,
            warnings=factor_result.warnings,
        )

    @staticmethod
    def _factor_requests(request: ScreenerRequest) -> list[FactorRequest]:
        factors = list(request.factors)
        for indicator in request.indicators:
            get_indicator_definition(indicator.id)
            factors.append(FactorRequest(id=indicator.id, kind="indicator", params=indicator.params))
        return factors

    @staticmethod
    def _without_asset(row: dict[str, FieldValue | AssetRef]) -> dict[str, FieldValue]:
        return {key: value for key, value in row.items() if key != "asset"}

    @staticmethod
    def _build_candidates(
        rows: list[dict[str, FieldValue | AssetRef]],
        limit: int,
    ) -> list[ScreenerCandidate]:
        candidates: list[ScreenerCandidate] = []
        for index, row in enumerate(rows[:limit], start=1):
            asset = row["asset"]
            if not isinstance(asset, AssetRef):
                msg = "Screener row asset is invalid"
                raise ValueError(msg)
            candidates.append(
                ScreenerCandidate(
                    asset=asset,
                    rank=index,
                    fields=ScreenerEngine._without_asset(row),
                )
            )
        return candidates
