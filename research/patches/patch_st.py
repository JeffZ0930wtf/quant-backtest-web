from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")


def sub(old: str, new: str) -> None:
    global text
    assert text.count(old) == 1, (text.count(old), old[:80])
    text = text.replace(old, new)


# ---- 1) _Pos 增加 stop_pending
sub(
    """    reached: bool = False
    below: int = 0
    last_close: float = 0.0""",
    """    reached: bool = False
    below: int = 0
    last_close: float = 0.0
    stop_pending: bool = False""",
)

# ---- 2) 两段式止损：首次跌破登记，次日仍在线下才卖
sub(
    """            why: Optional[str] = None
            if stop_loss > 0 and cum_pct <= -abs(stop_loss):
                why = "stop_loss"
""",
    """            why: Optional[str] = None
            if stop_loss > 0:
                if cum_pct <= -abs(stop_loss):
                    if pos.stop_pending:
                        why = "stop_loss"  # 昨天已跌破、今天仍在线下：确认止损
                    else:
                        pos.stop_pending = True  # 首次跌破：先记一笔，等次日确认
                elif pos.stop_pending:
                    pos.stop_pending = False  # 次日收回止损线之上：反包，解除
""",
)

# ---- 3) 参数：exclude_st
sub(
    """    min_gain: float = 3.0,
    stop_loss: float = 10.0,
    big_vol_mult: float = 2.0,""",
    """    min_gain: float = 3.0,
    stop_loss: float = 10.0,
    exclude_st: bool = True,
    big_vol_mult: float = 2.0,""",
)
sub(
    """    min_gain: float = 3.0
    stop_loss: float = 10.0
    big_vol_mult: float = 2.0""",
    """    min_gain: float = 3.0
    stop_loss: float = 10.0
    exclude_st: bool = True
    big_vol_mult: float = 2.0""",
)
sub(
    """    "min_gain": 3.0,
    "stop_loss": 10.0,
    "big_vol_mult": 2.0,""",
    """    "min_gain": 3.0,
    "stop_loss": 10.0,
    "exclude_st": True,
    "big_vol_mult": 2.0,""",
)
sub(
    """            stop_loss=self.stop_loss,
            big_vol_mult=self.big_vol_mult,""",
    """            stop_loss=self.stop_loss,
            exclude_st=self.exclude_st,
            st_intervals=st_intervals,
            big_vol_mult=self.big_vol_mult,""",
)
sub(
    """    seed: int = 42
    cost_bps: float = 2.0
    initial_cash: float = DEFAULT_INITIAL_CASH""",
    """    seed: int = 42
    cost_bps: float = 2.0
    initial_cash: float = DEFAULT_INITIAL_CASH""",
)

# ---- 4) 函数签名加 exclude_st / st_intervals
sub(
    """    min_gain: float = 3.0,
    stop_loss: float = 10.0,
    big_vol_mult: float = 2.0,
    big_drop: float = -5.0,""",
    """    min_gain: float = 3.0,
    stop_loss: float = 10.0,
    exclude_st: bool = True,
    st_intervals: Optional[Mapping[str, Sequence[Tuple[int, int]]]] = None,
    big_vol_mult: float = 2.0,
    big_drop: float = -5.0,""",
)

# ---- 5) 候选池过滤 ST
sub(
    """                pct = float(series["pct"][j])
                if not math.isnan(pct) and pct >= 9.8:
                    continue  # 涨停买不进
                candidates.append(code)""",
    """                pct = float(series["pct"][j])
                if not math.isnan(pct) and pct >= 9.8:
                    continue  # 涨停买不进
                if exclude_st and _is_st(code, date_int, st_intervals):
                    continue  # 当天是 ST/*ST，不买
                candidates.append(code)""",
)

path.write_text(text, encoding="utf-8")
print("patched core")
