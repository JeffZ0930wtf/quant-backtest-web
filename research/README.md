# research —— B1 + 0AMV 策略的研究记录

这里是 `app/strategy/b1_gate.py` 那套策略在定型过程中的实验脚本、结果数据和图表。
**不是**运行平台的必要文件，删掉不影响服务；保留它们是为了让每个结论都能被重跑和复核。

## 目录

```
research/
├── scripts/    实验脚本（网格、归因、诊断），每个都能独立跑
├── charts/     画图脚本（PIL 手绘，输出到 figures/）
├── results/    脚本产出的 CSV / JSON（结果就在仓库里，不必重跑也能看数）
├── figures/    最终图表 PNG（README 里引用的那几张）
└── patches/    一次性代码补丁脚本（历史存档，不要重跑）
```

## 实验索引

| # | 实验 | 脚本 | 产物 | 结论 |
|---|------|------|------|------|
| 1 | 巨量长影线信号是否有效 | `scripts/fwd_check.py`、`scripts/check_shadow.py` | 终端输出 | 阴线后 5/10/20 日 −1.97%/−2.31%/−1.80%（胜率 37%），阳线 −2.13%/−1.49%/−1.50%——信号真，但稀有（每千根 2.2 次） |
| 2 | 出场规则 v1（减半） | `scripts/grid_shadow.py`、`grid_shadow_recent.py` | `grid_shadow*`（早期，未入库） | 7 只档 +125.6% vs 关闭 +114.5%，近三年基本打平 |
| 3 | 出场规则 v2（阴线减到 1/3、阳线三档、两日确认） | `scripts/grid_shadow_v2.py`、`grid_v2_recent.py` | `results/grid_v2*.csv`、`figures/chart_shadow_v2.png` | 窄判定 7 只最优（年化 9.4%），宽判定回撤更浅；触发仍稀有 |
| 4 | 白线减 1/3 + 新 B1 补回 + 黄线清仓（v3） | `scripts/grid_white_trim.py`、`grid_white_trim_low.py` | `results/white_trim_*.csv`、`figures/chart_white_trim_all.png` | 3 只以上年化 22.9~26.1%（近三年），但全历史每档比 v2 低 0.1~1.3pp；换手翻倍（7 只档 741→1905 笔） |
| 5 | 3 只的「年化优势」是不是抽样偏差 | `scripts/grid_s100.py`、`sum_seeds.py` | `results/s100_raw.csv`、`s100_summary.csv`、`figures/chart_s100.png` | **是**。100 个种子后 3 只均值只有 1.43%（中位 0.07%、51% 为正），7~9 只才是稳定区间 |
| 6 | 前复权 + J<13 重测 | `scripts/build_panel_qfq.py`、`grid_v2j_qfq.py` | `results/v2j_qfq_*.csv`、`figures/chart_v2j_qfq.png` | 形状从「7 只见顶」变成单调递增到 10 只（4.72%），近三年 26.9% |
| 7 | 真实成本 + 12/15/20 只 | `scripts/grid_cost_pos.py` | `results/cost_pos_*.csv`、`figures/chart_cost_pos.png` | 全历史 10 只 4.14%、12 只 5.26%、20 只 5.33%（平台化）；近三年 15 只见顶 28.7%、20 只回落 26.2% |
| 8 | 关掉大阴线清仓、0AMV 出清即清仓 | `scripts/grid_amv_liq.py`、`why_gap2.py` | `results/amv_liq_*.csv` | 修复「0AMV 只挡新仓不清仓」后：12 只年化 5.26%→**8.39%**、回撤 −64.3%→**−40.0%**；闸门关闭仍持仓的日子占 45%、日均 −0.130% |
| 9 | 出清提速方向（当日/开盘/破 MA5 减半） | `patches/patch_speed.py` | `results/speed_*.csv` | 开盘清最差（6.40%）；破 MA5 减半夏普最高（0.602）；默认仍用「次日收盘全清」 |
| 10 | 破 MA10 减半替代全清 | `patches/patch_trim10.py` | `results/trim_raw.csv` | 减半版 7.32%/回撤 −36.0%，但仓位反而更高（38.8% vs 33.7%），不如全清 |
| 11 | 回撤到底从哪来 | `scripts/dd_attrib2.py`、`print_dd.py` | `results/dd_attr.json`、`dd_equity.json`、`figures/chart_dd.png` | 唯一大回撤 2015-06→2024-09（−74.4%、2263 天）：Beta 解释 −30pp，残差 −44pp 是选股与换手；1081 笔破黄线中位 −2.66%、76% 亏钱 |
| 12 | v4 定型曲线 | `scripts/dump_v4.py`、`charts/chart_v4.py` | `results/v4_curve.json`、`figures/chart_v4_curve.png` | seed 42：年化 7.88%、回撤 −43.4%、夏普 0.55、1517 笔；100 种子均值 8.39%/−40.0% |

## 关键数字（v4，12 只，真实成本，前复权，J<13）

- 100 个随机种子：年化均值 **8.39%**、回撤均值 **−40.0%**、夏普 0.572、平均仓位 33.7%
- 单次回测区间：−10% ~ +18%（年化），所以任何单条曲线都要放在「100 次的分布」里看
- 仓位档位：10 只 8.51%、12 只 8.39%、15 只 7.96%（回撤依次 −42.1 / −40.0 / −39.1）
- 收益来源：极少数大赢家（阳线破 5 日线离场 14 笔均值 +49.3%），绝大多数交易是磨损（破黄线 1081 笔、中位 −2.66%）

## 怎么复现

脚本依赖服务器上的 `data/`（约 2.1 GB，不进仓库）和 `data/screen/b1_daily.parquet` 面板。
在仓库根目录下：

```bash
# 重建面板（前复权 + J<13，约 60 秒）
python research/scripts/build_panel_qfq.py

# 跑一个网格（100 个种子 × 若干仓位档，几十分钟）
python research/scripts/grid_cost_pos.py

# 画图（只用 results/ 里的 CSV，秒级）
python research/charts/chart_cost_pos.py
```

`patches/` 里的脚本是当时改代码用的，**已经合并进 `app/`，重跑没有意义**，只作历史记录。

## 口径提醒

- 价格统一前复权（`adj_factor / 最新值`），分红再投资已包含在内
- 成本：佣金万 0.8 + 过户费万 0.1 双边；印花税卖出端 2023-08-28 前千 1、之后万 5
- 出场成交假设：0AMV 出清信号在**次日收盘**执行；4% 峰值回撤是盘中触发
