> 历史资料：保留原始记录。当前目录、部署方式和有效接口约定请从 [项目入口](../../README.md) 查阅。

# quant-backtest-web（本地可用版）

本地部署的 A 股回测服务：数据落盘 → 撮合回测 → 绩效评估 → 网页可视化。
本仓库在原项目骨架（FastAPI + parquet/DuckDB + 原生前端）上补齐了**能真实用的回测器**：
交易成本、复权、可交易性、整手、绩效口径全部落地，并用一套自研 0AMV 策略做过
逐笔对拍（与独立参考引擎 2445 行净值 **0 差异**）。

---

## 1. 快速开始

```powershell
cd qbw
C:\Users\developer\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe scripts\serve.py --port 8000
```

打开 <http://127.0.0.1:8000/app>。

首次使用若 `data/` 为空，先拉数据（需要 tushare token，见 §7.3）：

```powershell
python scripts/build_warehouse.py --universe demo
python scripts/build_asset_names.py     # 生成 data/asset_names.json（中文名 + 拼音 + 首字母）
```

跑测试：

```powershell
$env:TMP="$PWD\_tmp2"; $env:TEMP=$env:TMP
python -m pytest -q tests -p no:cacheprovider
# 413 passed
```

---

## 2. 页面能做什么（六个工作区）

| 工作区 | 能力 |
|---|---|
| 行情 | 个股/指数/ETF 日线 K 线 + 多副图（成交量/成交额/MACD/KDJ/**0AMV 日 K**/自定义）+ 主图叠加（MA/BOLL/自定义）；**不用填日期**，进来就按「3M/6M/1Y/3Y/全部」出图，可滚轮缩放、拖拽平移；标的框支持中文名/拼音/首字母联想 |
| 回测 | **单标的和组合共用一个工作区**：选策略 + 改参数（中文含义、括号内保留参数 ID、枚举参数下拉、数值可填小数）+ 16 项指标卡 + 净值/回撤图（可切换区间、滚轮/按钮缩放、可叠加同期指数）+ 成交明细 + 历史运行；标的栏按策略声明（手动输入 / 由参数派生 / 固定），回测时间与初始资金为全局字段，复权默认前复权；可把改好的参数「另存为我的策略」；「今日信号」卡片暂时下线，`/signals/*` 接口保留 |
| 策略 | 网页里直接写 Python 策略：带行号的编辑器、保存即编译校验、运行即回测（见 §11） |
| 选股 | 表达式 DSL + 股票池/板块过滤 + B1 等具名规则；异步作业带进度，结果可一键生成策略模板（见 §14） |
| 数据 | 数据状态、**已入库标的起止区间**、区间覆盖检查、同步记录、**立即更新**（最近一次结果见 `/data/last-update`，见 §15） |
| 设置 | health + 数据状态；**Tushare token 的读写/连通性测试、定时任务开关**（见 §7） |

后端接口文档：<http://127.0.0.1:8000/docs>。

---

## 2.1 图表：自动区间、缩放拖动、自定义指标

### 2.1.1 不用再填日期

行情页打开即出图。区间按钮 **3M / 6M / 1Y / 3Y / 全部** 对应后端 `POST /chart/data` 的 `bars` 字段（63 / 126 / 250 / 750 / 不传），默认 1Y。

- 换标的、切复权、勾副图、改 MA/BOLL 都会**自动重载**（120ms 防抖），不用再点“加载”。
- 想精确指定区间时，展开「精确区间（可选）」填起止日期；**两个都填**才生效，只填一个仍走区间按钮。
- 切换工作区再回来，不会重新拉数据，只把图重新适配到容器大小。

后端语义（重要）：`bars` 是**“返回最后 N 根”**，指标仍然在**完整历史**上算完再截尾，所以 `MA(close,60)` 在窗口第一根就有值，不会开头空一段。响应 `meta` 里 `total_bars`（本地总根数）/`bars_returned`（本次返回）/`bars_requested` 三个字段可以核对。

### 2.1.2 缩放拖动

- 滚轮缩放、按住拖拽平移是 lightweight-charts 自带能力，**所有副图与主图时间轴联动**（`syncChartGroup` 支持任意张图互相同步，不是原来两张）。
- 「复位视图」按钮（`#market-fit`）把区间拉回全览。
- 回测页净值图额外提供「＋ / － / 复位」按钮（`#bt-zoom-in` / `#bt-zoom-out` / `#bt-zoom-reset`）：滚轮向上放大、向下缩小，双击图内复位；缩放会同步到回撤图。
- 净值图右上「叠加指数」下拉（`#bt-equity-overlay`）可选 7 个宽基指数（中证2000 / 中证500 / 沪深300 / 中证1000 / 上证指数 / 创业板指 / 上证50），按**净值起点归一**画金色线，看同期相对强弱；切换区间后按新区间重新归一。

### 2.1.3 自定义指标（表达式 DSL）

主图叠加与副图都用同一套表达式。副图的表现方式和成交量完全一样：每个副图是一个独立小图，共用时间轴。

| 项 | 说明 |
|---|---|
| 位置 | `overlay` = 主图叠加（价格轴）；`pane` = 另开副图（独立轴） |
| 表达式 | 列名 `open/high/low/close/volume(/vol)/amount`，参数名直接写数字 |
| 函数 | `MA/EMA/SMA/STD/HHV/LLV/SUM/REF/ROC/ABS/MAX/MIN/LOG/SQRT/SIGN` |
| 限制 | 表达式 ≤400 字符；窗口参数 1..500；最多 8 个自定义指标 |
| 保存 | 存在浏览器 `localStorage`（`qbw.customIndicators.v1`），换浏览器不通用 |

示例：

```text
close/MA(close,60)-1                 # 60 日乖离率（主图）
(close-LLV(low,9))/(HHV(high,9)-LLV(low,9))*100   # KDJ 的 RSV（副图）
volume/MA(volume,20)                 # 量比（副图）
ROC(close,10)                        # 10 日涨幅（副图）
```

内置「常用」按钮：乖离率、ROC 10、量比 20、振幅，点一下填进表单再改。

解析器是手写的词法+递归下降，**不用 `eval`**：`__import__('os')`、`close ** 2`、未知列名、窗口越界都会被拒并返回中文报错。单个指标算错不会拖垮整张图，只在 `warnings` 里留一条。

### 2.1.4 这套交互适配到哪、适配到哪不合适

| 地方 | 做什么 | 为什么 |
|---|---|---|
| 行情 | 自动区间 + 多副图 + 自定义指标 + 缩放拖动 | 有标的、有 K 线，指标有定义 |
| 回测（单标的 / 组合） | 净值/回撤图加 **区间切换**（全部/近3年/近1年/近半年）、滚轮/按钮缩放、同期指数叠加 | 没有“标的”可输入，也没有 K 线，所以**不接指标叠加**；指数叠加只取收盘价并按净值起点归一 |
| 信号 / 成交明细 / 选股结果 | **不动**，保持表格 | 它们是明细表，不是时间序列；硬套图表只会更难读 |

### 2.1.5 0AMV 副图是「日 K」不是折线

勾选副图「活跃市值 0AMV」后，画的是 K 线，数据取 `GET /amv/series` 的 `points[].value`（除以 1e12，单位**万亿**）：

- **开 = 前一交易日的 0AMV，收 = 当日的 0AMV**；`high = max(开, 收)`、`low = min(开, 收)`。0AMV 一天只有一个汇总值，没有盘中高低点，所以**没有影线**，颜色只表达当日涨跌（涨红 `#ff6b7f` / 跌绿 `#3ddc97`）；序列第一根开=收，是个十字。
- 灰线是 `points[].ma`（默认 `MA10`），同一单位万亿。
- 副图标题固定写出文案，例如：`0AMV 日K 开=前收 收=当日（无影线） · 1.43 万亿 · MA10 · 当日 -1.06%`。

这样副图和主图 K 线用同一套视觉语言；但**不要**把它当真实 OHLC 去算依赖影线的技术指标（影线恒为 0）。

### 2.1.6 回测表单：全局字段、下拉参数与按策略声明的标的

回测页只把**回测时间（开始/结束日期）**和**初始资金**作为所有策略共用的全局字段；**复权**是行情序列口径（默认前复权 `qfq`），也放在全局，不随策略变化；**标的与其余参数都由所选策略声明**，统一放在「策略设置」卡片里。

- 标的：`GET /strategies` 的 `ui.universe.mode` 决定三选一：
  - `input`：用户手填。`buy-and-hold` / `ma5-cross` 默认 `etf:512100.SH`；`b1-gate` / `b1-gate-v5` 默认空且必填，标签是「股票池（B1 名单从中选股）」——B1 名单逐日变化，这里填候选股票池，回测会加载它们的日线，留空无法回测。
  - `derived`：由策略参数派生并只读。`amv-0amv` / `amv-scale` 从 `price_code` 派生；`amv-v5-portfolio` 从 `sleeves` 派生。映射：`idx2000=index:932000.CSI`、`idx500=index:000905.SH`、`idx300=index:000300.SH`、`etf512100_qfq=etf:512100.SH`、`etf510300=etf:510300.SH`、`etf510500=etf:510500.SH`；无法识别时回退 `etf:512100.SH`。
  - `fixed`：策略把标的写死在 `ui.universe.assets`，前端只读展示；当前内置策略未使用，保留给后续策略。
- 切换策略时，输入类策略的标的会按策略分别保存草稿；切到派生/固定策略，标的栏置灰并显示「策略实际标的：…（由参数 … 决定，此栏只读）」；切回输入类策略恢复原草稿。
- 后端 `POST /backtest/run`：`strategy.universe` 优先于旧的顶层 `universe`（仅 `input` 策略）；`derived` / `fixed` 会忽略请求里的标的，按策略声明解析。空标的的 `input` 策略返回 400「策略 X 需要标的：请在策略设置里填写至少一个标的」。
- 初始资金：后端把顶层 `initial_cash` 注入所有内置策略（dataclass 的 `initial_cash` 字段），`GET /strategies` 的 `parameters` 已过滤掉 `initial_cash`；高级 JSON 参数里也不能再覆盖它。
- 参数控件：枚举参数（`rebalance`、`rebound`、`cost_model`、`amv_exit_timing`、`amv_exit_mode`）由 `ui.parameters.<key>.options` 渲染成下拉；布尔参数渲染成「是 / 否」；未知参数仍按文本输入。
- 复权默认 **前复权 `qfq`**（`none` / `qfq` / `hfq` 可切换），`POST /backtest/run` 省略 `adjust` 时也是 `qfq`。
- 数值参数统一 `step="any"`，`cost_bps` 可以填 `0.8`（万 0.8）这类小数；以前按默认值是否整数生成 `step=1`，浏览器原生校验会把 0.8 判成非法值。
- 参数改好后可以点「另存为我的策略」，生成一份可编辑的 Python 策略文件，见 §2.1.7。

### 2.1.7 另存为我的策略：预设已经并入普通策略

「另存为」不再写 `strategies/presets.json`，而是在 `strategies/<key>.py` 生成一个普通的 `PresetStrategy` 子类。它和手写策略一样出现在「策略」工作区的「我的策略」列表和回测页下拉里，有完整源码，可以直接编辑、保存、校验、运行、删除；不再有「预设」这一层区分。

1. 在「策略设置」里选一个内置策略，改参数（以及 `input` 策略的标的）；点「另存为我的策略」，输入名称（1~40 字）。
2. 保存成功后自动选中「我的 · 名称」并留在当前页；参数、标的、枚举下拉都按快照回显。
3. 到「策略」工作区能看到同一张卡片，点开就是生成的文件，例如：

```python
from app.strategy.api import PresetStrategy


class Preset_amv_v5_portfolio_a27767(PresetStrategy):
    key = "amv_v5_portfolio_a27767"
    label = "AMV v5 多指数组合 副本"
    description = "基于内置策略 amv-v5-portfolio 的我的策略；..."
    base = "amv-v5-portfolio"
    params = {"sleeves": "idx500:1", "rebalance": "daily", ...}
    universe = []
```

4. 可以改 `params`、`base`，也可以把类改成普通 `Strategy` 写逐日逻辑；保存前会编译校验。`PresetStrategy` 的 `on_bar()` 不会逐日执行，回测时整段调用 `base` 内置策略；验证接口会返回这条警告，并且不做合成行情预览。
5. 删除在「策略」工作区的删除按钮；只删 `strategies/<key>.py`，不影响内置策略和历史回测记录。

接口：

```json
// GET /strategies：strategies 是内置，user 是我的策略（含 base/universe；有 base 时带 ui）
{"strategies": [...], "user": [{"key": "amv_v5_portfolio_a27767", "label": "...", "base": "amv-v5-portfolio",
                                "universe": [], "params": {...}, "ui": {...}}]}

// POST /strategies
{"label": "我的 v5", "base": "amv-v5-portfolio",
 "params": {"sleeves": "idx500:1"}, "universe": []}
// -> {"ok": true, "strategy": {...}}

// DELETE /strategies/{key}
```

- `base` 必须是 `has_strategy()` 认可的内置策略；`params` 会用基础策略的 `get_strategy(base, params)` 校验，非法键 400。源码保存的是**完整参数快照**（不含 `initial_cash` / `name`）。
- 回测时 `strategy.name` 直接写用户策略 key（不再有 `preset:` 前缀）；`strategy.params` 仍可在请求里临时覆盖源码里的同名参数。
- `input` 策略包装的 `universe` 保存在源码里；请求没传 `strategy.universe` / 顶层 `universe` 时用它。`derived` / `fixed` 仍由参数或 `ui.universe` 解析。
- 旧 `strategies/presets.json` 中的预设已迁移成普通策略文件，之后不再有预设/自定义之分。

---

## 3. 回测器做了什么（相对原骨架的补齐）

原骨架的时序契约是对的（信号只用 t−1 及以前、t 日开盘成交），但**执行现实性全缺**。这次补齐：

| 项 | 实现 |
|---|---|
| 交易成本 | `app/backtest/costs.py`：佣金 0.8bp（万分之 0.8，最低 5 元）+ 印花税 5bp（仅卖出）+ 滑点 2bp |
| 复权 | 默认前复权 `qfq`；`hfq = raw × adj_factor`、`qfq = raw × adj / adj[-1]`，历史查询额外返回 `raw_close` |
| 可交易性 | 停牌（volume ≤ 0）跳过；一字板（high == low 且涨跌幅 ≥ 9.5%）拦截；无 H/L 的数据不做一字板判断 |
| 整手 | `qty = floor(可用资金 / (价格×(1+成本)) / 100) × 100`，不再出现 37.4182 股 |
| 绩效口径 | `app/backtest/metrics.py`：CAGR/波动/Sharpe/Sortino/Calmar/暴露/换手/胜率/盈亏比，**MDD 统一为负数** |
| 性能 | 去掉每根 bar 的 `data.iloc[:i].copy()`，改成视图 + numpy 数组，O(n²) → O(n) |
| 一致性 | 引擎、示例策略、组合回测、0AMV 策略共用同一套 `compute_metrics` 与 `TradeCost` |

---

## 4. 0AMV 策略（金标准回归）

`amv-0amv` 是把 `../amv_bt/backtest2.py` 的状态机逐行移植过来的：

- 入场：0AMV 两日累计涨幅 ≥ 4% 且当日 ≥ 2% → 当日 14:50（用收盘价代理）买入
- 出场（优先级）：0AMV 单日 ≤ −2.3%（当日收盘）→ 破 MA10（次日开盘）→ 持仓峰值回撤 4%（盘中）
- 成本 2bp/边，同日止损后不再进场

中证1000ETF（512100.SH），2016-11-04 ~ 2026-11-30：

| 指标 | 值 |
|---|---|
| 总收益 | **+343.9%** |
| 年化 | **16.61%** |
| 最大回撤 | **−14.83%** |
| Sharpe / Calmar | 1.29 / 1.12 |
| 成交 | 75 笔，胜率 52%，持仓占比 26% |

这条已被钉成回归用例 `tests/test_golden_amv_api.py`：任何改动撮合、成本、出场顺序
只要把它弄坏，测试立刻红。

> 价格口径：`params.price_source="auto"`（默认）优先用 `../amv_bt/data/*.csv` 的东财前复权序列，
> 与上面数字完全一致；显式传 `"warehouse"` 才用仓库内 tushare 复权数据（CAGR 约 15.7%，
> 差异来自复权基准，不是策略逻辑）。`payload.price_source` 会告诉你这次实际用了哪套。

**0AMV 序列现在覆盖 1990-12-19 ~ 2026-12-04，共 8,778 个交易日**，生产读取
`amv_bt/data/amv_partial.npy` + `amv_bt/data/calendar.json`。2026-12-07 按指南针活跃市值
146,953 亿元（11:30，-0.61%）把**整条序列**乘 `1.0581049393342041` 重标定：2014-04-01
及以后的 3,084 天**日涨跌幅逐值不变**，绝对水平统一到指南针口径（12-04 = 147,854.91 亿元）；
金标准回归的收益、回撤、成交都不受影响。

2014 年以前的前段是用本地 `data/stock/daily_basic` 按 `amv_bt/ts_amv.py` 的公式重建的
（原始结果留在 `amv_bt/data/amv_pre2014_raw.csv`），只取日收益、先以旧 2014-04-01 首值
`138,896,933,035` 为锚缩放（系数 0.0661773），再随全序列做上述 1.0581049 重标定；现在
前后段同一标尺，可直接看连续曲线。1990 年代只有几十到几百只股票，0AMV 会随新股
上市跳升，早期日收益噪声明显大于现在。

---

## 5. Walk-forward 批量验证（证伪工具，不是调参器）

滚动切分：训练窗 756 个交易日 → 测试窗 252 个交易日，步长 = 测试窗（样本外不重叠），
每一折内**只用训练窗**在网格里选参（默认 `peak_stop ∈ {3%,4%,5%,6%} × ma_window ∈ {8,10,13}`，
目标函数 `calmar`），选出的参数只在测试窗跑，样本外日收益首尾相接拼成一条净值。

```powershell
$py = "C:\Users\developer\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
& $py scripts\walkforward.py --price-code 512100 --objective calmar `
    --start 20161104 --end 20261130 --out results\walkforward_amv
```

本机实测（512100，2016-11-04~2026-11-30，6 折）：

| 口径 | 年化 | 最大回撤 | Sharpe | Calmar | 总收益 |
|---|---|---|---|---|---|
| 滚动选参（样本外拼接） | 19.18% | −16.08% | 1.38 | 1.19 | +186.5% |
| 固定参数 4%/MA10（同批样本外窗口） | **21.39%** | **−14.83%** | **1.53** | **1.44** | **+220.0%** |

**滚动选参比固定参数差 −2.22pp/年**，且每折选出的参数一直在 3%/6%、MA8/10/13 之间跳
（6 折里峰值 6% 出现 4 次、3% 出现 2 次）。结论：在这套信号上，网格调参在样本外不增值。

所以这个模块的定位是**证伪**：当你想相信「某组参数更好」时，用它看一眼样本外是否还成立。
平台上没有做「自动调参」按钮，是有意的。

产出：`results/walkforward_amv.csv`（每折选参 + 训练/测试指标）与同名 `.json`。

---

## 6. 每日信号服务

每天收盘后跑一遍完整回测、把「今天该做什么」写成一条 JSON，落盘 + 进 API + 进页面。

```powershell
# 手动生成（默认最新一个交易日）
& $py scripts\daily_signal.py
# 指定日期 / 只看不落盘 / 输出裸 JSON
& $py scripts\daily_signal.py --as-of 20261127 --no-save
& $py scripts\daily_signal.py --json
```

示例输出（2026-11-30 实测）：

```
日期：2026-11-30    标的：512100.SH
状态：持仓中（2026-11-27 买入 @ 2.4640，已持有 1 个交易日）
动作：继续持有
现价：2.5130   浮动：+1.99%   峰值：2.5130
0AMV：今日 +1.85%，两日累计 +13.11%，MA10 13.39 万亿
挂单：无
数据：最新 2026-11-30（落后 1 天）
账本：模型持仓 / 账本空仓（不一致，请在页面点「同步账本」）
```

输出字段（完整定义见 `CONTRACT.md` §6）：`position` / `action` / `reason` /
`signal`（0AMV 当日、两日、均线、四条触发条件）/ `next_order` / `data`（新鲜度）/
`ledger` + `reconcile`（模型与手工账本对账）/ `run_metrics` / `trades`。

**HTTP**：

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/signals/latest` | 最新一条信号（没有则 404） |
| POST | `/signals/run` | 现算一条，`{"as_of": "...", "persist": true}` 可选 |
| GET | `/signals/history?limit=30` | 历史信号 |
| GET | `/signals/{as_of}` | 指定日期的信号 |
| GET / PUT | `/signals/ledger` | 读/写手工持仓账本，用于对账 |

**页面**：回测工作区顶部原来的「今日信号」卡片已于 2026-12-07 暂时下线，重新摆放方案待定；
`GET /signals/latest`、`POST /signals/run`、`/signals/ledger` 接口保持不变，仍可直接用 HTTP 查看/维护。

**定时（每交易日 18:30，先补数据再算信号）**：`config/settings.toml` 里 `[scheduler] enabled = true`
后，服务启动即注册 `mon-fri 18:30`（Asia/Shanghai）的定时任务，`/health` 会回显：

```json
{"scheduler": {"running": true, "job_id": "daily-amv-signal", "cron": "mon-fri 18:30",
               "jobs": [{"id": "daily-amv-signal", "next_run": "2026-12-04T18:30:00+08:00"}]}}
```

定在 18:30 而不是收盘后的 15:10，是因为 **tushare 的当日日线 17:00 之后才发布**，早跑只能拿到前一交易日的数据。管线分两步，前一步失败也继续后一步（宁可给出带旧数据的信号）：

1. `scripts/daily_update.py`：增量补股票 / 指数 / ETF 日线并追加 0AMV，结果写到 `results/last_update.json`；
2. `app/signals/service.py::run_daily`：重放到最新交易日，写当日信号。

手工补跑：

```bash
~/quant-venv/bin/python scripts/daily_update.py     # 只补数据
~/quant-venv/bin/python scripts/daily_signal.py     # 只算信号
```

网页「数据管理 → 立即更新」等价于 `POST /data/update-now`：同步跑第一步（后端子进程超时 3600s，前端请求超时 15 分钟），
按钮下方「最近更新：…」读 `GET /data/last-update`（`started_at` / `finished_at` / `elapsed_sec` / `days_updated` / `amv`）。
`enabled = false` 则不启动后台任务（默认模板就是 false，服务器上已开）。

> 语义提醒：引擎在最后一根 bar 会用 `exit_why="eod"` 做记账性平仓，这不是真卖出；
> `held[t]` 表示「t 日开盘时已持仓」。`service.py` 里对这两条都做了处理，
> 新增判断时不要把它们当成信号。

---

## 7. 标的名称与设置

### 7.1 名字从哪来

页面上所有标的都显示成「中文名（代码）」，例如 `中证1000ETF（512100.SH）`。名称表是 `data/asset_names.json`，由：

```powershell
python scripts/build_asset_names.py
```

生成（5,949 个标的、约 535KB）。来源三部分：

| 来源 | 用途 |
|---|---|
| `scripts/build_asset_names.py` 里的 `CURATED` | ETF / 指数的中文名（tushare 的 stock_basic 没有 ETF 条目） |
| tushare `stock_basic` | 全部在上市股票的名称 |
| <https://github.com/mozillazg/pinyin-data> 的 `pinyin.txt` | 汉字 → 无声调全拼，再取首字母 |

多音字用脚本里的 `OVERRIDES` 表兜底（行=hang、重=zhong、长=chang、藏=zang…），不保证 100% 正确，遇到错的在 `OVERRIDES` 里加一行重跑即可。

### 7.2 联想

输入框（行情、单标的回测、数据工作区）支持：

- 代码：`512100` / `512100.SH`
- 首字母：`zz1000` → 中证1000 / 中证1000ETF
- 全拼：`zhongzheng1000`
- 中文：`平安` → 平安银行 / 平安电工 / 中国平安

后端 `GET /assets/search?q=` 的排序：代码精确 > 代码前缀 > 首字母全等 > 首字母前缀 > 名称前缀 > 名称包含 > 全拼前缀 > 全拼包含；同分时有本地行情的排前面。选中后输入框写入 `type:CODE`（多标的框写 `, type:CODE`）。名称只影响展示，回测用的是同一个 `type:CODE`。

### 7.3 Token 放在设置里

打开「设置」工作区 → 第二个面板「数据源与定时任务」：

| 操作 | 行为 |
|---|---|
| 输入 token → 保存 | 写入 `config/secrets.json`（0600 尽力而为），**立即生效不用重启** |
| 测试连接 | 用输入框的值（留空则用已保存的）打一次 tushare `trade_cal`，返回行数 |
| 清除 Token | 从 `config/secrets.json` 删掉 `tushare_token` |
| 定时任务勾选 | 写 `scheduler_enabled`，并即时 start/stop APScheduler |

优先级（高 → 低）：环境变量 `TUSHARE_TOKEN` → `config/secrets.json` → `config/settings.toml` 的 `[tushare] token` → 历史文件 `../amv_bt/.ts_token`。**环境变量存在时设置页只读**，面板上会提示。

---

## 8. 目录

```
qbw/
├── app/
│   ├── api/routes/        # HTTP 层：chart / strategy / backtests / data / screener / screen / signals / assets / settings
│   ├── backtest/          # costs.py、metrics.py、portfolio.py、engine.py（核心撮合）、walkforward.py
│   ├── strategy/          # base.py、registry.py、examples.py、amv.py、sweep.py、runner.py
│   ├── signals/           # service.py（每日信号）、scheduler.py（APScheduler）
│   ├── assets/            # catalog.py（中文名 / 拼音 / 联想）
│   ├── data/              # parquet 存储、DuckDB 查询、tushare provider（HTTP 直连，不依赖 SDK）、预处理
│   ├── market/            # scope / history / availability
│   ├── portfolio_backtest/# 组合回测
│   └── web/static/        # 原生前端（无构建，vendored lightweight-charts）
├── scripts/               # serve.py、daily_update.py、build_warehouse.py、build_asset_names.py、run_amv.py、sweep.py、walkforward.py、daily_signal.py、smoke_ui.py
├── tests/                 # 413 个用例
└── CONTRACT.md            # 全项目唯一契约（字段/口径/金标准）
```

---

## 9. 数据

- 存储：`data/<asset_type>/daily/code=<CODE>/data.parquet`，parquet 是唯一事实来源。
- 拉取：`scripts/build_warehouse.py --universe demo|all`，tushare 直连（httpx，不装 SDK）。
  token 顺序：环境变量 `TUSHARE_TOKEN` → `../amv_bt/.ts_token` → `config/settings.toml`。
- 复权因子：`adj_factor` 随日线一起落盘；`512100` 在 2022-09-05 有份额折算，
  不做复权会得到 −64% 的假暴跌。

---

## 10. 已知边界

1. **ETF/指数不能在线补数**：tushare provider 目前只实现了股票与指数日线同步，
   ETF 需先用 `build_warehouse.py` 落盘；回测路由在本地已有数据时会直接用，不再联网。
2. `/data/status` 的文件计数只统计 `stock/daily`，ETF/指数不计入（不影响回测）。
3. 组合回测的绩效字段已换成新口径，但前端对缺失字段仍按“旧四字段”降级显示。
4. **每日信号依赖本地行情**：18:30 的定时任务会先跑 `scripts/daily_update.py` 补数据、再算信号（见 §6）；手工触发用「数据管理 → 立即更新」或 `POST /data/update-now`。`data.fresh` 只做提示。
5. **尚未做纸面跟踪**：没有把每日信号与真实成交/滑点记下来滚动校准，
   所以现在能给的是「按规则今天该做什么」，不是「这套规则实际能赚多少」。
   这是「能指导决策」的最后一段，需要跑 4~8 周。

## 11. 策略编辑与统一回测入口

### 11.1 一个入口，标的由策略声明

「回测」工作区不再区分单标的与组合；**标的填几个就是几个**（`input` 策略）。

- 标的栏在「策略设置」卡片里，按 `GET /strategies` 的 `ui.universe` 渲染：`input` 可手填、`derived` 由参数（`price_code` / `sleeves`）派生只读、`fixed` 固定只读；
- `input` 标的框支持多值（逗号分隔）与中文/拼音首字母联想；B1 策略的标签是「股票池」，为空时表单不允许提交；
- 策略下拉：内置（`buy-and-hold` / `ma5-cross` / `amv-0amv` / `amv-scale` / `amv-v5-portfolio` / `b1-gate` / `b1-gate-v5`）与「我的 · 名称」（`strategies/*.py` 普通策略，含 `PresetStrategy` 包装，见 §2.1.7）；
- 开始/结束日期与初始资金是全局字段，日期可以留空（取本地数据全区间）；
- 结果：指标卡 + 净值曲线（可切区间）+ 成交明细（标的显示中文名）。

接口层只有 `POST /backtest/run` 一个入口，`universe` 长度 1 与长度 N
走同一条代码路径；**买什么、买多少、什么时候买，全部由策略决定**，
引擎只管撮合、成本、整手、停牌/一字板与绩效。派生/固定策略的标的在服务端解析，不依赖前端传值。

### 11.2 在网页上写策略

「策略」工作区左侧是策略列表（内置只读 / 我的策略可编辑），右侧是代码编辑器；「另存为」生成的 `PresetStrategy` 也在这里，和手写策略一样能看源码、改代码、保存和删除：

```python
from app.strategy.api import Strategy


class MyStrategy(Strategy):
    key = "my_strategy"
    label = "我的策略"
    params = {"window": 20}

    def on_bar(self, ctx):
        asset = ctx.assets[0]              # 想跑多标的就遍历 ctx.assets
        window = int(self.param("window", 20))
        history = ctx.history(asset, window + 1)
        if len(history) < window + 1:
            return
        closes = history["close"].to_numpy()
        ma_now, ma_prev = closes[-window:].mean(), closes[-window - 1 : -1].mean()
        price, prev = closes[-1], closes[-2]
        if not ctx.in_position(asset):
            if price > ma_now and prev <= ma_prev:
                ctx.target_weights({asset: 1.0})     # 次日开盘满仓
        elif price < ma_now:
            ctx.close_all(reason="ma_break")          # 次日开盘清仓
```

`ctx` 上能用的东西：

| 类别 | 接口 |
|---|---|
| 行情 | `ctx.bar(asset)`、`ctx.close/open/high/low/volume(asset)`、`ctx.history(asset, n)` |
| 持仓 | `ctx.in_position(asset)`、`ctx.position(asset)`、`ctx.entry_price(asset)`、`ctx.holding_days(asset)`、`ctx.peak(asset)`、`ctx.unrealized(asset)` |
| 账户 | `ctx.cash`、`ctx.equity`、`ctx.positions`、`ctx.assets` |
| 下单 | `ctx.target_weights({...})`、`ctx.buy(...)`、`ctx.sell(..., fraction=0.5)`、`ctx.close_all()`、`ctx.stop(asset, price)`、`ctx.cancel(asset)` |
| 其它 | `ctx.tradable(asset)`、`ctx.log(...)`、`ctx.warn(...)` |

保存前会先编译校验（语法错误带行号、不允许的 import 会被拒绝），
校验通过还会在 40 根合成数据上试跑一遍，给出成交笔数与收益预览。
预览用的合成行情是「温和上行 + 噪声」（固定随机种子），只用来确认策略能跑通、
方向没写反，**不代表真实收益**；真实结果请点「运行回测」。

### 11.3 已知边界

- 用户代码用受限命名空间执行，能挡误触但**不是进程级沙箱**；
- 一个文件只能一个策略类；策略代码上限 200KB；
- 本地没有的标的会直接报错（不会自动联网补数）；
- 内置策略（`amv-0amv`、`amv-scale`、`amv-v5-portfolio`、`b1-gate`、`b1-gate-v5`）沿用各自的历史状态机，参数在表单里改，代码不可编辑；标的按 `ui.universe` 声明（`input` / `derived` / `fixed`），初始资金/复权用全局值；枚举参数显示为下拉；
- 策略编辑页的「预览」是 40 根合成行情上的试跑，只验证代码能跑通，不是业绩。

## 12. 部署到内网服务器（已在 qbw.example.com 跑起来）

实测机器：CentOS Stream 9 / 56 vCPU / 62GB 内存 / `/home` 344GB（可用 342GB），
系统自带 Python 只有 3.9 且没有 pip、没有 git、`sudo` 需要密码。
结论：**不用 root 也能部署**，全程装在 `$HOME` 下。

### 12.1 一次性准备（用户态 Python）

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh        # uv 0.13.10 → ~/.local/bin/uv
~/.local/bin/uv python install 3.12                     # 3.12.16，6.8 秒装完
~/.local/bin/uv venv --python 3.12 ~/quant-venv
~/.local/bin/uv pip install -r ~/qbw/requirements.txt \
  -i https://mirrors.aliyun.com/pypi/simple/            # 官方 pypi 会 10 秒超时，必须用阿里云镜像
```

`requirements.txt` 里**没有 tushare SDK**：数据源走 `app/data/providers/tushare_provider.py`
里的 `HttpTushareClient`（httpx 直连 `http://api.tushare.pro`）。装 SDK 反而会因为
它自己漏声明 `six` 而在 import 阶段崩掉。

### 12.2 同步代码

Windows 上打包（`tar` 的 `-T` 文件清单必须是 **UTF-8 无 BOM**，否则报
`Couldn't visit directory`；`qbw/pytest-cache-files-*` 权限拒绝要排除）：

```powershell
# 生成无 BOM 清单后打包
[System.IO.File]::WriteAllLines("$PWD\_tmp2\files.txt", $lines, (New-Object System.Text.UTF8Encoding($false)))
tar -czf _tmp2\qbw.tgz -C $PWD -T _tmp2\files.txt
scp -i $HOME\.ssh\qbw-user_ed25519 _tmp2\qbw.tgz qbw-user@qbw.example.com:
```

服务器上解包到 `~/qbw`。0AMV 策略的参考数据（`amv_partial.npy`、`calendar.json`、
ETF 前复权 CSV）要放在**同级目录** `~/amv_bt/data/`，因为 `price_source="reference"`
按 `../amv_bt/data` 找文件；换成 `price_source="warehouse"` 则只读 `qbw/data`。

### 12.3 启动与端口

```bash
cd ~/qbw
TMP=~/qbw/_testtmp setsid nohup ~/quant-venv/bin/python scripts/serve.py \
  --host 0.0.0.0 --port 8777 > logs/serve.log 2>&1 &
curl -s localhost:8777/health
```

`firewalld` 默认只放行 80/888，要让内网其他机器访问 8777 需要 root 执行一次：

```bash
sudo firewall-cmd --permanent --add-port=8777/tcp && sudo firewall-cmd --reload
```

没有 root 时用 SSH 隧道（实测可用）：

```powershell
ssh -i $HOME\.ssh\qbw-user_ed25519 -N -L 18777:127.0.0.1:8777 qbw-user@qbw.example.com
# 浏览器打开 http://127.0.0.1:18777/app
```

开机自启（有 root 时）：`loginctl enable-linger qbw-user` + 一个
`~/.config/systemd/user/qbw.service`（`ExecStart=~/quant-venv/bin/python scripts/serve.py`）。

### 12.4 服务器上的实测数字

| 项目 | 本机（Windows） | 服务器 |
|---|---|---|
| `pytest -q tests` | 307 passed / 23.4s | **307 passed / 6.9s** |
| 0AMV 金标准回测 | ~2s | **0.099s**（cagr 16.61%、回撤 −14.83%、75 笔、2445 点） |
| 8 个回测并发 | — | **0.51s 全部完成**（负载 0.2） |

结论：这台机器跑回测是「毫秒级」，瓶颈不在算力，而在数据——
全 A 股 5576 只 × 2500 天大约 10~20GB parquet，`/home` 的 342GB 完全够。

---

## 13. 全 A 数据与「时点股票池」（PIT）

回测 2015 年的行情，不能用今天的股票列表——那时还没上市的、已经退市的、正在 ST 的，
都必须按**当时**的状态还原。这套东西由三张表和两个脚本组成。

### 13.1 三张表

| 文件 | 内容 | 来源 |
|---|---|---|
| `data/universe/stock_basic.parquet` | 全部股票（上市 + 退市），带 `list_date` / `delist_date` | `stock_basic` × 3 种状态 |
| `data/universe/namechange.parquet` | 历史更名记录，用来判定「当时是不是 ST」 | `namechange`（逐只，限频 3 次/秒） |
| `data/universe/suspend_d.parquet` | 停牌记录（可选） | `suspend_d`（逐日） |

### 13.2 两个脚本

```bash
# 1) 基础表：几秒（3 次调用）
python scripts/build_universe.py

# 2) 追加 ST 历史：约 5900 只 × 1 次调用，限频 3 次/秒 ≈ 33 分钟
python scripts/build_universe.py --skip-basic --namechange --workers 3 --rate 3

# 3) 全 A 日线（含复权因子）：约 5900 只 × 2 次调用，限频 2.5 次/秒 ≈ 80 分钟
python scripts/sync_all_a.py --workers 2 --rate 2.5 --only-missing
```

两个脚本都**可断点续跑**：`--only-missing` 跳过已有 parquet 的标的；失败清单写到
`data/universe/sync_failures.txt`。tushare 对 `adj_factor`/`namechange` 限频 200 次/分钟，
脚本内置限速与「频率超限」退避重试，**不要盲目调大 `--workers`**。

### 13.3 接口

```bash
# 某一天真实可选的股票池
curl "http://127.0.0.1:8777/universe/as-of?date=20200302&exclude_st=true&limit=5"

# 数据准备度：基础表是否就绪、本地已有多少只日线
curl "http://127.0.0.1:8777/universe/status"
```

返回：`{trade_date, count, listed_count, excluded_st, excluded_suspended, codes, warnings}`。
缺表时会降级并给 `warnings`（例如没有 `namechange` 表时 ST 过滤不生效），不会 500。

### 13.4 已知边界

- **停牌**默认不单独过滤：停牌日没有行情，引擎按「无 K 线 = 不可交易」处理。
- **ST** 需要 `namechange` 表；没跑那一小时就会在响应里提示过滤未生效。
- 全 A 约 5900 只 × 2500 天 ≈ 1500 万行，parquet 压缩后 1.5~3GB。
---

## 14. 选股：按日期筛出股票池

### 14.1 一句话

选股是**纯函数**：给定「日期 + 表达式 + 股票池」，返回当天满足条件的股票记录数组（条数随条件变），策略决定拿它干什么。

### 14.2 三个入口

| 入口 | 用法 |
|---|---|
| 网页「选股」 | 写表达式、选日期与股票池，点「运行选股」看名单；可一键生成策略模板 |
| HTTP | `POST /screen/run`（字段见 CONTRACT §11.7） |
| 策略代码 | `rows = ctx.screen(expr, universe="all_a", as_of=ctx.date, order_by="score desc", limit=30)` |

### 14.3 表达式

列：`open/high/low/close/volume/amount`；
函数：`MA EMA SMA STD HHV LLV SUM REF ROC ABS MAX MIN LOG SQRT SIGN`；
运算符：`+ - * / ^`、`> >= < <= == !=`、`and / or / not`（`not` 优先级高于 `and`，`and` 高于 `or`；不支持 `1 < x < 3`，请写 `1 < x and x < 3`）。

**布尔表达式会过滤行**：`close > MA(close,60) and ROC(close,20) > 0` 只返回成立的行；数值表达式会全部返回并按数值打分排序，例如 `order_by="ROC(close,20) desc"`。
例：`close > MA(close,20) and volume > MA(volume,20) * 1.5 and ROC(close,20) > 5`。
窗口 1~500，表达式 ≤400 字符，**不用 eval**（自研词法+递归下降解析）。

### 14.4 股票池与时点

- `all_a`：按 `stock_basic` 的上市/退市日期还原「那天真实存在的股票」，退市股在退市前照常出现；`namechange` 提供 ST 历史，默认剔除。
- `local`：只用本地已有日线的股票（数据没灌全时用它验证）。
- 自定义数组：`["000001.SZ", "600519.SH"]`。

### 14.4.1 板块：主板 / 创业板 / 科创板 / 北交所

选股可以只要某些板块，参数 `boards`（白名单）与 `exclude_boards`（黑名单）：

| 写法 | 含义 |
|---|---|
| `boards=["main"]` | 只要主板（沪 600/601/603/605，深 000/001/002/003） |
| `boards=["chinext"]` | 只要创业板（300/301） |
| `boards=["star"]` | 只要科创板（688/689） |
| `boards=["bse"]` | 只要北交所（920/43/83/87/88） |
| `boards=["双创"]` | 创业板 + 科创板（等价 `["chinext","star"]`） |
| `exclude_boards=["bse"]` | 排除北交所 |

中文与英文都可以写（`创业板`/`科创板`/`北交所`/`双创`）。板块是按**代码段**判断的，
不依赖外部数据，所以历史上也一致。返回的每一行都带 `board` 字段（`main/chinext/star/bse/other`），
响应里还有 `board_summary`（候选池的板块分布，例如 `{"main": 2100, "chinext": 900, "star": 300}`）。

网页「选股」页有四个勾选框（默认全选），结果表里也多了「板块」列。

### 14.5 可交易性与仓位

- 默认剔除停牌与一字涨停（买不进）；`tradable=false` 放开，得到「理论上可用」的名单。
- 策略里 `ctx.buy(..., allow_limit_up=True)` 可以在一字涨停买入，成交原因记为 `limit_up_open`，便于事后单独统计。
- 权重自己定：`ctx.allocate(rows, method="equal|score|amount", max_holdings=20, max_weight=0.1)` 返回 `{代码: 权重}`，再 `ctx.target_weights(...)`。

### 14.6 完整例子

```python
from app.strategy.api import Strategy


class MomentumTop20(Strategy):
    key = "momentum-top20"
    label = "动量前 20 等权"
    params = {"window": 20}

    def on_bar(self, ctx):
        if ctx.trade_date < "20200101":
            return
        if ctx.weekday != 0:      # 每周一调仓（示例）
            return
        rows = ctx.screen(
            f"close > MA(close,60) and ROC(close,{int(self.param('window', 20))}) > 0",
            universe="all_a",
            as_of=ctx.trade_date,
            order_by="score desc",
            limit=20,
        )
        if not rows:
            ctx.close_all(reason="empty_pool")
            return
        ctx.target_weights(ctx.allocate(rows, method="equal", max_weight=0.1))
```

### 14.7 已知边界

- **没有分钟数据**，所以选股只能按日频；日内单时点决策（如 14:50）需要接实时行情，暂未做。
- 财务因子要按**公告日**对齐，目前没有财务表，表达式里只能用价量字段。
- 全 A 数据在服务器上灌（`scripts/sync_all_a.py`），本地只有几十只；`/universe/status` 可看覆盖进度。
- 选股缓存键是 `(as_of, 表达式, 参数, 股票池, 开关)`；补数据后历史名单可能变化，run payload 里记了 `data_version`。

---

## 15. 数据管理：入库区间清单（默认列出全部标的）

### 15.1 一句话

打开「数据管理」，先看到**所有已入库标的的起止区间**；要查某只，再在搜索框里输代码或中文名。
数据每天 18:30 自动增量更新（见 §6），也可以点「立即更新」手动触发一次；最近一次更新的时间和结果就显示在按钮下方。

### 15.2 接口

```
GET /data/coverage?asset_type=stock&q=&limit=200&offset=0&order=code&descending=false&refresh=false
```

| 参数 | 说明 |
|---|---|
| `asset_type` | `stock` / `etf` / `index`（其它值返回 400） |
| `q` | 代码或名称片段，大小写不敏感；留空返回全部 |
| `limit` / `offset` | 分页，`limit` 上限 2000，默认 200 |
| `order` | `code`（默认）/ `start` / `end` / `bars` / `bytes` |
| `descending` | 是否降序 |
| `refresh` | `true` 强制重扫 parquet 元数据重建索引 |

响应：

```json
{
  "asset_type": "stock",
  "generated_at": "2026-12-07 11:51:25",
  "summary": {"assets": 5926, "bars": 18509017, "bytes": 853901892, "start": "19901219", "end": "20261204"},
  "total": 5926,
  "offset": 0,
  "limit": 200,
  "rows": [{"code": "600519.SH", "name": "贵州茅台", "start": "20010827", "end": "20261204", "bars": 6057, "bytes": 316682}]
}
```

### 15.3 索引怎么来（为什么快）

- 只读 parquet 的**行组统计**（`ParquetFile.metadata` 里的 min/max），不读数据页；统计缺失时退回只读 `trade_date` 一列。
- 全量 5926 个文件、18.5M 根 K 线：约 2 秒建完；之后命中缓存 40~100 毫秒。
- 缓存文件 `data/_coverage_index.json`；签名 = 三类目录里的文件数 + `asset_names.json` 的 mtime/size，任一变化下次请求自动重建。
- 想手动重建：`python scripts/build_coverage.py`（`--limit 20` 可以顺便打印前 20 条）。

### 15.4 页面怎么用

1. 进「数据管理」，面板默认加载股票池（`GET /data/coverage`），顶部一行给出「几只有、什么区间、多少根 K 线、多大」。
2. 搜索框输代码（`600519`）、名称（`茅台`）、或留空看全部；回车或点「查询」。
3. 点表格任意一行，会把 `stock:600519.SH` 填进下面的「检查标的」，再点「检查区间覆盖」就能看这只的明细（`POST /data/availability`）。
4. 「加载更多」每次追加 200 条；「重建索引」等于带 `refresh=true` 再查一次（数据刚同步完时用）。

### 15.5 已知边界

- 名称来自 `data/asset_names.json`（5949 条）：**退市股大多没有名称**，只显示代码。
- 索引只覆盖 `daily`（日线）；`daily_basic` 的覆盖仍在 `/data/status` 里看。
- 一次最多返回 2000 条，全量 5926 条要翻 30 页或直接搜索。
- `/data/status` 的 `daily_ready_ratio` 现在会用 `data/universe/stock_basic.parquet` 当分母兜底（本地 `stock_basic` 只有样板行时不会再出现 >1 的比例）。

## 16. 基准指数与 ETF

下面这批是「主力宽基 + 风格」的标配，`scripts/sync_benchmarks.py` 一条命令补齐，数据落在
`data/index/daily/` 与 `data/etf/daily/`，页面「数据管理 → 入库区间清单」里能看到区间。

### 16.1 补齐了什么

| 指数 | 代码 | 区间 | 行数 | 对应 ETF（同指数规模最大） | ETF 代码 | 规模≈ |
|---|---|---|---|---|---|---|
| 上证指数 | 000001.SH | 1990-12-19 ~ 2026-12-04 | 8778 | 富国上证综指ETF | 510210.SH | 164 亿 |
| 深证成指 | 399001.SZ | 1991-04-03 ~ 2026-12-04 | 8690 | 易方达深证100ETF（代） | 159901.SZ | 37 亿 |
| 创业板指 | 399006.SZ | 2010-05-31 ~ 2026-12-04 | 4011 | 易方达创业板ETF | 159915.SZ | 1427 亿 |
| 科创50 | 000688.SH | 2019-12-31 ~ 2026-12-04 | 1679 | 华夏上证科创板50成份ETF | 588000.SH | 1491 亿 |
| 沪深300 | 000300.SH | 2002-01-04 ~ 2026-12-04 | 6045 | 华泰柏瑞沪深300ETF | 510300.SH | 2399 亿 |
| 上证50 | 000016.SH | 2003-12-31 ~ 2026-12-04 | 5568 | 华夏上证50ETF | 510050.SH | 758 亿 |
| 中证A500 | 000510.SH | 2004-12-31 ~ 2026-12-04 | 5325 | 华泰柏瑞中证A500ETF | 563360.SH | 440 亿 |
| 中证1000 | 000852.SH | 2004-12-31 ~ 2026-12-04 | 5325 | 南方中证1000ETF | 512100.SH | 820 亿 |
| 中证2000 | 932000.CSI | 2013-12-31 ~ 2026-12-04 | 3143 | 华泰柏瑞中证2000ETF | 563300.SH | 76 亿 |
| 红利低波 | H30269.CSI | 2005-12-30 ~ 2026-12-04 | 5083 | 华泰柏瑞中证红利低波动ETF | 512890.SH | 286 亿 |
| 红利低波全收益 | H20269.CSI | 2005-12-30 ~ 2026-12-03 | 5081 | — | — | — |
| 中证500（原有） | 000905.SH | 2005-01-04 ~ 2026-12-04 | 5324 | 南方中证500ETF | 510500.SH | — |

规模 = `fund_share(万份) × 收盘价`，取 2026-11-27（tushare 最新可用日）估算，只用于「挑哪一只」，不进回测。

ETF 也已补到各自上市首日：510050 从 2005-02-23、510300 从 2012-05-28、510500 从 2013-03-15、512100 从 2016-11-04；完整区间在「数据管理 → 入库区间清单」里看。

### 16.2 口径与取舍

- **深证成指没有对应 ETF**，用跟踪深证100的 159901.SZ 代替，回测时别把它当成深证成指的代理做风格归因。
- **红利低波**同时留了价格指数 H30269 与全收益指数 H20269；算「含分红收益」用全收益，和 ETF 对比用价格指数（ETF 净值已含分红再投，两者差异就是分红，约 5%/年）。
- **ETF 存不复权价 + adj_factor**，读取时 `adjust=qfq` 前复权 / `hfq` 后复权；指数 adj_factor 恒为 1。
- 中证A500、中证2000 的 ETF 上市晚（2024-10、2023-09），ETF 历史明显短于指数，做长回测必须用指数。
- 全市场历史已补到各标的可追溯的最早交易日：上证指数可回溯到 1990，深证成指到 1991，个股最早到 1990-12-19，做长期研究不用另找数据。

### 16.3 重新拉取

```bash
python scripts/sync_benchmarks.py                  # 全部：10 指数 + 10 ETF + 全收益
python scripts/sync_benchmarks.py --only 000300.SH 510300.SH
python scripts/sync_benchmarks.py --dry-run        # 只看会写什么
```

脚本按 5 年分段抓取（避免单次返回被行数上限截断）、内置限速与「频率超限」退避，
写盘后自动更新 `data/asset_names.json`（中文名）并重建 `data/_coverage_index.json`。

### 16.4 已知边界

- 规模是快照值，不是历史规模；ETF 选型只看「现在谁最大」。
- 退市/清盘的 ETF 不在 `fund_basic(status='L')` 里，本脚本只维护在市品种。
- 指数与 ETF 的复权口径不同（指数无分红再投、价格指数），跨品种比较年化收益时要说明用的是哪条线。

### 16.5 全市场补到最早（2026-12-07）

2026-12-07 做了一次性全量回补，把此前统一从 2014-01 起的历史补到各标的上市首日：

| 项 | 补前 | 补后 |
|---|---|---|
| 个股 daily | 2014-01 起 | 1990-12-19 起，5,926 只 / 18,509,017 根 |
| 个股 daily_basic | 2014-01 起 | 1990-12-19 起，5,926 只 / 18,817,358 根 |
| 交易日历 | 2014-01-01 ~ 2026-12-31（4,748 行） | 1990-12-19 ~ 2026-12-31（13,162 行、8,797 个交易日） |
| 中证500 指数 | 2014-01-02 起（3,142 行） | 2005-01-04 起（5,324 行） |
| 510500 ETF | 2014-01-02 起（3,139 行） | 2013-03-15 起（3,332 行） |
| 名称表 | 5,594 条 | 5,949 条 |

- 917 只个股补 daily、947 只补 daily_basic，共新增 894,849 + 1,234,674 行，失败 0，耗时 15.4 分钟；写盘原子替换，写完逐值校验 2014 年后的旧行未变。
- 两只新上市股票原先只有数据文件、不在 `stock_basic` 里（688845.SH、920319.BJ），已补录，universe 现 5,927 行。
- 早期数据的正常现象：7 只股票的首根日线比 `list_date` 晚 14~44 天（早期实际首交/数据可得性）；241 只的首根早于 `list_date`（其中大量 920xxx.BJ 含新三板时期历史，属同一公司，未删）。
- 服务器原始文件备份在 `~/private/qbw/_bak_20261207_backfill/`（stock_daily、stock_daily_basic、index_daily、etf_daily、trade_cal.parquet、asset_names.json、stock_basic.parquet）。
- 0AMV 于同日按指南针 146,953 亿元（11:30，-0.61%）做全序列重标定，只改纵轴刻度、不改任何日涨跌幅；重标定前备份 `~/private/qbw/_bak_amv_rebase_20261207_1300/`，12-04 新值 147,854.91 亿元。
- 补数脚本是一次性运维脚本，不在每日任务里；每日 18:30 仍只做增量（见 §6）。

---

## 17. 目录与部署位置（2026-12）

本项目已整体迁到服务器的 `~/private/` 下，本机不再保留开发副本：

```
~/private/qbw/            应用根（app / scripts / tests / data / results / logs）
~/private/qbw/amv_bt/     0AMV 研究脚本、回测报告与参考数据
~/private/backups/        迁移快照（qbw_20261201.tgz，7.4MB）
~/qbw -> ~/private/qbw    兼容软链接（旧文档/旧命令仍可用）
```

- 启动：`cd ~/private/qbw && setsid nohup env TMP=$HOME/private/qbw/_testtmp ~/quant-venv/bin/python scripts/serve.py --host 0.0.0.0 --port 8777 > logs/serve.log 2>&1 < /dev/null &`
- 测试：`TMP=$HOME/private/qbw/_testtmp ~/quant-venv/bin/python -m pytest -q tests -p no:cacheprovider`
- 冒烟：`TMP=$HOME/private/qbw/_testtmp ~/quant-venv/bin/python scripts/smoke_ui.py`
- 代码里找 `amv_bt` 统一走 `app/core/paths.py::amv_bt_root()`，同时支持「仓库内」与「同级」两种布局。

---

## 18 数据健康度与 daily_basic 补齐

### 18.1 健康度的分母是「该时点在市的股票数」

`/data/status` 的 `daily_health` / `daily_basic_health` = 已覆盖数 ÷ 分母，阈值 0.95 good、0.80 warning、低于 0.80 bad。

分母按查询口径取：

| 查询参数 | 分母 | 例子 |
|---|---|---|
| `trade_date=20241231` | 当天在市（`list_date <= d` 且 `delist_date` 为空或 `> d`） | 5383 只 |
| `start_date`/`end_date` | 区间内存在过的股票 | 5435 只 |
| 都不给 | universe 全表（含 344 只退市股） | 5927 只 |

单只股票的「是否覆盖」也按它的上市/退市窗口收缩：2018 年上市的新股，只要数据从上市日开始，就算覆盖了期望区间；退市股只要数据覆盖到退市日，就不算缺。

旧口径把「stock_basic 全表」当分母，再用某个交易日去筛文件，344 只退市股把分母抬高、把健康度压到 ~91%，于是 2024-12-31 这类日期被误判成 `warning`。现在 `expected_count` 字段会直接告诉你这次的分母是多少。

### 18.2 daily_basic 怎么补

```bash
cd ~/private/qbw
nohup ~/quant-venv/bin/python scripts/sync_daily_basic.py --workers 2 --rate 3 --only-missing \
  >> logs/daily_basic_sync.log 2>&1 &
```

- 每只股票一次 `daily_basic(ts_code=...)` 拿全历史，写入 `data/stock/daily_basic/code=<code>/data.parquet`
- 5,926 只约 35 分钟（3 只/秒，tushare 单接口 200 次/分钟）
- `--only-missing` 断点续跑，`--codes 000001.SZ,600519.SH` 只补指定标的，`--limit 20` 先试通路
- 字段：`close/turnover_rate/turnover_rate_f/volume_ratio/pe/pe_ttm/pb/ps/ps_ttm/dv_ratio/dv_ttm/total_share/float_share/free_share/total_mv/circ_mv`

### 18.3 页面

数据管理页的「交易日」不再预填默认值，打开就是区间口径（默认 2024 全年）；想查某一天，把交易日填上再看健康度。健康度卡片会顺手显示「应有 N 只」，对不上时一眼能看出是分母问题还是真的缺数据。

---

## 附录 A 内置主图指标（overlay）

| id | 名称 | 公式 | 默认参数 | 颜色 |
|---|---|---|---|---|
| `ma` | 均线 | MA(C,N) | windows=[5,10,20] | 自动轮转 |
| `boll` | 布林带 | MID±2σ | window=20, std=2 | 自动轮转 |
| `zhixing-bull` | 知行多空线（黄线） | (MA(C,M1)+MA(C,M2)+MA(C,M3)+MA(C,M4))/4 | m1=5, m2=10, m3=20, m4=60 | `#f5c542` |
| `zhixing-trend` | 知行短期趋势线（白线） | EMA(EMA(C,10),10) | period=10 | `#eef4ff` |

用法：`POST /chart/data` 的 `overlays` 里带上 `{"id": "zhixing-bull", "params": {}}`；`params` 可覆盖 `m1..m4` / `period`。
行情页勾选框「多空（黄）」「趋势（白）」默认勾选，随 `bars` 区间自动重算；指标在完整历史上算完再截尾，所以切到 3 个月视图时 MA60 也不会是空的。

---

## 附录 B B1选股（预设规则）

「B1选股」是内置的具名选股规则（`preset`），由四条件截面表达式 + 一个成交量结构条件组成：

| # | 条件 | 实现 |
|---|---|---|
| 1 | 最新交易日成交量 ≤ 5 日平均成交量（缩量） | 表达式 `volume <= MA(volume,5)` |
| 2 | 白线在黄线上 | `EMA(EMA(close,10),10) > (MA5+MA10+MA20+MA60)/4` |
| 3 | 当日收盘价在黄线上 | `close > (MA5+MA10+MA20+MA60)/4` |
| 4 | KDJ 的 J 值 < 13（超卖） | 表达式 `3*SMA(RSV,3,1) - 2*SMA(SMA(RSV,3,1),3,1) < j_max`，`RSV=(C-LLV(L,9))/(HHV(H,9)-LLV(L,9))*100`，`j_max` 默认 13，可用参数覆盖 |
| 5 | 过去 20 个交易日放量上涨、缩量下跌 | 后置条件：`mean(volume[涨日]) / mean(volume[跌日]) ≥ 1.0`（各至少 3 天） |

黄线 = 知行多空线 `(MA5+MA10+MA20+MA60)/4`，白线 = 知行短期趋势线 `EMA(EMA(C,10),10)`；两者也可在行情页作为主图指标勾选（`zhixing-bull` / `zhixing-trend`）。

**为什么最后一条不能写成表达式**：它要对一段时间内的上涨日、下跌日分别求成交量均值，表达式 DSL 没有条件聚合，因此在 `app/screener/presets.py::volume_trend_score` 里用 pandas 逐只算。

**三种用法**

```bash
# 1) HTTP
curl -s -X POST http://127.0.0.1:8777/screen/run -H 'Content-Type: application/json' -d '{
  "preset": "b1", "as_of": "20261201", "universe": "all_a", "limit": 20, "order_by": "score desc"
}'

# 2) 网页：选股页 → 选股规则选「B1选股」→ 自动填好表达式并显示五条条件 → 运行选股

# 3) 策略里
class B1(Strategy):
    def on_bar(self, ctx):
        rows = ctx.screen("", preset="b1", universe="all_a", as_of=ctx.trade_date, limit=30)
        if rows:
            ctx.target_weights(ctx.allocate(rows, method="score", max_holdings=10))
```

**约定**

- `preset` 与自定义 `expression` 二选一：同时给且内容不一致 → 400「使用规则「B1选股」时不要同时自定义表达式」。
- 命中记录的 `score` = 上涨日均量 ÷ 下跌日均量（放量强度），按它倒序就是「量能结构最强」的在前。
- `params` 可覆盖后置参数：`{"window": 30, "ratio": 1.2, "min_days": 4}`。
- 响应体多一个 `preset` 字段（`"b1"` 或 `null`），`GET /screen/presets` 列出全部规则。
- 所有规则都是纯函数：同一 `(as_of, 参数, 数据快照)` 结果唯一。

## 附录 C B1 轮动策略（strategies/b1_hold.py）

把「B1选股」做成可回测策略：每天按 B1 取放量强度最高的票，等权买入（默认 1/20 仓位 / 只），
持满 20 个交易日后卖出，有空位就补票。

| 参数 | 默认 | 说明 |
|---|---|---|
| `hold_days` | 20 | 持有交易日数，到期卖出 |
| `max_holdings` | 20 | 最多同时持股数，决定单票权重 1/N |
| `screen_every` | 1 | 每几个交易日选一次股（1=每天） |
| `min_score` | 1.0 | 后置条件「上涨日均量 / 下跌日均量」的下限 |

用法（网页）：回测页 → 策略选「B1选股 · 持有20日」→ 标的填 `all`（全市场，服务端展开为本地全部股票）
→ 选区间 → 运行。也可以直接调接口：

```bash
curl -s localhost:8777/backtest/run -H 'Content-Type: application/json' -d '{
  "strategy": {"name": "b1_hold"},
  "universe": ["all"],
  "start_date": "20240101",
  "end_date": "20261201"
}'
```

实测（2024-01-01~2026-12-01，5562 只股票，2bp 成本）：总收益 +43.1%、年化 13.7%、
最大回撤 −46.0%、Sharpe 0.57、717 笔、胜率 47%、平均持仓 99.9%（几乎满仓）、
单笔均值 +1.9%。**裸版本回撤很大**，原因是 2024-01/2024-02 小盘股流动性危机期间
始终满仓；需要再加一层风控（指数均线过滤、单票止损、按波动率分配仓位）。

---

## 附录 D `amv-scale`：0AMV 分批减仓

入场与 `amv-0amv` 完全一致（单日 ≥4%，或两日累计 ≥4% 且当日 ≥2%，信号日收盘价买入）。
出场改成分三层：

| 优先级 | 条件 | 动作 |
|---|---|---|
| 1 | 盘中从持仓最高价回撤 ≥ `peak_stop`（默认 4%） | 全部卖出（当日盘中价） |
| 2 | 0AMV 收盘跌破 `ma_window` 均线（默认 MA10） | 次日开盘全部卖出；若同一天 0AMV 单日跌幅也 ≤ `amv_stop`，当日收盘就全清 |
| 3 | 0AMV 单日跌幅 ≤ `amv_stop`，但**没**跌破均线 | 进入分批状态：之后每个「反弹日」卖出原始仓位的 `1/tranches`，卖满 `tranches` 次清空 |

参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `tranches` | `4` | 分几笔卖完，取值 1~10 |
| `rebound` | `"amv"` | `amv` = 0AMV 当日涨幅 > 0 算反弹；`price` = 收盘价高于前一日算反弹 |

用法：

```bash
curl -X POST http://127.0.0.1:8777/backtest/run -H 'Content-Type: application/json' -d '{
  "strategy": {"name": "amv-scale", "params": {"tranches": 3}},
  "universe": ["etf:512100.SH"], "start_date": "20161104", "end_date": "20261130"
}'
```

实测（中证1000ETF 512100，2016-11-04~2026-11-30，2bp）：

| 配置 | 总收益 | 年化 | 最大回撤 | Sharpe | 笔数 | 分批笔数 |
|---|---|---|---|---|---|---|
| `amv-0amv`（基准） | +343.9% | 16.61% | −14.83% | 1.29 | 75 | — |
| `amv-scale` tranches=3, rebound=amv | +352.8% | 16.85% | −14.83% | 1.30 | 74 | 2 笔 / 4 腿 |
| `amv-scale` tranches=4, rebound=amv | +352.9% | 16.85% | −14.83% | 1.30 | 74 | 2 笔 / 4 腿 |
| `amv-scale` tranches=3, rebound=price | +345.5% | 16.65% | −14.83% | 1.29 | 74 | 2 笔 / 5 腿 |
| `amv-scale` tranches=4, rebound=price | +345.7% | 16.66% | −14.83% | 1.29 | 74 | 2 笔 / 6 腿 |

**为什么几乎没有差别**：全窗口 2445 个交易日里，0AMV 单日跌幅 ≤ −2.3% 有 219 天，
其中 0AMV 仍在 MA10 之上的只有 **17 天**（0.7%）；持仓期间真正遇到「跌 2.3% 但均线没破」
只有 **2 次**。也就是说「−2.3% 却还没破 MA10」本身是稀有事件，规则只在这 2 笔上生效，
改善约 +0.24pp/年、回撤不变。

想让它真正起作用，得把分批挂到更常发生的事件上，例如：

1. `ma_mode="scale"`：把「跌破 MA10」也改成分批（历史 31 笔，影响大）——与本策略
   「跌破均线直接清仓」的设定冲突，需要你确认；
2. 用「持仓浮亏达 X%」或「0AMV 自持仓高点回落 Y%」作为分批触发，这类事件频率高得多；
3. 保留现在的语义，但把 `amv_stop` 放宽（例如 −1.5%），让「跌但未破线」出现得更频繁。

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

## §24 b1-gate 出场规则 v2（巨量长影线）

判定「高位放巨量长上下影线」需要同时满足：最高价 ≥ `shadow_high_ratio`（默认 0.97）× 近 60 日最高、成交量 ≥ `shadow_vol_mult`（2.0）× MA20 量、振幅 ≥ `shadow_range_min`（6%）、上影与下影各 ≥ `shadow_shadow_min`（2%）、实体 ≤ `shadow_body_ratio`（0.45）× 振幅。

- **阴线**（含假阴真阳）：当天收盘减到 `shadow_bear_trim`（默认 0.6667，即卖 2/3，留 1/3），剩余 1/3 走「连续两天收盘跌破黄线」清仓。
- **阳线**：三档止盈——连续两天收盘跌破 5 日线减 1/3 → 连续两天跌破白线再减 1/3 → 连续两天跌破黄线清最后 1/3。
- **两天确认**：所有“破线”都要求连续两个交易日收盘在该线下方；一天跌破、次日收回不算。
- `big_drop`（放量大阴线清仓）默认改为 `0.0`＝关闭；需要时传 `-5.0` 打开。
- 参数一览：`shadow_exit` / `shadow_bear_trim` / `shadow_vol_mult` / `shadow_range_min` / `shadow_shadow_min` / `shadow_body_ratio` / `shadow_high_ratio`，`GET /strategy/b1-gate/parameters` 可读，页面参数面板可改。

窄判定＝上述默认值；宽判定＝量比 1.6、振幅 4%、影线 1.5%、实体 0.55、高位 0.95。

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

## §25 回测记录

- 页面「回测 → 历史运行」列出 `GET /backtests` 的全部记录，列含**参数**（网格记录显示「shadow-v2 · 窄判定 · 7只 · seed42」），可左上角筛选框按策略/判定/代码过滤，最多展示 500 条。
- 网页上点「运行回测」走 `POST /backtest/run`，成功/失败都会落库；脚本批量跑的网格同样写入 `BacktestRunStore`，所以和页面记录混在一起、可直接点开看净值曲线。
- 网格记录只存 `metrics` + 采样后的 `equity_curve`，`trades` 为空（避免 240 条记录撑爆磁盘）。

### §26.3 补跑 1~2 只

| 只数 | v3 年化 | v3 回撤 | v3 胜率 | v3 补回 | v3 笔数 | v2 年化 | v2 回撤 | 差值 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 0.6% | −79.8% | 34.8% | 57 | 278 | 1.0% | −79.6% | −0.5pp |
| 2 | 2.9% | −71.4% | 34.5% | 107 | 548 | 3.6% | −70.9% | −0.7pp |
| 3 | 4.5% | −68.9% | 34.1% | 162 | 824 | 4.2% | −70.5% | +0.2pp |

（全历史，20 次种子均值；近三年 1 只 9.0% / 2 只 17.4%，同样低于 3 只以上的 22.9~26.1%。）

单票和双票的问题不是收益曲线难看，而是**没有分散**：1 只档 20 次种子的年化区间是 −14.2% ~ +26.8%，
标准差 10.8pp，回撤到 −80%；2 只略好但仍 −71%。结论：**持仓数 3 只以下不用考虑**，
3 只是「能看」的起点，7~8 只是回撤和收益的折中点。

### §26.4 100 次随机种子：把随机性摊开看

每个仓位档跑 100 个不同的随机种子（`random.Random(20251203).sample(range(1, 1e6), 100)`），
全历史 2014-04 ~ 2026-12，v3 与 v2 各 100 次：

| 只数 | v3 均值 ± SE | v3 中位 | v3 正收益占比 | v3 最好 / 最差 | v2 均值 | 差值 | 配对 t | p |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2 | 0.96% ±0.71 | 0.63% | 56% | +20.0% / −13.7% | 1.60% | −0.64pp | −2.78 | 0.006 |
| 3 | 1.43% ±0.59 | 0.07% | 51% | +17.9% / −10.4% | 2.13% | −0.69pp | −3.90 | 0.000 |
| 4 | 2.12% ±0.49 | 1.64% | 68% | +18.3% / −8.8% | 2.70% | −0.58pp | −3.98 | 0.000 |
| 5 | 2.30% ±0.42 | 2.29% | 66% | +15.8% / −8.9% | 2.81% | −0.51pp | −3.52 | 0.000 |
| 6 | 2.73% ±0.40 | 3.17% | 76% | +11.9% / −7.5% | 3.14% | −0.40pp | −2.82 | 0.005 |
| 7 | 3.04% ±0.37 | 3.08% | 81% | +12.6% / −7.8% | 3.58% | −0.54pp | −3.07 | 0.002 |
| 8 | 2.92% ±0.34 | 2.97% | 83% | +13.6% / −3.5% | 3.45% | −0.53pp | −3.34 | 0.001 |
| 9 | 3.01% ±0.34 | 2.67% | 84% | +11.6% / −4.4% | 3.19% | −0.17pp | −1.15 | 0.251 |
| 10 | 2.68% ±0.37 | 1.92% | 76% | +12.4% / −6.0% | 3.17% | −0.49pp | −3.13 | 0.002 |

三条结论：

1. **「3 只最优」是 20 个种子的假象**。100 次均值只有 1.43%、中位 0.07%、只有 51% 的种子能赚钱；
   7~9 只才是平台区（均值 2.9~3.0%、中位 2.7~3.1%、八成以上种子为正）。单次种子的年化在
   −10% ~ +18% 之间乱跳，20 次样本的均值误差就有 ±1pp。
2. **仓位从 2 加到 7 是单调改善**（0.96 → 3.04%），因为分散降低了个股运气；8 只以后基本持平并略回落。
3. **v3 在 9 个档位上全部低于 v2**（符号检验 p=0.004），配对 t 检验 8/9 档显著（差值 −0.2 ~ −0.7pp）。
   白线减仓 + 补回带来的换手（7 只档 1856 笔 vs 741 笔）是实打实的成本，收益端没有补偿。

### §26.5 前复权 + J<13（v2 口径）：100 次随机种子

2026-12-03 起全平台统一改用**前复权**价格（`adj_factor / adj_factor[-1]` 缩放 OHLC，
最后一根 bar 等于原始价），选股面板也同步用前复权重建（17.45 万行 / 5739 只 / 6124 天）。

本组测试：v2 口径（无白线减仓、无补回）+ **J<13 面板** + 前复权价 + 止损 11%，
3~10 只 × 100 个随机种子 × 两个窗口 = 1600 次回测。

| 只数 | 全历史均值 ± SE | 中位 | 10~90 分位 | 正收益占比 | 回撤 | 笔数 | 近三年均值 ± SE | 近三年回撤 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 3 | 1.22% ±0.48 | 1.34% | −5.1% ~ 7.5% | 60% | −76% | 352 | 20.1% ±1.5 | −31.5% |
| 4 | 1.71% ±0.42 | 1.88% | −4.7% ~ 6.5% | 71% | −75% | 467 | 20.9% ±1.2 | −28.8% |
| 5 | 2.65% ±0.39 | 2.80% | −1.7% ~ 7.5% | 74% | −72% | 576 | 21.6% ±1.1 | −27.7% |
| 6 | 2.99% ±0.31 | 2.54% | −0.9% ~ 6.9% | 81% | −71% | 689 | 21.8% ±0.8 | −26.6% |
| 7 | 3.07% ±0.29 | 2.92% | −0.2% ~ 6.6% | 86% | −70% | 800 | 22.4% ±0.8 | −25.3% |
| 8 | 3.45% ±0.29 | 3.17% | 0.0% ~ 7.8% | 90% | −69% | 906 | 23.6% ±0.7 | −24.6% |
| 9 | 3.94% ±0.27 | 3.60% | 0.6% ~ 7.7% | 93% | −67% | 1010 | 24.6% ±0.7 | −23.9% |
| 10 | 4.72% ±0.27 | 4.78% | 1.5% ~ 7.9% | 97% | −66% | 1112 | 26.9% ±0.7 | −22.9% |

三条结论：

1. **单调递增到 10 只**，和前两组的形状不同（不复权 + 无 J 时 7 只见顶、10 只回落）。
   加 J<13 之后每天的可选池变小，但质量更整齐，仓位越分散越稳——10 只的正收益占比 97%，
   全历史回撤也从 −76% 收到 −66%。
2. **3 只依然是最差的一档**：全历史 1.22%/年、中位 1.34%、只有 60% 的种子为正；
   与 10 只差 3.5pp/年，约 7 个标准误。上次「3 只更高」确实是 20 个种子的抽样噪声。
3. **口径变化带来的位移**：同样 7 只，不复权+无 J 是 3.58%，前复权+J 是 3.07%；
   但 10 只从 3.17% 升到 4.72%。前复权把分红算进收益（约 +1pp/年），
   同时消除了除权日被当成暴跌的假信号——两组数字不能直接对比，只能各自内部比。

## 26.6 真实成本模型与 3~20 只网格（2026-12-03）

成本口径从「每边固定 `cost_bps`」换成券商真实结构，`b1-gate` 的 `cost_model` 默认 `real`：

| 项目 | 规则 | 方向 |
|---|---|---|
| 佣金 | 万 0.8（0.00008） | 买、卖 |
| 过户费 | 万 0.1（0.00001） | 买、卖 |
| 印花税 | 2023-08-28 前千 1，之后万 5 | 仅卖出 |

单边综合成本：卖出 2023-08-28 前 0.00091、之后 0.00041；买入 0.00009。传 `cost_model="flat"` 可回到旧的 `cost_bps` 口径。

真实成本 + J<13 + 前复权，3~20 只各 100 个随机种子（全历史 / 近三年）：

| 只数 | 全历史年化 | 近三年年化 | 全历史回撤 | 近三年回撤 |
|---|---|---|---|---|
| 3 | 0.62% | 19.8% | −77% | −31.6% |
| 5 | 2.07% | 21.3% | −73% | −27.8% |
| 7 | 2.49% | 22.1% | −71% | −25.5% |
| 10 | 4.14% | 26.6% | −68% | −23.0% |
| 12 | 5.26% | 28.6% | −64% | −21.4% |
| 15 | 5.25% | 28.7% | −64% | −19.5% |
| 20 | 5.33% | 26.2% | −61% | −17.9% |

三点：成本让全历史每档掉 0.1~0.6pp、近三年几乎不动（印花税只在卖出端，被 49% 的持仓时间摊薄）；12~20 只完全平台化；近三年 15 只见顶、20 只回落（笔数 351→455）。

## 26.7 回撤归因：−74% 到底是怎么亏的（2026-12-03）

10 只、真实成本、种子 42、全历史：净值 1.0→1.61（年化 3.96%），最大回撤 −74.4%。

- **只有一个大回撤**：2015-06-04 见顶 → 2024-09-23 见底，2263 个交易日，至今未收复。其余 24 段最深只有 −15.8%。
- **市场只解释一半不到**：段内中证1000 −68.8%，平均仓位 43.7%，Beta 贡献 ≈ −30pp；剩下 −44pp 是选股、换手和摩擦。
- **逐年证据**：2018 年 −37.2%（与指数同步）、2021 年 −25.2% 而指数 +17.8%（纯 alpha 失败年）、2024 年 1-9 月 −28.5%。
- **磨损结构**：1118 笔里 1081 笔是破黄线出场，中位 −2.66%、76% 亏钱，合计仍 +1027；真正止损只有 9 笔（均 −14.2%）。
- **收益集中**：阳线破 5 日线 14 笔均 +49.3%、阴线减仓 8 笔均 +29.3%（合计 +924），胜率 26%、盈亏比 1.48。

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


## 27. 版本 v5：双条件出场

v5 = v4 + 一条出场：**两日累计 ≤ −3.4% 且 当日 ≤ −1.5%** 时清仓。单日 −2.3% 与
「0AMV 破 MA10」两条都保留，进场规则完全不变。

```bash
curl -s -X POST http://127.0.0.1:8777/strategy/run -H 'Content-Type: application/json' -d '{
  "strategy_name": "b1-gate-v5",
  "scope": {"assets":[{"asset_type":"stock","code":"600519.SH"}],
            "start_date":"20240101","end_date":"20261231",
            "frequency":"daily","adjust":"qfq"},
  "params": {"max_positions": 12, "mv_min": 100, "mv_max": 500}
}'
```

`scope.assets` 就是可交易域：只放一只股票，回测里就只有那一只能买。要做全市场回测，
得把候选股票都列进去（200 只中盘股跑一次约 40 秒）。

参数：`two_day_exit=3.4`、`two_day_floor=1.5`（设为 0 即关闭，回到 v4）。代码里对应
`app/strategy/b1_gate.py` 的 `PRESETS` 与 `preset_overrides()`，策略注册名为
`b1-gate-v5`，`GET /strategy` 会列出来。

实测（100 随机种子 / 20 种子）：

| 口径 | v4 年化 / 回撤 | v5 年化 / 回撤 |
|---|---|---|
| ETF 70/15/15（收盘成交） | 15.78% / −18.7% | **15.98% / −18.2%** |
| ETF 70/15/15（开盘成交） | 13.02% / −27.0% | **13.22% / −26.1%** |
| ETF 50/35/15（收盘成交） | 14.55% / −20.0% | 14.77% / −19.3% |
| 个股·小盘 5 只 | 8.81% / −57.6% | 9.17% / −57.4% |
| 个股·中盘 12 只 | 6.73% / −24.3% | 6.49% / −24.3% |
| 个股·大盘 9 只 | 4.76% / −16.4% | 4.45% / −16.6% |

结论：这条规则只在**指数 beta** 上有正贡献（+0.2pp 年化、回撤浅 0.5~0.9pp），在个股
组合上正负参半、幅度都在 ±0.3pp 内，属于噪声边缘。默认仍然关着（`two_day_exit=0`），
要用就显式选 `b1-gate-v5`。

### 27.3 流通市值过滤（mv_min / mv_max）

`b1-gate` 与 `b1-gate-v5` 都接受 `mv_min` / `mv_max`（单位：亿元，流通市值）。
之前 `mv_lookup` 只是回测函数的参数、策略层从没传过，所以网页/HTTP 回测里这两个键
是无效的；已接线（`B1GateStrategy.run()` 读 `data/screen/circ_mv.parquet`，缺失时报错
提示先跑 `scripts/build_mv_map.py`）。

| 桶 | mv_min | mv_max |
|---|---|---|
| 小盘 | 0 | 100 |
| 中盘 | 100 | 500 |
| 大盘 | 500 | 1e9 |

### 27.4 端到端校验（2024-01 ~ 2026-12，200 只随机中盘股，seed 42）

| 策略 | 年化 | 最大回撤 | 成交笔数 | 持仓占比 |
|---|---|---|---|---|
| `b1-gate`（v4） | 9.10% | −8.9% | 183 | 11% |
| `b1-gate-v5` | 7.99% | −11.4% | 176 | 11% |

样本只有 200 只、单种子，只能说明链路通、排序和前面的 100 种子网格一致（v5 在个股上
是噪声）。注意：`scope` 里的资产数决定可选域，资产越少越容易集中在少数几只上。
