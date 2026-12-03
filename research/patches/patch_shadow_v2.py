"""把 b1_gate 的出场上线为 v2：关掉大阴线清仓、阴线减到 1/3、阳线三档（5日线/白线/黄线）。"""

from pathlib import Path

TARGET = Path.home() / "private" / "qbw" / "app" / "strategy" / "b1_gate.py"
text = TARGET.read_text(encoding="utf-8")

# ---- 1. 默认参数 ----------------------------------------------------------
old = '''    "big_drop": -5.0,
    "shadow_exit": True,
    "shadow_vol_mult": 2.0,'''
new = '''    "big_drop": 0.0,
    "shadow_exit": True,
    "shadow_bear_trim": 0.6667,
    "shadow_vol_mult": 2.0,'''
assert old in text
text = text.replace(old, new, 1)

# ---- 2. EXIT_LABELS ------------------------------------------------------
old = '''    "shadow_bear": "巨量长影线(阴)·减半",
    "shadow_bull": "巨量阳线破白线·减半",'''
new = '''    "shadow_bear": "巨量长影线(阴)·减到1/3",
    "shadow_bull_ma5": "巨量阳线·破5日线减1/3",
    "shadow_bull_white": "巨量阳线·破白线减1/3",'''
assert old in text
text = text.replace(old, new, 1)

# ---- 3. _Pos 增加分档字段 ------------------------------------------------
old = '''    shadow_mode: Optional[str] = None
    half_done: bool = False'''
new = '''    shadow_mode: Optional[str] = None
    stage: int = 0
    below5: int = 0
    below_white: int = 0'''
assert old in text
text = text.replace(old, new, 1)

# ---- 4. prepare_bars 返回 ma5 -------------------------------------------
old = '''        "bull": bull,
        "white": white,'''
new = '''        "bull": bull,
        "ma5": ma5.to_numpy(dtype=float),
        "white": white,'''
assert old in text
text = text.replace(old, new, 1)

# ---- 5. _sell_half -> _sell_fraction ------------------------------------
old = '''    def _sell_half(pos: _Pos, price: float, why: str, date_text_value: str, index: int) -> None:
        """先卖一半；不足一手时一次卖完。"""
        nonlocal cash, traded_amount
        shares = float(pos.shares)
        half = math.floor(shares * 0.5 / 100.0) * 100.0
        if half < 100.0 or half >= shares:
            half = shares'''
new = '''    def _sell_fraction(
        pos: _Pos, fraction: float, price: float, why: str, date_text_value: str, index: int
    ) -> None:
        """按比例卖出一部分；不足一手或比例过大时一次卖完。"""
        nonlocal cash, traded_amount
        shares = float(pos.shares)
        frac = min(max(float(fraction), 0.0), 1.0)
        half = math.floor(shares * frac / 100.0) * 100.0
        if half < 100.0 or half >= shares:
            half = shares'''
assert old in text
text = text.replace(old, new, 1)

old = '''        pos.shares = shares - half
        pos.half_done = True'''
new = '''        pos.shares = shares - half'''
assert old in text
text = text.replace(old, new, 1)

# ---- 6. 出场主体：替换 big_drop / 影线 / 黄线整段 ------------------------
start = text.index('            vol_ma5 = float(series["vol_ma5"][j])')
end = text.index('            if why is None and (not pos.reached) and (i - pos.entry_index) >= hold_days and cum_pct < min_gain:')
new_block = '''            vol_ma5 = float(series["vol_ma5"][j])
            if (
                why is None
                and big_drop < 0
                and vol_ma5 > 0
                and float(series["volume"][j]) >= big_vol_mult * vol_ma5
                and float(series["pct"][j]) <= big_drop
            ):
                why = "big_drop"

            # ---- 高位放巨量的长上下影线 ----------------------------------
            # 阴线：当天直接减到 1/3，剩下的 1/3 交给「连续两天跌破黄线」；
            # 阳线：三档止盈——破 5 日线减 1/3 → 破白线减 1/3 → 破黄线清掉最后 1/3。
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
                        _sell_fraction(pos, shadow_bear_trim, price, "shadow_bear", date_text, i)
                        pos.stage = 2
                        if pos.shares <= 0:
                            continue

            # ---- 三条线都要求「连续两天收盘有效跌破」 ----------------------
            ma5 = float(series["ma5"][j]) if "ma5" in series else float("nan")
            white = float(series["white"][j]) if "white" in series else float("nan")
            pos.below5 = pos.below5 + 1 if (not math.isnan(ma5) and price < ma5) else 0
            pos.below_white = pos.below_white + 1 if (not math.isnan(white) and price < white) else 0
            pos.below = pos.below + 1 if (not math.isnan(bull) and price < bull) else 0

            if why is None and pos.shadow_mode == "bull":
                if pos.stage == 0 and pos.below5 >= 2:
                    _sell_fraction(pos, 1.0 / 3.0, price, "shadow_bull_ma5", date_text, i)
                    pos.stage = 1
                    if pos.shares <= 0:
                        continue
                if pos.stage == 1 and pos.below_white >= 2:
                    _sell_fraction(pos, 0.5, price, "shadow_bull_white", date_text, i)
                    pos.stage = 2
                    if pos.shares <= 0:
                        continue

            if why is None and pos.below >= 2:
                why = "ma_break"
'''
text = text[:start] + new_block + text[end:]

# ---- 7. 策略 dataclass 与透传 -------------------------------------------
old = '''    big_drop: float = -5.0
    shadow_exit: bool = True
    shadow_vol_mult: float = 2.0'''
new = '''    big_drop: float = 0.0
    shadow_exit: bool = True
    shadow_bear_trim: float = 0.6667
    shadow_vol_mult: float = 2.0'''
assert old in text
text = text.replace(old, new, 1)

old = '''            big_drop=self.big_drop,
            shadow_exit=self.shadow_exit,
            shadow_vol_mult=self.shadow_vol_mult,'''
new = '''            big_drop=self.big_drop,
            shadow_exit=self.shadow_exit,
            shadow_bear_trim=self.shadow_bear_trim,
            shadow_vol_mult=self.shadow_vol_mult,'''
assert old in text
text = text.replace(old, new, 1)

old = '''    big_drop: float = -5.0,
    shadow_exit: bool = True,
    shadow_vol_mult: float = 2.0,'''
new = '''    big_drop: float = 0.0,
    shadow_exit: bool = True,
    shadow_bear_trim: float = 0.6667,
    shadow_vol_mult: float = 2.0,'''
assert old in text
text = text.replace(old, new, 1)

old = '''            "big_drop",
            "shadow_vol_mult",'''
new = '''            "big_drop",
            "shadow_bear_trim",
            "shadow_vol_mult",'''
assert old in text
text = text.replace(old, new, 1)

TARGET.write_text(text, encoding="utf-8")
print("patched", TARGET)
