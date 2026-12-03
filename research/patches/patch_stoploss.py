from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")


def sub(old: str, new: str) -> None:
    global text
    assert text.count(old) == 1, (text.count(old), old[:60])
    text = text.replace(old, new)


# 1) 函数签名加 stop_loss
sub(
    """    min_gain: float = 3.0,
    big_vol_mult: float = 2.0,""",
    """    min_gain: float = 3.0,
    stop_loss: float = 10.0,
    big_vol_mult: float = 2.0,""",
)

# 2) 离场链最前面插入固定止损（收盘价判定）
sub(
    """            why: Optional[str] = None
            vol_ma5 = float(series["vol_ma5"][j])
            if vol_ma5 > 0 and float(series["volume"][j]) >= big_vol_mult * vol_ma5 and float(series["pct"][j]) <= big_drop:
                why = "big_drop"
            elif not math.isnan(bull) and price < bull:""",
    """            why: Optional[str] = None
            if stop_loss > 0 and cum_pct <= -abs(stop_loss):
                why = "stop_loss"
            vol_ma5 = float(series["vol_ma5"][j])
            if why is None and vol_ma5 > 0 and float(series["volume"][j]) >= big_vol_mult * vol_ma5 and float(series["pct"][j]) <= big_drop:
                why = "big_drop"
            elif why is None and not math.isnan(bull) and price < bull:""",
)

# 3) 数据类字段
sub(
    """    min_gain: float = 3.0
    big_vol_mult: float = 2.0""",
    """    min_gain: float = 3.0
    stop_loss: float = 10.0
    big_vol_mult: float = 2.0""",
)

# 4) 调用点透传
sub(
    """            min_gain=self.min_gain,
            big_vol_mult=self.big_vol_mult,""",
    """            min_gain=self.min_gain,
            stop_loss=self.stop_loss,
            big_vol_mult=self.big_vol_mult,""",
)

path.write_text(text, encoding="utf-8")
print("patched stop_loss")
