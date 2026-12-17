"""收盘价均线判定，筛选和买入条件分别决定是否使用。"""


def above_average(ctx, key, window):
    frame = ctx.history(key, bars=window)
    if len(frame) < window or str(frame.iloc[-1]["trade_date"]) != ctx.trade_date:
        return False
    prices = frame["close"]
    return bool(prices.notna().all() and prices.iloc[-1] > prices.mean())
