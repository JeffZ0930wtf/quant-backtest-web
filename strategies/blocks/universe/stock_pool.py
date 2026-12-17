"""标的池约束只作用于准入。历史名单从指定交易日生效，不回填过去。"""

from bisect import bisect_right
from datetime import datetime

from app.universe.board import classify, normalize_boards, strip_code
from strategies.blocks._settings import Controls


class StockDirection:
    def __init__(self, params):
        self.boards = normalize_boards([params["direction_board"]])
        pools = {}
        for item in str(params["direction_schedule"]).replace("；", ";").split(";"):
            if not item.strip():
                continue
            day, sep, codes = item.partition("=")
            day = day.strip().replace("-", "")
            if not sep or len(day) != 8 or not day.isdigit() or day in pools:
                raise ValueError("轮动名单按生效日期填写，如 20240102=600000.SH,000001.SZ")
            datetime.strptime(day, "%Y%m%d")
            pool = {strip_code(code) for code in codes.replace("，", ",").split(",") if code.strip()}
            if any(len(code) != 6 or not code.isdigit() for code in pool):
                raise ValueError("轮动名单需要六位股票代码，可带交易所后缀")
            pools[day] = pool
        self.pools = pools
        self.days = sorted(pools)

    def on_date(self, day):
        if not self.days:
            return None
        idx = bisect_right(self.days, str(day)) - 1
        return self.pools[self.days[idx]] if idx >= 0 else set()

    def allows(self, code, pool):
        return ((not self.boards or classify(code) in self.boards)
                and (pool is None or strip_code(code) in pool))


STOCK_POOL = Controls(
    defaults={
        "direction_board": "all",
        "direction_schedule": "",
    },
    fields={
        "direction_board": {"label": "市场板块", "type": "select", "options": [
            {"value": key, "label": label} for key, label in [
                ("all", "全部板块"), ("main", "主板"), ("chinext", "创业板"), ("star", "科创板"),
                ("bse", "北交所"), ("shuangchuang", "双创")]]},
        "direction_schedule": {"label": "按日期轮动的股票名单（可选）", "type": "text", "allow_empty": True,
            "description": "如 20240102=600000.SH,000001.SZ;20240603=300750.SZ。留空不限，首日之前禁买，出池不强平。"},
    },
)
