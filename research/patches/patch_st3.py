from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")


def sub(old: str, new: str, count: int = 1) -> None:
    global text
    got = text.count(old)
    assert got == count, (got, old[:70])
    text = text.replace(old, new)


# ---- 1) ST 工具函数
anchor = "def run_b1_gate_backtest("
assert text.count(anchor) == 1
helpers = '''_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def load_st_intervals(data_dir: Union[str, Path, None] = None) -> Dict[str, List[Tuple[int, int]]]:
    """从 namechange 还原每只股票的 ST/*ST 区间（按证券简称含 ST 判定）。"""
    root = Path(data_dir) if data_dir else _DATA_DIR
    path = root / "universe" / "namechange.parquet"
    result: Dict[str, List[Tuple[int, int]]] = {}
    if not path.exists():
        return result
    frame = pd.read_parquet(path)
    if frame.empty:
        return result
    mask = frame["name"].astype(str).str.contains("ST", na=False)
    for code, start, end in zip(
        frame.loc[mask, "ts_code"],
        frame.loc[mask, "start_date"],
        frame.loc[mask, "end_date"],
    ):
        start_date = 0 if start is None or pd.isna(start) else int(start)
        end_date = 99999999 if end is None or pd.isna(end) else int(end)
        result.setdefault(str(code), []).append((start_date, end_date))
    for spans in result.values():
        spans.sort()
    return result


def _is_st(
    code: str,
    date_int: int,
    intervals: Optional[Mapping[str, Sequence[Tuple[int, int]]]],
) -> bool:
    if not intervals:
        return False
    for start_date, end_date in intervals.get(code, ()):
        if start_date <= date_int <= end_date:
            return True
    return False


'''
text = text.replace(anchor, helpers + anchor)

# ---- 2) _Pos 增加 stop_pending
sub(
    """    below: int = 0
    last_close: float = 0.0""",
    """    below: int = 0
    last_close: float = 0.0
    stop_pending: bool = False""",
)

# ---- 3) 函数签名
sub(
    """    stop_loss: float = 10.0,
    big_vol_mult: float = 2.0,
    big_drop: float = -5.0,""",
    """    stop_loss: float = 10.0,
    exclude_st: bool = True,
    st_intervals: Optional[Mapping[str, Sequence[Tuple[int, int]]]] = None,
    big_vol_mult: float = 2.0,
    big_drop: float = -5.0,""",
)

# ---- 4) 两段式止损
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
                        pos.stop_pending = True  # 首次跌破：先登记，等次日确认
                elif pos.stop_pending:
                    pos.stop_pending = False  # 次日收回止损线之上：反包，解除
""",
)

# ---- 5) 候选池剔除 ST
sub(
    """                if not math.isnan(pct) and pct >= 9.8:
                    continue  # 涨停买不进
                candidates.append(code)""",
    """                if not math.isnan(pct) and pct >= 9.8:
                    continue  # 涨停买不进
                if exclude_st and _is_st(code, date_int, st_intervals):
                    continue  # 当天是 ST/*ST
                candidates.append(code)""",
)

# ---- 6) 策略参数默认值（dataclass）
sub(
    """    name: str = "b1-gate"
    max_positions: int = 3""",
    """    name: str = "b1-gate"
    max_positions: int = 5""",
)
sub(
    """    stop_loss: float = 10.0
    big_vol_mult: float = 2.0""",
    """    stop_loss: float = 10.0
    exclude_st: bool = True
    big_vol_mult: float = 2.0""",
)

# ---- 7) PARAMETER_DEFAULTS
sub(
    """    "max_positions": 3,""",
    """    "max_positions": 5,""",
)
sub(
    """    "stop_loss": 10.0,
    "big_vol_mult": 2.0,""",
    """    "stop_loss": 10.0,
    "exclude_st": True,
    "big_vol_mult": 2.0,""",
)

# ---- 8) run() 加载 ST 区间并透传
sub(
    """            stop_loss=self.stop_loss,
            big_vol_mult=self.big_vol_mult,""",
    """            stop_loss=self.stop_loss,
            exclude_st=self.exclude_st,
            st_intervals=load_st_intervals() if self.exclude_st else None,
            big_vol_mult=self.big_vol_mult,""",
)

# ---- 9) configure 白名单支持 bool
sub(
    """    for key, value in params.items():
        if key in {"max_positions", "hold_days", "ma_window", "seed"}:
            clean[key] = int(value)""",
    """    for key, value in params.items():
        if key in {"exclude_st"}:
            clean[key] = bool(value)
        elif key in {"max_positions", "hold_days", "ma_window", "seed"}:
            clean[key] = int(value)""",
)

path.write_text(text, encoding="utf-8")
print("patched b1_gate.py")
