from pathlib import Path

readme = Path("README.md")
text = readme.read_text(encoding="utf-8")

if "## 附录 E" not in text:
    text = text.rstrip() + '''

---

## 附录 E 成交分析（回测结果固定项）

回测结果里固定展示三块，全部由 `POST /backtest/run` 的 `trade_analysis` 字段提供：

| 字段 | 内容 |
|---|---|
| `trade_analysis.stats` | 笔数、胜率、均值/中位、标准差、P5/P25/P75/P95、平均赢/平均亏、盈亏比、总盈亏 |
| `trade_analysis.histogram` | 13 个固定区间的每笔收益分布（≤−10%、…、≥+20%） |
| `trade_analysis.best_trade` / `worst_trade` | 最好/最差一笔的「交割单」：代码、买入/卖出日期与价格、数量、金额、费用、盈亏、收益、出场原因 |
| `trade_analysis.sample` | 最近 50 笔回合，便于前端调试 |

规则：
- 回合（round trip）按 **FIFO 配对**买卖成交还原，收益按「扣费后卖出金额 ÷ 含费买入成本 − 1」计算，因此和净值口径一致。
- 部分卖出也能正确配对（同一笔买入可拆成多个回合）。
- 数量/价格异常（≤0）的成交会被跳过，不会让接口 500。
'''
    readme.write_text(text, encoding="utf-8")

contract = Path("CONTRACT.md")
ctext = contract.read_text(encoding="utf-8")
if "### 9.7 成交分析块" not in ctext:
    ctext = ctext.rstrip() + '''

### 9.7 成交分析块（trade_analysis）

`POST /backtest/run` 的响应新增顶层字段 `trade_analysis`，与 `metrics` 平级，**所有策略都有**：

```json
{
  "stats": {"trades": 250, "wins": 80, "losses": 170, "win_rate": 0.32,
            "avg_return": 1.85, "median_return": -1.2, "std_return": 6.4,
            "best_return": 28.6, "worst_return": -19.8,
            "p05": -12.1, "p25": -4.2, "p75": 3.9, "p95": 12.4,
            "avg_win": 8.2, "avg_loss": -3.1, "profit_factor": 1.27, "total_pnl": 123456.7},
  "histogram": [{"label": "≤ −10%", "from": -100.0, "to": -10.0, "count": 12}, "..."],
  "best_trade": {"code": "300750.SZ", "entry_date": "20240105", "exit_date": "20240122",
                 "entry_price": 1.23, "exit_price": 1.58, "quantity": 1000,
                 "cost": 1235.0, "proceeds": 1576.3, "pnl": 341.3,
                 "return_pct": 27.6, "fee": 4.1, "exit_reason": "ma_break"},
  "worst_trade": {"...": "同上结构"},
  "sample": ["最近 50 笔回合"]
}
```

约束：
- 收益按 FIFO 配对、**扣费后**计算，`return_pct` 单位是百分数（`12.3` 表示 +12.3%）。
- `profit_factor` 在无亏损回合时为 `null`（不是 `Infinity`，避免 JSON 非法）。
- 空成交时返回 `stats.trades = 0`、`best_trade = null`，前端隐藏面板而不是报错。
- 不要改字段名：前端 `renderTradeAnalysis()` 依赖 `stats/histogram/best_trade/worst_trade`。
'''
    contract.write_text(ctext, encoding="utf-8")

print("docs patched")
