"""文档补丁：出场规则 v2 + 历史运行参数列/筛选。"""

from pathlib import Path

root = Path.home() / "private" / "qbw"

# ---------- README ----------
readme = root / "README.md"
text = readme.read_text(encoding="utf-8")
anchor = "## §"
# 追加到文件末尾的独立小节，避免打乱既有编号
add = """

## §24 b1-gate 出场规则 v2（巨量长影线）

判定「高位放巨量长上下影线」需要同时满足：最高价 ≥ `shadow_high_ratio`（默认 0.97）× 近 60 日最高、成交量 ≥ `shadow_vol_mult`（2.0）× MA20 量、振幅 ≥ `shadow_range_min`（6%）、上影与下影各 ≥ `shadow_shadow_min`（2%）、实体 ≤ `shadow_body_ratio`（0.45）× 振幅。

- **阴线**（含假阴真阳）：当天收盘减到 `shadow_bear_trim`（默认 0.6667，即卖 2/3，留 1/3），剩余 1/3 走「连续两天收盘跌破黄线」清仓。
- **阳线**：三档止盈——连续两天收盘跌破 5 日线减 1/3 → 连续两天跌破白线再减 1/3 → 连续两天跌破黄线清最后 1/3。
- **两天确认**：所有“破线”都要求连续两个交易日收盘在该线下方；一天跌破、次日收回不算。
- `big_drop`（放量大阴线清仓）默认改为 `0.0`＝关闭；需要时传 `-5.0` 打开。
- 参数一览：`shadow_exit` / `shadow_bear_trim` / `shadow_vol_mult` / `shadow_range_min` / `shadow_shadow_min` / `shadow_body_ratio` / `shadow_high_ratio`，`GET /strategy/b1-gate/parameters` 可读，页面参数面板可改。

窄判定＝上述默认值；宽判定＝量比 1.6、振幅 4%、影线 1.5%、实体 0.55、高位 0.95。

## §25 回测记录

- 页面「回测 → 历史运行」列出 `GET /backtests` 的全部记录，列含**参数**（网格记录显示「shadow-v2 · 窄判定 · 7只 · seed42」），可左上角筛选框按策略/判定/代码过滤，最多展示 500 条。
- 网页上点「运行回测」走 `POST /backtest/run`，成功/失败都会落库；脚本批量跑的网格同样写入 `BacktestRunStore`，所以和页面记录混在一起、可直接点开看净值曲线。
- 网格记录只存 `metrics` + 采样后的 `equity_curve`，`trades` 为空（避免 240 条记录撑爆磁盘）。
"""
text = text.rstrip() + add
readme.write_text(text, encoding="utf-8")
print("README ok")

# ---------- CONTRACT ----------
contract = root / "CONTRACT.md"
text = contract.read_text(encoding="utf-8")
add = """

## §13 出场规则与回测记录（2026-12 增补）

- `b1-gate` 的 `big_drop` 默认 `0.0`（关闭）；负值才启用。
- 新增 `shadow_bear_trim`（默认 0.6667）。阴线减仓比例＝该值；阳线固定三档 1/3。
- 破线判定统一为「连续两个交易日收盘在该线下方」，`stage` 只前进不后退。
- `GET /backtests` 的每条 summary 增 `scope` 字段（原样返回创建时写入的 scope），页面用它渲染「参数」列。
- `BacktestRunStore.list()` 默认上限由 100 提升到 500。
"""
text = text.rstrip() + add
contract.write_text(text, encoding="utf-8")
print("CONTRACT ok")
