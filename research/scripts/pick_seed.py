import json
import statistics as st
from pathlib import Path

rows = [json.loads(l) for l in Path("grid_stop.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
rows = [r for r in rows if abs(r["stop_loss"] - 11.0) < 1e-9]
rows.sort(key=lambda r: r["cagr"])
for r in rows:
    print("seed %5d cagr %7.2f%% mdd %7.2f%% sr %.3f trades %d"
          % (r["seed"], r["cagr"] * 100, r["max_drawdown"] * 100, r["sharpe"], r["trade_count"]))
med = st.median(r["cagr"] for r in rows)
print("\nmedian cagr %.2f%%" % (med * 100))
best = min(rows, key=lambda r: abs(r["cagr"] - med))
print("closest to median: seed", best["seed"], "cagr %.2f%%" % (best["cagr"] * 100))
print("best seed", rows[-1]["seed"], "%.2f%%" % (rows[-1]["cagr"] * 100))
