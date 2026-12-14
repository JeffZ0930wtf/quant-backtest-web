import json
import statistics
from pathlib import Path

rows = {}
for line in Path("/home/qbw-user/private/workspace/seeds20.jsonl").read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    row = json.loads(line)
    rows[int(row["seed"])] = row

print("seeds:", sorted(rows))
seeds = sorted(rows)
def col(key):
    return [float(rows[s][key]) for s in seeds if rows[s].get(key) is not None]

for key, label, pct in (
    ("total_return", "总收益", True),
    ("cagr", "年化", True),
    ("mdd", "最大回撤", True),
    ("sharpe", "Sharpe", False),
    ("calmar", "Calmar", False),
    ("exposure", "持仓占比", True),
    ("win_rate", "胜率", True),
    ("avg_trade_return", "单笔均值", True),
    ("trade_count", "笔数", False),
):
    values = col(key)
    mean = statistics.fmean(values)
    median = statistics.median(values)
    lo, hi = min(values), max(values)
    if pct:
        print(f"{label:6s} 均值 {mean*100:8.2f}%  中位 {median*100:8.2f}%  区间 {lo*100:8.2f}% ~ {hi*100:8.2f}%")
    else:
        print(f"{label:6s} 均值 {mean:8.3f}  中位 {median:8.3f}  区间 {lo:8.3f} ~ {hi:8.3f}")

pos = sum(1 for s in seeds if rows[s]["total_return"] > 0)
print("正收益年份(种子)个数:", pos, "/", len(seeds))
print("最好种子:", max(seeds, key=lambda s: rows[s]["total_return"]), rows[max(seeds, key=lambda s: rows[s]["total_return"])]["total_return"])
print("最差种子:", min(seeds, key=lambda s: rows[s]["total_return"]), rows[min(seeds, key=lambda s: rows[s]["total_return"])]["total_return"])
