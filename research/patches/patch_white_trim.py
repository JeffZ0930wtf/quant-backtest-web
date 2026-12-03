"""白线减仓 + 新 B1 补回 + 黄线清仓（v3）。"""

from pathlib import Path

TARGET = Path.home() / "private" / "qbw" / "app" / "strategy" / "b1_gate.py"
text = TARGET.read_text(encoding="utf-8")

# 1) 默认参数
old = '''    "big_drop": 0.0,
    "shadow_exit": True,
    "shadow_bear_trim": 0.6667,'''
new = '''    "big_drop": 0.0,
    "white_trim": True,
    "readd_on_signal": True,
    "shadow_exit": True,
    "shadow_bear_trim": 0.6667,'''
assert old in text
text = text.replace(old, new, 1)

# 2) 标签
old = '''    "ma_break": "连续跌破黄线",'''
new = '''    "ma_break": "连续跌破黄线·清仓",
    "white_trim": "连续跌破白线·减1/3",'''
assert old in text
text = text.replace(old, new, 1)

# 3) _Pos 字段
old = '''    shadow_mode: Optional[str] = None
    stage: int = 0
    below5: int = 0
    below_white: int = 0'''
new = '''    shadow_mode: Optional[str] = None
    stage: int = 0
    below5: int = 0
    below_white: int = 0
    slot_shares: float = 0.0
    rearm: bool = False'''
assert old in text
text = text.replace(old, new, 1)

# 4) 函数签名
old = '''    big_drop: float = 0.0,
    shadow_exit: bool = True,
    shadow_bear_trim: float = 0.6667,'''
new = '''    big_drop: float = 0.0,
    white_trim: bool = True,
    readd_on_signal: bool = True,
    shadow_exit: bool = True,
    shadow_bear_trim: float = 0.6667,'''
assert old in text
text = text.replace(old, new, 1)

# 5) 去掉 shadow bull 的白线档（改由通用白线规则处理）
old = '''                if pos.stage == 1 and pos.below_white >= 2:
                    _sell_fraction(pos, 0.5, price, "shadow_bull_white", date_text, i)
                    pos.stage = 2
                    if pos.shares <= 0:
                        continue

            if why is None and pos.below >= 2:
                why = "ma_break"'''
new = '''            # ---- 白线：有效跌破减 1/3（之后若再出新 B1 可补回） ----------
            if why is None and white_trim and pos.below_white >= 2 and pos.shares > 0:
                slot = pos.slot_shares if pos.slot_shares > 0 else pos.shares
                trim = math.floor(slot / 3.0 / 100.0) * 100.0
                if trim < 100.0 or trim >= pos.shares:
                    trim = pos.shares
                _sell_fraction(pos, trim / pos.shares, price, "white_trim", date_text, i)
                pos.below_white = 0
                pos.rearm = True
                if pos.shares <= 0:
                    continue

            # ---- 黄线：有效跌破清掉全部 ----------------------------------
            if why is None and pos.below >= 2:
                why = "ma_break"'''
assert old in text
text = text.replace(old, new, 1)

# 6) 开仓时记录 slot_shares
old = '''                    positions[code] = _Pos(
                        code=code,
                        shares=shares,
                        entry_price=price,
                        entry_date=date_text,
                        entry_index=i,
                        last_close=price,
                    )'''
new = '''                    positions[code] = _Pos(
                        code=code,
                        shares=shares,
                        entry_price=price,
                        entry_date=date_text,
                        entry_index=i,
                        last_close=price,
                        slot_shares=shares,
                    )'''
assert old in text
text = text.replace(old, new, 1)

# 7) 补回：放在开仓之前
old = '''        # ---- 开仓（收盘价） ------------------------------------------'''
new = '''        # ---- 白线减仓后补回：本票又出现在 B1 名单里就买回原仓位 --------
        if readd_on_signal and positions:
            today_codes = {code for code, _score in b1.get(date_text, ())}
            for code in list(positions):
                pos = positions[code]
                if not pos.rearm or code not in today_codes:
                    continue
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                price = float(series["close"][j])
                if math.isnan(price) or price <= 0:
                    continue
                target = pos.slot_shares if pos.slot_shares > 0 else pos.shares
                need = target - pos.shares
                lots = math.floor(min(need, cash / (price * (1.0 + cost))) / 100.0) * 100.0
                if lots < 100.0:
                    continue
                amount = lots * price * (1.0 + cost)
                if amount > cash:
                    continue
                cash -= amount
                traded_amount += lots * price
                total = pos.shares + lots
                pos.entry_price = (pos.entry_price * pos.shares + price * lots) / total
                pos.shares = total
                pos.rearm = False
                readd_count += 1

        # ---- 开仓（收盘价） ------------------------------------------'''
assert old in text
text = text.replace(old, new, 1)

# 8) 计数器初始化
old = '''    traded_amount = 0.0

    def _sell_fraction('''
new = '''    traded_amount = 0.0
    readd_count = 0

    def _sell_fraction('''
assert old in text
text = text.replace(old, new, 1)

# 9) 结果里带 readd_count
old = '''        "distinct_codes": int(frame["code"].nunique()) if len(frame) else 0,'''
new = '''        "distinct_codes": int(frame["code"].nunique()) if len(frame) else 0,
        "readd_count": int(readd_count),'''
assert old in text
text = text.replace(old, new, 1)

# 10) 策略类字段与透传
old = '''    big_drop: float = 0.0
    shadow_exit: bool = True
    shadow_bear_trim: float = 0.6667'''
new = '''    big_drop: float = 0.0
    white_trim: bool = True
    readd_on_signal: bool = True
    shadow_exit: bool = True
    shadow_bear_trim: float = 0.6667'''
assert old in text
text = text.replace(old, new, 1)

old = '''            big_drop=self.big_drop,
            shadow_exit=self.shadow_exit,'''
new = '''            big_drop=self.big_drop,
            white_trim=self.white_trim,
            readd_on_signal=self.readd_on_signal,
            shadow_exit=self.shadow_exit,'''
assert old in text
text = text.replace(old, new, 1)

# 11) 数值参数白名单里加两个 bool（不是数值，跳过）
TARGET.write_text(text, encoding="utf-8")
print("patched v3")
