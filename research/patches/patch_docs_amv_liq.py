from pathlib import Path

root = Path.home() / "private/qbw"
readme = root / "README.md"
text = readme.read_text(encoding="utf-8")

BLOCK = """
## 26.8 0AMV 出清信号：只挡新开仓 ≠ 清仓（2026-12-03 修正）

原来的 `gate` 语义是**闸门**：0AMV 收盘跌破 MA10 或单日 ≤ −2.3% 时只禁止新开仓，**已有持仓继续按个股规则（破黄线/止损/影线）走**。这就是 −74% 回撤的主要来源之一——0AMV 早就喊停，票还在手里。

新增参数 `amv_liquidate`（**默认 True**）：昨日出现 0AMV 出清信号 → 今日收盘全部清仓（无未来函数），此后直到新的入场信号出现前不再开仓。传 `amv_liquidate=False` 可回到旧行为。

10/12/15 只 × 100 个子（真实成本 + J<13 + 前复权）：

| 窗口 | 只数 | 旧（只挡新仓） | 新（清仓） | 旧回撤 | 新回撤 | 旧夏普 | 新夏普 |
|---|---|---|---|---|---|---|---|
| 全历史 | 10 | 4.14% | **8.51%** | −67.7% | **−42.1%** | 0.29 | **0.56** |
| 全历史 | 12 | 5.26% | **8.39%** | −64.3% | **−40.0%** | 0.35 | **0.57** |
| 全历史 | 15 | 5.25% | **7.96%** | −63.8% | **−39.1%** | 0.36 | **0.57** |
| 近三年 | 10 | 26.6% | **30.2%** | −23.0% | **−19.6%** | 1.05 | **1.34** |
| 近三年 | 12 | 28.6% | **29.9%** | −21.4% | **−17.7%** | 1.15 | **1.43** |
| 近三年 | 15 | 28.7% | **29.6%** | −19.5% | **−15.2%** | 1.22 | **1.54** |

代价与细节：平均仓位 49%→34%，12 年触发 ~620 次清仓（约 52 次/年），成交笔数 +13%；胜率 26.9%→34.6%。
"""

if "## 26.8" not in text:
    readme.write_text(text.rstrip() + "\n" + BLOCK, encoding="utf-8")
    print("README updated")

contract = root / "CONTRACT.md"
ct = contract.read_text(encoding="utf-8")
line = ("- `b1-gate` 的 `amv_liquidate` 默认 `True`：0AMV 出清信号（跌破 MA10 或 ≤ −2.3%）→ 次日收盘全部清仓，"
        "直到新的入场信号前不开仓；`False` 时退化为「只挡新开仓」。\n")
if "amv_liquidate" not in ct:
    contract.write_text(ct.rstrip() + "\n" + line, encoding="utf-8")
    print("CONTRACT updated")
