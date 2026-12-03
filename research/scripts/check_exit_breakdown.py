import json
import urllib.request

base = "http://127.0.0.1:8777"
with urllib.request.urlopen(base + "/strategy/b1-gate/parameters", timeout=30) as resp:
    params = json.load(resp)["parameters"]
print("big_drop", params.get("big_drop"), "trim", params.get("shadow_bear_trim"),
      "vol", params.get("shadow_vol_mult"), "range", params.get("shadow_range_min"))

with urllib.request.urlopen(base + "/backtests", timeout=30) as resp:
    records = json.load(resp)
grid = [r for r in records if (r.get("scope") or {}).get("variant") == "narrow"
        and r["scope"].get("max_positions") == 7 and r["scope"].get("seed") == 42]
best = next(r for r in grid if r["scope"]["grid"] == "shadow-v2")
with urllib.request.urlopen(base + "/backtests/" + best["backtest_id"], timeout=60) as resp:
    meta = json.load(resp)["result"]["meta"]
print("exit_breakdown:", json.dumps(meta.get("exit_breakdown"), ensure_ascii=False))
print("distinct_codes:", meta.get("distinct_codes"))
