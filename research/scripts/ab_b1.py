"""对比：基准 vs 关掉「3 日不涨就走」。"""

from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from app.main import create_app

VARIANTS = {
    "base": {},
    "no_time_stop": {"hold_days": 999},
}


def main() -> int:
    client = TestClient(create_app())
    for name, params in VARIANTS.items():
        started = time.time()
        response = client.post(
            "/backtest/run",
            json={
                "strategy": {"name": "b1-gate", "params": params},
                "universe": ["all"],
                "start_date": "20161104",
                "end_date": "20261201",
                "initial_cash": 1000000.0,
            },
        )
        data = response.json()
        metrics = (data.get("metrics") or {}) if response.status_code == 200 else {}
        payload = data.get("payload") or {}
        print(
            name,
            json.dumps(
                {
                    "status": response.status_code,
                    "total_return": metrics.get("total_return"),
                    "cagr": metrics.get("cagr"),
                    "mdd": metrics.get("max_drawdown"),
                    "sharpe": metrics.get("sharpe"),
                    "calmar": metrics.get("calmar"),
                    "exposure": metrics.get("exposure"),
                    "trade_count": metrics.get("trade_count"),
                    "win_rate": metrics.get("win_rate"),
                    "avg_trade_return": metrics.get("avg_trade_return"),
                    "exit_breakdown": payload.get("exit_breakdown"),
                },
                ensure_ascii=False,
            ),
            "elapsed",
            round(time.time() - started, 1),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
