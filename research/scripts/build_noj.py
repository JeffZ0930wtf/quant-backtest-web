"""生成一份「不含 J<13」的 B1 面板，保留原面板不动。"""
import shutil
from pathlib import Path

from app.screener.b1_panel import build_b1_panel, panel_path

data_dir = Path("data")
target = panel_path(str(data_dir))
backup = target.with_name("b1_daily_j13.parquet")
noj = target.with_name("b1_daily_noj.parquet")

if not backup.exists():
    shutil.copy2(target, backup)
    print("backup ->", backup.name)

panel = build_b1_panel(str(data_dir), j_max=1000.0, progress=lambda n, total: print(f"  {n}/{total}", flush=True))
print("built rows", len(panel), "days", panel["trade_date"].nunique())
shutil.move(str(target), str(noj))
shutil.copy2(backup, target)
print("noj ->", noj.name, "| restored", target.name)
