"""CLI: generate (or re-generate) today's 0AMV signal.

Examples
--------
    python scripts/operations/daily_signal.py                 # 用最新一根 K 线
    python scripts/operations/daily_signal.py --as-of 2026-11-27
    python scripts/operations/daily_signal.py --json          # 机器可读

The same code path is used by the scheduled job (``app/signals/scheduler.py``)
and by ``POST /signals/run``, so the CLI is a faithful preview of the service.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script  # noqa: E402

ROOT = project_root_for_script(__file__)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.signals.service import run_daily  # noqa: E402


def _pct(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{float(value) * 100:+.2f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description="0AMV 每日信号")
    parser.add_argument("--as-of", default=None, help="截至日期（默认最新交易日）")
    parser.add_argument("--price-code", default=None)
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    parser.add_argument("--no-save", action="store_true", help="只算不落盘")
    args = parser.parse_args()

    kwargs = {}
    if args.price_code:
        kwargs["price_code"] = args.price_code
    if args.no_save:
        from app.signals.service import compute_signal

        record = compute_signal(args.as_of, **kwargs)
    else:
        record = run_daily(args.as_of, **kwargs)

    if args.json:
        print(json.dumps(record, ensure_ascii=False, indent=2, default=str))
        return 0

    pos = record["position"]
    sig = record["signal"]
    order = record["next_order"]
    print("=" * 72)
    print(f"0AMV 每日信号  {record['as_of']}  （{record['price_code']}）")
    print("-" * 72)
    state = "持仓中" if pos["in_position"] else "空仓"
    print(f"状态      {state}    动作：{record['action_text']}")
    if record["reason_text"]:
        print(f"理由      {record['reason_text']}")
    if pos["in_position"]:
        print(
            f"成本      {pos['entry_price']:.4f}（{pos['entry_date']} 买入，"
            f"已持有 {pos['holding_days']} 个交易日）"
        )
        print(
            f"现价      {pos['close']:.4f}   浮动 {_pct(pos['unrealized_return'])}   "
            f"峰值 {pos['peak_price']:.4f}  距峰值 {_pct(pos['peak_drawdown'])}"
        )
    print("-" * 72)
    print(
        f"0AMV     今日 {_pct(sig['amv_pct'] / 100 if sig['amv_pct'] is not None else None)}"
    )
    print(f"         两日累计 {sig['amv_two_day']:+.2f}%    MA10 {sig['ma']/1e12:.3f} 万亿")
    print(f"         今日位置 {'跌破 MA10' if sig['ma_broken'] else '在 MA10 之上'}")
    print(
        f"入场信号 {'满足' if sig['entry_signal'] else '未触发'}；"
        f"峰值止损 {'已触发' if sig['peak_stop_hit'] else '未触发'}；"
        f"0AMV 止损 {'已触发' if sig['amv_stop_hit'] else '未触发'}"
    )
    if order:
        print(f"下一交易日  开盘 {order['side']}（{order['reason_text']}）")
    else:
        print("下一交易日  无挂单")
    print("-" * 72)
    print(f"数据      {record['data']['message']}")
    rec = record["reconcile"]
    print(
        f"账本      模型{'持仓' if rec['model_in_position'] else '空仓'} / "
        f"你{'持仓' if rec['ledger_in_position'] else '空仓'} → "
        f"{'一致' if rec['match'] else '不一致，需要核对'}"
    )
    print("=" * 72)
    if not args.no_save:
        print(f"已写入 results/signals/{record['as_of']}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
