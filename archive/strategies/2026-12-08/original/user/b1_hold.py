"""B1 选股轮动：按 B1 规则选股，等权买入，持有固定交易日数后卖出。

规则（与网页「选股」页的 B1选股 完全同一套实现）：
  1. 最新交易日成交量 <= 5 日均量（缩量）
  2. 知行短期趋势线（白线）在知行多空线（黄线）之上
  3. 收盘价在黄线之上
  4. 过去 20 个交易日「放量上涨、缩量下跌」（上涨日均量 / 下跌日均量 > min_score）

买入手数按 `1 / max_holdings` 等权（资金不足时引擎自动按整手向下取整），
持有满 `hold_days` 个交易日后卖出；有空位时每天补票。
"""

from app.strategy.api import Strategy


class B1Hold(Strategy):
    key = "b1_hold"
    label = "B1选股 · 持有20日"
    description = "每天按 B1选股 取放量强度最高的票等权买入，持有 20 个交易日后卖出"
    params = {
        "hold_days": 20,
        "max_holdings": 20,
        "screen_every": 1,
        "min_score": 1.0,
    }

    def on_start(self, ctx):
        self._sold_today = set()
        self._screen_count = 0
        self._entry_count = 0

    def on_bar(self, ctx):
        hold_days = max(1, self.param_int("hold_days", 20))
        cap = max(1, self.param_int("max_holdings", 20))
        every = max(1, self.param_int("screen_every", 1))
        min_score = self.param_float("min_score", 1.0)
        weight = 1.0 / cap

        self._sold_today = set()
        for asset in list(ctx.positions):
            if ctx.holding_days(asset) >= hold_days:
                ctx.sell(asset, fraction=1.0, reason=f"hold_{hold_days}d")
                self._sold_today.add(asset)

        free = cap - (len(ctx.positions) - len(self._sold_today))
        if free <= 0:
            return
        if self._screen_count % every != 0:
            self._screen_count += 1
            return
        self._screen_count += 1

        try:
            rows = ctx.screen(
                "",
                preset="b1",
                universe="local",
                order_by="score desc",
                limit=max(free * 3, free),
                params={"ratio": min_score, "window": 20, "min_days": 3},
                tradable=True,
            )
        except Exception as exc:  # noqa: BLE001 - 选股失败不应该中断整条回测
            ctx.warn(f"B1 选股失败：{exc}")
            return

        picked = 0
        for row in rows:
            code = str(row.get("code") or "")
            if not code or code in self._sold_today:
                continue
            try:
                if ctx.in_position(code):
                    continue
            except ValueError:
                continue  # 不在本次回测的可交易池里（例如北交所或本地没有日线）
            ctx.buy(code, weight=weight, reason="b1")
            picked += 1
            self._entry_count += 1
            if picked >= free:
                break

    def on_finish(self, ctx):
        ctx.log(f"B1 买入 {self._entry_count} 次")
