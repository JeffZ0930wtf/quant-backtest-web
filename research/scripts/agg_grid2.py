"""按止损 × 持仓只数二维汇总。"""

from __future__ import annotations

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path


def load(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def cell(items):
    cagrs = [i["cagr"] for i in items]
    mdds = [i["max_drawdown"] for i in items]
    return {
        "n": len(items),
        "cagr_mean": st.mean(cagrs),
        "cagr_median": st.median(cagrs),
        "cagr_min": min(cagrs),
        "cagr_max": max(cagrs),
        "mdd_mean": st.mean(mdds),
        "sr_mean": st.mean(i["sharpe"] for i in items),
        "calmar_mean": st.mean(i["calmar"] for i in items),
        "win_mean": st.mean(i["win_rate"] for i in items if i.get("win_rate") is not None),
        "positive": sum(1 for c in cagrs if c > 0),
    }


def main() -> None:
    rows = load(Path(sys.argv[1]))
    groups = defaultdict(list)
    for row in rows:
        groups[(row["max_positions"], row["stop_loss"])].append(row)
    stops = sorted({k[1] for k in groups})
    positions = sorted({k[0] for k in groups})

    for stop in stops:
        print(f"\n=== stop_loss = {stop}% ===")
        print(f"{'只数':>4} {'CAGR均':>8} {'CAGR中':>8} {'最差':>8} {'最好':>8} "
              f"{'MDD均':>8} {'SR均':>6} {'Calmar':>7} {'胜率':>6} {'正':>4}")
        best = None
        for pos in positions:
            items = groups[(pos, stop)]
            c = cell(items)
            print(f"{pos:>4} {c['cagr_mean']*100:>7.2f}% {c['cagr_median']*100:>7.2f}% "
                  f"{c['cagr_min']*100:>7.2f}% {c['cagr_max']*100:>7.2f}% "
                  f"{c['mdd_mean']*100:>7.2f}% {c['sr_mean']:>6.3f} {c['calmar_mean']:>7.3f} "
                  f"{c['win_mean']*100:>5.1f}% {c['positive']:>2}/{c['n']}")
            if best is None or c["cagr_mean"] > best[1]["cagr_mean"]:
                best = (pos, c)
        print(f"-> 该档最优只数 = {best[0]}，均值 CAGR {best[1]['cagr_mean']*100:.2f}%，"
              f"MDD {best[1]['mdd_mean']*100:.2f}%，SR {best[1]['sr_mean']:.3f}")

    # 全局最优
    ranked = []
    for key, items in groups.items():
        c = cell(items)
        ranked.append((key, c))
    by_cagr = max(ranked, key=lambda kv: kv[1]["cagr_mean"])
    by_calmar = max(ranked, key=lambda kv: kv[1]["calmar_mean"])
    by_min = max(ranked, key=lambda kv: kv[1]["cagr_min"])
    print("\n=== 全局 ===")
    print(f"均值 CAGR 最优: 止损 {by_cagr[0][1]}% × {by_cagr[0][0]} 只 -> "
          f"{by_cagr[1]['cagr_mean']*100:.2f}% (MDD {by_cagr[1]['mdd_mean']*100:.2f}%)")
    print(f"Calmar 最优:   止损 {by_calmar[0][1]}% × {by_calmar[0][0]} 只 -> "
          f"Calmar {by_calmar[1]['calmar_mean']:.3f} (CAGR {by_calmar[1]['cagr_mean']*100:.2f}%)")
    print(f"最差情形最优:  止损 {by_min[0][1]}% × {by_min[0][0]} 只 -> "
          f"最差 {by_min[1]['cagr_min']*100:.2f}% (均值 {by_min[1]['cagr_mean']*100:.2f}%)")


if __name__ == "__main__":
    main()
