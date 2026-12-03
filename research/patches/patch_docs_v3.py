"""追加 README §26 与 CONTRACT §14（v3 白线减仓规则）。"""

from pathlib import Path

QBW = Path.home() / "private" / "qbw"

readme = QBW / "README.md"
text = readme.read_text(encoding="utf-8")
anchor = "\n## §25"
if "§26" not in text:
    section = """
## §26 出场规则 v3：白线减 1/3 + 新 B1 补回 + 黄线清仓

v2 的黄线是「一破就全清」。v3 把它拆成两级：

| 触发 | 动作 | 参数 |
| --- | --- | --- |
| 收盘连续 2 天跌破白线（EMA10 二次平滑） | 卖掉当前仓位的 1/3 | `white_trim=True` |
| 减仓后本票重新出现在当日 B1 名单 | 把仓位补回开仓时的股数 | `readd_on_signal=True` |
| 补回后再次连续 2 天破白线 | 再减 1/3，如此循环 | — |
| 收盘连续 2 天跌破黄线（MA60） | 清掉该票全部仓位 | 固定行为 |

「连续 2 天」沿用 v2 口径：首日收盘破线、次日收盘仍在下方才算，次日收回则清零。

### §26.1 20 次种子均值（3~10 只，止损 11%，no-J 面板）

全历史 2014-04 ~ 2026-12：

| 只数 | v3 总收益 | v3 年化 | v3 回撤 | v3 补回次数 | v2 总收益 | v2 年化 | 差值 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3 | +105% | 4.5% | −68.9% | 162 | +104% | 4.2% | +0.2pp |
| 4 | +91% | 3.8% | −63.5% | 211 | +105% | 4.3% | −0.6pp |
| 5 | +79% | 2.9% | −65.6% | 259 | +105% | 4.2% | −1.3pp |
| 6 | +65% | 3.1% | −64.5% | 310 | +80% | 3.9% | −0.8pp |
| 7 | +67% | 3.5% | −64.9% | 371 | +87% | 4.5% | −1.1pp |
| 8 | +61% | 3.3% | −62.4% | 414 | +73% | 4.0% | −0.6pp |
| 9 | +52% | 2.7% | −65.3% | 450 | +73% | 3.7% | −1.0pp |
| 10 | +50% | 2.9% | −66.4% | 506 | +54% | 3.0% | −0.1pp |

近三年 2024-01 ~ 2026-12：v3 年化 24.6 / 24.4 / 23.7 / 22.9 / 24.7 / 26.1 / 25.7 / 25.0%，
v2 为 24.9 / 25.0 / 24.2 / 24.1 / 25.5 / 27.5 / 26.8 / 25.4%，回撤都在 −22.5% ~ −28.6%。

### §26.2 结论

1. **不增收益**：全历史 8 个仓位档里 7 个略降（−0.1 ~ −1.3pp），只有 3 只持平偏正。
2. **换手翻 2.5~3 倍**：7 只档成交笔数 741 → 1905，每回测多出 371 次补回。按双边万 0.8 + 千一印花，这部分摩擦本身就吃掉 1pp 上下。
3. **胜率略升**：32.5% → 33.9%（全历史）、39.0% → 39.5%（近三年），回撤基本不动。
4. **种子离散度远大于规则差异**：全历史 20 次种子的年化分布是 −6.8% ~ +19.0%，标准差 3.4~5.9pp，而 v3 与 v2 的均值差只有 0.1~1.3pp。**此前用 5 个种子跑出的「7 只 +225%」是抽样偏差**，20 次均值只有 +87%。
5. 建议：`white_trim` / `readd_on_signal` 保留为开关，默认按用户口径开启；但不要指望它提高收益，它的价值只在「破白线先减仓」的心理舒适度。
"""
    idx = text.find(anchor)
    if idx < 0:
        text = text.rstrip() + "\n" + section
    else:
        text = text[:idx] + section + text[idx:]
    readme.write_text(text, encoding="utf-8")
    print("readme ok")

contract = QBW / "CONTRACT.md"
ctext = contract.read_text(encoding="utf-8")
if "§14" not in ctext:
    block = """
## §14 白线减仓与补回（b1-gate v3）

- 参数：`white_trim: bool = True`、`readd_on_signal: bool = True`，与其余出场参数一并透传到 `run_b1_gate_backtest()`。
- 语义：`below_white >= 2` 时卖出 `floor(slot_shares/3/100)*100` 股（不足一手按全部剩余），随后 `below_white` 清零并置 `rearm=True`；当日 B1 名单再次出现该票时把仓位补回 `slot_shares`，成交后 `rearm=False`。
- 黄线仍是最高优先级清仓：`below >= 2` → `exit_why="ma_break"`，与白线减仓互不冲突（同日先减白线、再看黄线）。
- `exit_why` 取值新增 `white_trim`；结果 dict 新增 `readd_count`（补回次数），用于衡量换手代价。
- 记录：网格结果写入同一 `BacktestRunStore`，`scope={"grid": "white-trim-v3", "variant": "full|recent", ...}`，页面「回测记录」可用参数列筛选。
"""
    contract.write_text(ctext.rstrip() + "\n" + block, encoding="utf-8")
    print("contract ok")
