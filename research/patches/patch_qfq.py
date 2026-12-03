"""给 b1_gate.prepare_bars 与 b1_panel 加前复权支持。"""

from pathlib import Path

QBW = Path.home() / "private" / "qbw"

# ---------- 1. b1_gate.py ----------
gate = QBW / "app" / "strategy" / "b1_gate.py"
text = gate.read_text(encoding="utf-8")

helper = '''
def _apply_qfq(data: pd.DataFrame) -> pd.DataFrame:
    """前复权：OHLC × adj_factor / adj_factor[-1]，最后一根 bar 保持原始价。"""
    if "adj_factor" not in data.columns:
        return data
    adj = pd.to_numeric(data["adj_factor"], errors="coerce")
    if adj.isna().all():
        return data
    adj = adj.ffill().bfill()
    last = float(adj.iloc[-1])
    if not math.isfinite(last) or last <= 0:
        return data
    factor = (adj / last).to_numpy(dtype=float)
    out = data.copy()
    for col in ("open", "high", "low", "close"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=float) * factor
    return out


def prepare_bars(frame: pd.DataFrame, adjust: str = "qfq") -> Optional[Dict[str, Any]]:'''

old_sig = '''def prepare_bars(frame: pd.DataFrame) -> Optional[Dict[str, Any]]:'''
assert old_sig in text
text = text.replace(old_sig, helper, 1)

old_head = '''    if frame is None or len(frame) == 0:
        return None
    data = frame
    if "trade_date" not in data.columns:
        data = data.reset_index()'''
new_head = '''    if frame is None or len(frame) == 0:
        return None
    data = frame
    if "trade_date" not in data.columns:
        data = data.reset_index()
    if adjust == "qfq":
        data = _apply_qfq(data)'''
assert old_head in text
text = text.replace(old_head, new_head, 1)

# 文档字符串补一行
text = text.replace(
    '"""把一只股票的日线整理成按日期查表的结构（黄线、5 日均量、涨跌幅）。"""',
    '"""把一只股票的日线整理成按日期查表的结构（黄线、5 日均量、涨跌幅）。\n\n    ``adjust="qfq"`` 时先做前复权（默认），传入 ``"raw"`` 用不复权价。\n    """',
    1,
)
gate.write_text(text, encoding="utf-8")
print("gate patched")

# ---------- 2. b1_panel.py ----------
panel = QBW / "app" / "screener" / "b1_panel.py"
ptext = panel.read_text(encoding="utf-8")
if "def to_qfq(" not in ptext:
    block = '''
def to_qfq(frame: pd.DataFrame) -> pd.DataFrame:
    """前复权：OHLC × adj_factor / adj_factor[-1]（与 b1_gate.prepare_bars 同口径）。"""
    if frame is None or "adj_factor" not in frame.columns:
        return frame
    adj = pd.to_numeric(frame["adj_factor"], errors="coerce")
    if adj.isna().all():
        return frame
    adj = adj.ffill().bfill()
    last = float(adj.iloc[-1])
    if not np.isfinite(last) or last <= 0:
        return frame
    factor = (adj / last).to_numpy(dtype=float)
    out = frame.copy()
    for col in ("open", "high", "low", "close"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=float) * factor
    return out


def compute_b1_rows('''
    ptext = ptext.replace("def compute_b1_rows(", block, 1)
    panel.write_text(ptext, encoding="utf-8")
    print("panel patched")
