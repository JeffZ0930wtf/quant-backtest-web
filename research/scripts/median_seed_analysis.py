import json
import statistics
import urllib.request
from pathlib import Path

rows = [json.loads(line) for line in Path("/home/qbw-user/private/workspace/seeds20.jsonl").read_text().splitlines() if line.strip()]
totals = sorted(row["total_return"] for row in rows)
median = statistics.median(totals)
best_seed = min(rows, key=lambda row: abs(row["total_return"] - median))
print("median total", round(median * 100, 2), "closest seed", best_seed["seed"], round(best_seed["total_return"] * 100, 2))

payload = {
    "strategy": {"name": "b1-gate", "params": {"seed": best_seed["seed"], "hold_days": 999}},
    "universe": ["all"],
    "start_date": "20161104",
    "end_date": "20261201",
    "initial_cash": 1000000.0,
}
request = urllib.request.Request(
    "http://127.0.0.1:8777/backtest/run",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=900) as response:
    data = json.loads(response.read().decode("utf-8"))

analysis = data.get("trade_analysis") or {}
print("stats", json.dumps(analysis.get("stats"), ensure_ascii=False))
print("best", json.dumps(analysis.get("best_trade"), ensure_ascii=False))
print("worst", json.dumps(analysis.get("worst_trade"), ensure_ascii=False))
print("hist", [(b["label"], b["count"]) for b in analysis.get("histogram") or []])
