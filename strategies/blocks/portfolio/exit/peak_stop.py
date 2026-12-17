"""按分账跟踪实际买入后可观察的收盘峰值，完全离场时释放状态。"""

from typing import Any
import math

from strategies.blocks._settings import Controls


PEAK_STOP = Controls(
    defaults={
        "peak_stop": 0.03,
    },
    fields={
        "peak_stop": {"label": "峰值回撤止损", "unit": "%", "group": "退出规则", "type": "ratio_percent", "scale": 100, "min": 0, "max": 100, "step": 0.1, "description": "相对持有期间最高收盘价的回撤比例；0 关闭。"},
    },
)


class PeakStop:
    def __init__(self, drawdown):
        self.drawdown = float(drawdown)
        if self.drawdown < 0:
            raise ValueError("peak_stop must be nonnegative")
        self._peak_close: dict[tuple[str, str], float | None] = {}

    def on_fill(self, ctx: Any, fill: Any) -> None:
        key = (fill.book_id, fill.asset)
        phase = getattr(getattr(fill, "event_time", None), "phase", None)
        if phase is None:
            phase = getattr(getattr(ctx, "event_time", None), "phase", None)
        if fill.side == "buy":
            if key not in self._peak_close:
                self._peak_close[key] = float(fill.price) if phase == "close" else None
            elif phase == "close" and self._peak_close[key] is not None:
                self._peak_close[key] = max(float(self._peak_close[key]), float(fill.price))
        elif fill.position_after <= 1e-9:
            self._peak_close.pop(key, None)

    def exits(self, ctx, positions):
        peak_stops: set[str] = set()
        if self.drawdown > 0:
            for position in positions:
                close = _today_close(ctx, position.asset)
                if close is None:
                    continue
                key = (position.book_id, position.asset)
                peak = self._peak_close.get(key)
                if peak is None:
                    peak = close
                else:
                    peak = max(peak, close)
                self._peak_close[key] = peak
                if close <= peak * (1.0 - self.drawdown):
                    peak_stops.add(position.asset)
        return peak_stops


def _today_close(ctx: Any, asset: str) -> float | None:
    history = ctx.history(asset, bars=1)
    if history.empty or str(history.iloc[-1].get("trade_date")) != ctx.trade_date:
        return None
    try:
        close = float(history.iloc[-1].get("close"))
    except (TypeError, ValueError):
        return None
    return close if math.isfinite(close) and close > 0 else None
