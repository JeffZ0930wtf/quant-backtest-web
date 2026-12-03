"""让 build_b1_panel 支持前复权，并用 qfq 重建生产面板。"""

import json
import time
from pathlib import Path

import pandas as pd

QBW = Path.home() / "private" / "qbw"
panel_file = QBW / "app" / "screener" / "b1_panel.py"
text = panel_file.read_text(encoding="utf-8")

if 'adjust: str = "qfq"' not in text:
    text = text.replace(
        """    j_max: float = 13.0,
    max_codes: Optional[int] = None,
    progress: Optional[Callable[[int, int], None]] = None,
) -> pd.DataFrame:
    \"\"\"扫描本地全部股票日线，生成逐日 B1 名单并写盘。返回长表。\"\"\"""",
        """    j_max: float = 13.0,
    max_codes: Optional[int] = None,
    adjust: str = "qfq",
    progress: Optional[Callable[[int, int], None]] = None,
) -> pd.DataFrame:
    \"\"\"扫描本地全部股票日线，生成逐日 B1 名单并写盘。返回长表。

    ``adjust="qfq"``（默认）先在每只股票内部做前复权再算条件，与回测口径一致。
    \"\"\"""",
        1,
    )
    text = text.replace(
        """        rows = compute_b1_rows(raw, window=window, ratio=ratio, min_days=min_days, j_max=j_max)""",
        """        if adjust == "qfq":
            raw = to_qfq(raw)
        rows = compute_b1_rows(raw, window=window, ratio=ratio, min_days=min_days, j_max=j_max)""",
        1,
    )
    text = text.replace(
        '''        "params": {"window": window, "ratio": ratio, "min_days": min_days},''',
        '''        "params": {"window": window, "ratio": ratio, "min_days": min_days,
                   "j_max": j_max, "adjust": adjust},''',
        1,
    )
    panel_file.write_text(text, encoding="utf-8")
    print("build_b1_panel patched")

# 重建生产面板（J 版，前复权）
import sys

sys.path.insert(0, str(QBW))
from app.screener.b1_panel import build_b1_panel  # noqa: E402

started = time.time()
panel = build_b1_panel(QBW / "data", adjust="qfq", j_max=13.0)
print("rebuilt", len(panel), "rows", panel["code"].nunique(), "codes",
      panel["trade_date"].nunique(), "days", f"{time.time()-started:.0f}s")
