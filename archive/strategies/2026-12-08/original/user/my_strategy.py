from app.strategy.api import Strategy


class MyStrategy(Strategy):
    """在网页「策略」工作区里改我，保存后可以直接回测。"""

    key = "my_strategy"
    label = "我的策略"
    description = "示例：收盘价上穿 20 日均线买入，下穿卖出"
    params = {"window": 20}

    def on_bar(self, ctx):
        asset = ctx.assets[0]
        window = int(self.param("window", 20))
        history = ctx.history(asset, window + 1)
        if len(history) < window + 1:
            return
        closes = history["close"].to_numpy()
        ma_now = closes[-window:].mean()
        ma_prev = closes[-window - 1 : -1].mean()
        price, prev = closes[-1], closes[-2]

        if not ctx.in_position(asset):
            if price > ma_now and prev <= ma_prev:
                ctx.target_weights({asset: 1.0})
        elif price < ma_now:
            ctx.close_all(reason="ma_break")
