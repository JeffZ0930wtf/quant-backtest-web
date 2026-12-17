"""Independent valuation screen for entries. PE/PB never generate exit orders."""

from datetime import datetime
from math import isfinite

from strategies.blocks._settings import Controls


VALUATION = Controls(
    defaults={"valuation_mode": "off", "valuation_index": "000300.SH", "pe_metric": "pe_ttm",
              "pe_max": 30.0, "pb_max": 3.0, "valuation_max_age": 10},
    fields={
        "valuation_mode": {"label": "估值准入", "type": "select", "options": [
            {"value": k, "label": v} for k, v in (("off", "关闭"), ("pe", "PE"), ("pb", "PB"), ("both", "PE 与 PB"))],
            "description": "仅约束新仓和信号补仓。估值按前一日及更早的公开记录判断，不触发清仓。"},
        "valuation_index": {"label": "估值基准", "type": "select", "catalog": "valuation",
                            "options": [{"value": "000300.SH", "label": "沪深300"}]},
        "pe_metric": {"label": "市盈率口径", "type": "select", "options": [
            {"value": "pe_ttm", "label": "滚动 PE（TTM）"}, {"value": "pe", "label": "静态 PE"}]},
        "pe_max": {"label": "PE 上限", "type": "number", "min": 0.01, "step": 0.01},
        "pb_max": {"label": "PB 上限", "type": "number", "min": 0.01, "step": 0.01},
        "valuation_max_age": {"label": "估值有效期", "unit": "自然日", "type": "integer", "min": 1,
                              "description": "缺失、非正或超过有效期时暂停准入。"},
    },
    visible_when={
        "valuation_index": {"valuation_mode": ["pe", "pb", "both"]},
        "pe_metric": {"valuation_mode": ["pe", "both"]}, "pe_max": {"valuation_mode": ["pe", "both"]},
        "pb_max": {"valuation_mode": ["pb", "both"]},
        "valuation_max_age": {"valuation_mode": ["pe", "pb", "both"]},
    },
)


class ValuationGate:
    def __init__(self, params):
        mode = params["valuation_mode"]
        if mode not in ("off", "pe", "pb", "both") or params["pe_metric"] not in ("pe", "pe_ttm"):
            raise ValueError("估值准入方式或 PE 口径不正确")
        self.indices = () if mode == "off" else (params["valuation_index"],)
        self.max_age = int(params["valuation_max_age"])
        self.limits = {}
        if mode in ("pe", "both"):
            self.limits[params["pe_metric"]] = float(params["pe_max"])
        if mode in ("pb", "both"):
            self.limits["pb"] = float(params["pb_max"])
        if self.max_age < 1 or any(not isfinite(n) or n <= 0 for n in self.limits.values()):
            raise ValueError("估值上限和有效期须大于零")

    def allows(self, ctx):
        if not self.indices:
            return True
        row = ctx.valuation(self.indices[0])
        if row is None:
            return False
        age = (datetime.strptime(ctx.trade_date, "%Y%m%d") - datetime.strptime(row.trade_date, "%Y%m%d")).days
        return 0 < age <= self.max_age and all(
            0 < (getattr(row, name) or 0) <= limit for name, limit in self.limits.items()
        )
