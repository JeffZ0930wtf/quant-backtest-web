"""给 b1-gate 加「高位放巨量长影线」减半出场规则。"""
import io
import sys

PATH = "app/strategy/b1_gate.py"
src = io.open(PATH, encoding="utf-8").read()
origin = src


def sub(old, new, hint):
    global src
    if old not in src:
        raise SystemExit(f"锚点缺失：{hint}")
    if src.count(old) != 1:
        raise SystemExit(f"锚点不唯一：{hint} ({src.count(old)})")
    src = src.replace(old, new)


# 1) prepare_bars：补 high/low/open/white/vol_ma20/hi60
sub(
    """    vol_ma5 = pd.Series(volume).rolling(5, min_periods=5).mean().to_numpy(dtype=float)
    pct = series_close.pct_change().to_numpy(dtype=float) * 100.0
    return {
        "dates": dates,
        "close": close,
        "volume": volume,
        "bull": bull,
        "vol_ma5": vol_ma5,
        "pct": pct,
    }""",
    """    vol_ma5 = pd.Series(volume).rolling(5, min_periods=5).mean().to_numpy(dtype=float)
    vol_ma20 = pd.Series(volume).rolling(20, min_periods=20).mean().to_numpy(dtype=float)
    pct = series_close.pct_change().to_numpy(dtype=float) * 100.0
    high = pd.to_numeric(data["high"], errors="coerce").to_numpy(dtype=float)
    low = pd.to_numeric(data["low"], errors="coerce").to_numpy(dtype=float)
    open_ = pd.to_numeric(data["open"], errors="coerce").to_numpy(dtype=float)
    # 白线＝知行短期趋势线：EMA(EMA(收盘,10),10)
    white = (
        series_close.ewm(span=10, adjust=False)
        .mean()
        .ewm(span=10, adjust=False)
        .mean()
        .to_numpy(dtype=float)
    )
    hi60 = pd.Series(high).rolling(60, min_periods=60).max().to_numpy(dtype=float)
    return {
        "dates": dates,
        "close": close,
        "open": open_,
        "high": high,
        "low": low,
        "volume": volume,
        "bull": bull,
        "white": white,
        "vol_ma5": vol_ma5,
        "vol_ma20": vol_ma20,
        "hi60": hi60,
        "pct": pct,
    }""",
    "prepare_bars 返回值",
)


# 2) 模块级判定函数
sub(
    """@dataclass
class _Pos:""",
    '''def _shadow_mode(
    series: Mapping[str, Any],
    j: int,
    *,
    vol_mult: float,
    range_min: float,
    shadow_min: float,
    body_ratio: float,
    high_ratio: float,
) -> Optional[str]:
    """判断是不是「高位放巨量的长上下影线」。

    返回 ``"bull"``（收阳：收盘>开盘）、``"bear"``（收阴/假阴真阳）或 ``None``。
    """
    try:
        high = float(series["high"][j])
        low = float(series["low"][j])
        open_ = float(series["open"][j])
        close = float(series["close"][j])
        volume = float(series["volume"][j])
        vma = float(series["vol_ma20"][j])
        hi = float(series["hi60"][j])
    except (KeyError, IndexError, TypeError):
        return None
    if j <= 0:
        return None
    prev = float(series["close"][j - 1])
    if not all(math.isfinite(x) and x > 0 for x in (high, low, open_, close, prev, volume, vma, hi)):
        return None
    if volume < vol_mult * vma:
        return None
    if high < high_ratio * hi:
        return None
    span = (high - low) / prev * 100.0
    upper = (high - max(close, open_)) / prev * 100.0
    lower = (min(close, open_) - low) / prev * 100.0
    body = abs(close - open_) / prev * 100.0
    if span < range_min or upper < shadow_min or lower < shadow_min:
        return None
    if span > 0 and body / span > body_ratio:
        return None
    return "bull" if close > open_ else "bear"


@dataclass
class _Pos:''',
    "_Pos 定义",
)


# 3) _Pos 增加字段
sub(
    """    last_close: float = 0.0
    stop_pending: bool = False""",
    """    last_close: float = 0.0
    stop_pending: bool = False
    shadow_mode: Optional[str] = None
    half_done: bool = False""",
    "_Pos 字段",
)


# 4) 参数默认值
sub(
    """    "big_drop": -5.0,""",
    """    "big_drop": -5.0,
    "shadow_exit": True,
    "shadow_vol_mult": 2.0,
    "shadow_range_min": 6.0,
    "shadow_shadow_min": 2.0,
    "shadow_body_ratio": 0.45,
    "shadow_high_ratio": 0.97,""",
    "PARAMETER_DEFAULTS",
)


# 5) 离场原因文案
sub(
    """    "big_drop": "放量大阴线",""",
    """    "big_drop": "放量大阴线",
    "shadow_bear": "巨量长影线(阴)·减半",
    "shadow_bull": "巨量阳线破白线·减半",""",
    "EXIT_LABELS",
)


# 6) 函数签名
sub(
    """    big_vol_mult: float = 2.0,
    big_drop: float = -5.0,
    entry_threshold: float = 4.0,""",
    """    big_vol_mult: float = 2.0,
    big_drop: float = -5.0,
    shadow_exit: bool = True,
    shadow_vol_mult: float = 2.0,
    shadow_range_min: float = 6.0,
    shadow_shadow_min: float = 2.0,
    shadow_body_ratio: float = 0.45,
    shadow_high_ratio: float = 0.97,
    entry_threshold: float = 4.0,""",
    "run_b1_gate_backtest 签名",
)


# 7) 减半卖出辅助函数
sub(
    """    def fill_last_close(code: str, date_int: int) -> None:""",
    '''    def _sell_half(pos: _Pos, price: float, why: str, date_text_value: str, index: int) -> None:
        """先卖一半；不足一手时一次卖完。"""
        nonlocal cash, traded_amount
        shares = float(pos.shares)
        half = math.floor(shares * 0.5 / 100.0) * 100.0
        if half < 100.0 or half >= shares:
            half = shares
        cash += half * price * (1.0 - cost)
        traded_amount += half * price
        trades.append(
            {
                "code": pos.code,
                "entry_date": pos.entry_date,
                "exit_date": date_text_value,
                "entry_price": pos.entry_price,
                "exit_price": price,
                "shares": half,
                "days": index - pos.entry_index,
                "exit_why": why,
                "ret": (price * (1.0 - cost)) / (pos.entry_price * (1.0 + cost)) - 1.0,
            }
        )
        pos.shares = shares - half
        pos.half_done = True
        if pos.shares <= 0:
            positions.pop(pos.code, None)

    def fill_last_close(code: str, date_int: int) -> None:''',
    "fill_last_close 前插入辅助函数",
)


# 8) 离场判定主逻辑
sub(
    """            vol_ma5 = float(series["vol_ma5"][j])
            if why is None and vol_ma5 > 0 and float(series["volume"][j]) >= big_vol_mult * vol_ma5 and float(series["pct"][j]) <= big_drop:
                why = "big_drop"
            elif why is None and not math.isnan(bull) and price < bull:
                pos.below += 1
                if pos.below >= 2:
                    why = "ma_break"
            else:
                pos.below = 0""",
    """            vol_ma5 = float(series["vol_ma5"][j])
            if why is None and vol_ma5 > 0 and float(series["volume"][j]) >= big_vol_mult * vol_ma5 and float(series["pct"][j]) <= big_drop:
                why = "big_drop"

            # ---- 高位放巨量的长上下影线：先减半，剩下的交给白线 / 黄线 ----
            if why is None and shadow_exit and pos.shadow_mode is None:
                mode = _shadow_mode(
                    series,
                    j,
                    vol_mult=shadow_vol_mult,
                    range_min=shadow_range_min,
                    shadow_min=shadow_shadow_min,
                    body_ratio=shadow_body_ratio,
                    high_ratio=shadow_high_ratio,
                )
                if mode is not None:
                    pos.shadow_mode = mode
                    if mode == "bear":
                        # 假阴真阳 / 真阴线：当天先出一半
                        _sell_half(pos, price, "shadow_bear", date_text, i)
                        if pos.shares <= 0:
                            continue

            if why is None and shadow_exit and pos.shadow_mode == "bull" and not pos.half_done:
                # 巨量阳线：破白线出一半
                white = float(series["white"][j]) if "white" in series else float("nan")
                if not math.isnan(white) and price < white:
                    _sell_half(pos, price, "shadow_bull", date_text, i)
                    if pos.shares <= 0:
                        continue

            if why is None and not math.isnan(bull) and price < bull:
                pos.below += 1
                if pos.below >= 2:
                    why = "ma_break"
            elif why is None:
                pos.below = 0""",
    "离场主逻辑",
)


# 9) 策略 dataclass 字段
sub(
    """    big_vol_mult: float = 2.0
    big_drop: float = -5.0""",
    """    big_vol_mult: float = 2.0
    big_drop: float = -5.0
    shadow_exit: bool = True
    shadow_vol_mult: float = 2.0
    shadow_range_min: float = 6.0
    shadow_shadow_min: float = 2.0
    shadow_body_ratio: float = 0.45
    shadow_high_ratio: float = 0.97""",
    "策略字段",
)


# 10) run() 传参
sub(
    """            big_vol_mult=self.big_vol_mult,
            big_drop=self.big_drop,""",
    """            big_vol_mult=self.big_vol_mult,
            big_drop=self.big_drop,
            shadow_exit=self.shadow_exit,
            shadow_vol_mult=self.shadow_vol_mult,
            shadow_range_min=self.shadow_range_min,
            shadow_shadow_min=self.shadow_shadow_min,
            shadow_body_ratio=self.shadow_body_ratio,
            shadow_high_ratio=self.shadow_high_ratio,""",
    "run() 传参",
)


# 11) configure_strategy 类型映射
sub(
    """        if key in {"exclude_st"}:
            clean[key] = bool(value)""",
    """        if key in {"exclude_st", "shadow_exit"}:
            clean[key] = bool(value)""",
    "configure 布尔",
)
sub(
    """            "big_drop",
            "entry_threshold",""",
    """            "big_drop",
            "shadow_vol_mult",
            "shadow_range_min",
            "shadow_shadow_min",
            "shadow_body_ratio",
            "shadow_high_ratio",
            "entry_threshold",""",
    "configure 浮点",
)

if src == origin:
    raise SystemExit("nothing changed")
io.open(PATH, "w", encoding="utf-8").write(src)
print("patched", len(src) - len(origin), "chars")
