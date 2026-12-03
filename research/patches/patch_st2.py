from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")


def sub(old: str, new: str, count: int = 1) -> None:
    global text
    assert text.count(old) == count, (text.count(old), old[:80])
    text = text.replace(old, new)


# ---- A) 新增 ST 工具函数（放在 _sample 之前）
anchor = "def _sample(candidates: Sequence[_Candidate], count: int, key: str) -> List[_Candidate]:"
assert text.count(anchor) == 1
helpers = '''def load_st_intervals(data_dir: Union[str, Path]) -> Dict[str, List[Tuple[int, int]]]:
    """从 namechange 还原每只股票的 ST/*ST 区间（按名称含 ST 判定）。"""
    path = Path(data_dir) / "universe" / "namechange.parquet"
    result: Dict[str, List[Tuple[int, int]]] = {}
    if not path.exists():
        return result
    frame = pd.read_parquet(path)
    if frame.empty:
        return result
    names = frame["name"].astype(str)
    mask = names.str.contains("ST", na=False)
    for code, start, end in zip(
        frame.loc[mask, "ts_code"], frame.loc[mask, "start_date"], frame.loc[mask, "end_date"]
    ):
        start_date = int(start) if start is not None and not pd.isna(start) else 0
        end_date = int(end) if end is not None and not pd.isna(end) else 99999999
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
    spans = intervals.get(code)
    if not spans:
        return False
    for start_date, end_date in spans:
        if start_date <= date_int <= end_date:
            return True
    return False


'''
text = text.replace(anchor, helpers + anchor)

# ---- B) run() 里加载 ST 区间并透传
sub(
    """    b1 = _as_date_map(b1_panel)
    if not bars:""",
    """    b1 = _as_date_map(b1_panel)
    st_intervals = load_st_intervals(data_dir) if exclude_st else None
    if not bars:""",
)
sub(
    """            exclude_st=exclude_st,
            st_intervals=st_intervals,
            big_vol_mult=self.big_vol_mult,""",
    """            exclude_st=exclude_st,
            st_intervals=st_intervals,
            big_vol_mult=self.big_vol_mult,""",
)

# ---- C) 默认持仓数 3 -> 5
sub("    max_positions: int = 3", "    max_positions: int = 5")
sub('    "max_positions": 3,', '    "max_positions": 5,')
sub(
    """    max_positions: int = 3,
    hold_days: int = 3,""",
    """    max_positions: int = 5,
    hold_days: int = 3,""",
)

path.write_text(text, encoding="utf-8")
print("patched helpers + defaults")
