"""汇总网格结果：按止损档位 / 持仓只数聚合 10 个种子。"""

from __future__ import annotations

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path


def load(path: Path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def summarize(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)

    print(f"{key:>6} {'n':>3} {'CAGR均':>8} {'CAGR中':>8} {'CAGR最小':>8} {'CAGR最大':>8} "
          f"{'MDD均':>8} {'SR均':>6} {'Calmar均':>8} {'胜率':>6} {'正收益':>6} {'笔数':>5}")
    out = []
    for name in sorted(groups):
        items = groups[name]
        cagrs = [i["cagr"] for i in items]
        mdds = [i["max_drawdown"] for i in items]
        srs = [i["sharpe"] for i in items]
        cals = [i["calmar"] for i in items]
        wins = [i["win_rate"] for i in items if i.get("win_rate") is not None]
        trades = [i["trade_count"] for i in items if i.get("trade_count") is not None]
        positive = sum(1 for c in cagrs if c > 0)
        line = {
            "key": name,
            "n": len(items),
            "cagr_mean": st.mean(cagrs),
            "cagr_median": st.median(cagrs),
            "cagr_min": min(cagrs),
            "cagr_max": max(cagrs),
            "mdd_mean": st.mean(mdds),
            "sr_mean": st.mean(srs),
            "calmar_mean": st.mean(cals),
            "win_mean": st.mean(wins) if wins else float("nan"),
            "positive": positive,
            "trades_mean": st.mean(trades) if trades else float("nan"),
        }
        out.append(line)
        print(f"{name:>6} {line['n']:>3} {line['cagr_mean']*100:>7.2f}% {line['cagr_median']*100:>7.2f}% "
              f"{line['cagr_min']*100:>7.2f}% {line['cagr_max']*100:>7.2f}% "
              f"{line['mdd_mean']*100:>7.2f}% {line['sr_mean']:>6.3f} {line['calmar_mean']:>8.3f} "
              f"{line['win_mean']*100:>5.1f}% {positive:>3}/{len(items)} {line['trades_mean']:>5.0f}")
    return out


def main() -> None:
    path = Path(sys.argv[1])
    rows = load(path)
    print(f"runs={len(rows)} file={path.name}\n")
    key = "stop_loss" if rows[0]["stage"] == "stop" else "max_positions"
    out = summarize(rows, key)

    best_cagr = max(out, key=lambda r: r["cagr_mean"])
    best_med = max(out, key=lambda r: r["cagr_median"])
    best_calmar = max(out, key=lambda r: r["calmar_mean"])
    best_sr = max(out, key=lambda r: r["sr_mean"])
    print("\n最优（均值 CAGR）:", best_cagr["key"], f"{best_cagr['cagr_mean']*100:.2f}%")
    print("最优（中位 CAGR）:", best_med["key"], f"{best_med['cagr_median']*100:.2f}%")
    print("最优（均值 Calmar）:", best_calmar["key"], f"{best_calmar['calmar_mean']:.3f}")
    print("最优（均值 Sharpe）:", best_sr["key"], f"{best_sr['sr_mean']:.3f}")


if __name__ == "__main__":
    main()
