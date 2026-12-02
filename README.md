# quant-backtest-web（本地可用版）

本地部署的 A 股回测服务：数据落盘 → 撮合回测 → 绩效评估 → 网页可视化。
本仓库在原项目骨架（FastAPI + parquet/DuckDB + 原生前端）上补齐了**能真实用的回测器**：
交易成本、复权、可交易性、整手、绩效口径全部落地，并用一套自研 0AMV 策略做过
逐笔对拍（与独立参考引擎 2445 行净值 **0 差异**）。

---

## 1. 快速开始

```powershell
cd qbw
C:\Users\赵一洲\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe scripts\serve.py --port 8000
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
# 275 passed
```

---

## 2. 页面能做什么（六个工作区）

| 工作区 | 能力 |
|---|---|
| 行情 | 个股/指数/ETF 日线 K 线 + 多副图（成交量/成交额/MACD/KDJ/自定义）+ 主图叠加（MA/BOLL/自定义）；**不用填日期**，进来就按「3M/6M/1Y/3Y/全部」出图，可滚轮缩放、拖拽平移；标的框支持中文名/拼音/首字母联想 |
| 单标的回测 | 选策略（含 `amv-0amv`）+ 改参数 + 跑回测 + 16 项指标卡 + 净值/回撤图 + 成交明细 + 历史记录 |
| 组合回测 | 多标的等权/加权组合回测，先选后买无未来函数 |
| 选股 | 4 个模板 + 预览 |
| 数据 | 数据状态、覆盖检查、同步记录 |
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
| 单标的回测 / 组合回测 | 净值/回撤图加 **区间切换**（全部/近3年/近1年/近半年），缩放拖动保留 | 没有“标的”可输入，也没有 K 线，所以**不接指标叠加**；但“别让我填日期”的诉求同样成立 |
| 信号卡片 / 成交明细 / 选股结果 | **不动**，保持表格 | 它们是明细表，不是时间序列；硬套图表只会更难读 |

---

## 3. 回测器做了什么（相对原骨架的补齐）

原骨架的时序契约是对的（信号只用 t−1 及以前、t 日开盘成交），但**执行现实性全缺**。这次补齐：

| 项 | 实现 |
|---|---|
| 交易成本 | `app/backtest/costs.py`：佣金 2.5bp（最低 5 元）+ 印花税 5bp（仅卖出）+ 滑点 2bp |
| 复权 | `hfq = raw × adj_factor`、`qfq = raw × adj / adj[-1]`，历史查询额外返回 `raw_close` |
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

---

## 5. Walk-forward 批量验证（证伪工具，不是调参器）

滚动切分：训练窗 756 个交易日 → 测试窗 252 个交易日，步长 = 测试窗（样本外不重叠），
每一折内**只用训练窗**在网格里选参（默认 `peak_stop ∈ {3%,4%,5%,6%} × ma_window ∈ {8,10,13}`，
目标函数 `calmar`），选出的参数只在测试窗跑，样本外日收益首尾相接拼成一条净值。

```powershell
$py = "C:\Users\赵一洲\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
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

**页面**：单标的回测工作区顶部有「今日信号」卡片——持仓徽章、四条触发条件、
下一条指令、数据新鲜度、账本对账按钮。

**定时**：`config/settings.toml` 里 `[scheduler] enabled = true` 后，服务启动即注册
`mon-fri 15:10`（Asia/Shanghai）的定时任务，`/health` 会回显下次运行时间。
`enabled = false` 则不启动后台任务（默认模板就是 false，本机已开）。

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

生成（5594 个标的、约 500KB）。来源三部分：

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
│   ├── api/routes/        # HTTP 层：chart / strategy / backtests / data / screener / signals / assets / settings
│   ├── backtest/          # costs.py、metrics.py、portfolio.py、engine.py（核心撮合）、walkforward.py
│   ├── strategy/          # base.py、registry.py、examples.py、amv.py、sweep.py、runner.py
│   ├── signals/           # service.py（每日信号）、scheduler.py（APScheduler）
│   ├── assets/            # catalog.py（中文名 / 拼音 / 联想）
│   ├── data/              # parquet 存储、DuckDB 查询、tushare provider（HTTP 直连，不依赖 SDK）、预处理
│   ├── market/            # scope / history / availability
│   ├── portfolio_backtest/# 组合回测
│   └── web/static/        # 原生前端（无构建，vendored lightweight-charts）
├── scripts/               # serve.py、build_warehouse.py、build_asset_names.py、run_amv.py、sweep.py、walkforward.py、daily_signal.py、smoke_ui.py
├── tests/                 # 275 个用例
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
4. **每日信号不会自动补数据**：它读的是本地已有行情，`data.fresh` 只做提示。
   要保证信号新鲜，需在收盘后先跑 `build_warehouse.py`（或让定时任务先同步）再算信号。
5. **尚未做纸面跟踪**：没有把每日信号与真实成交/滑点记下来滚动校准，
   所以现在能给的是「按规则今天该做什么」，不是「这套规则实际能赚多少」。
   这是「能指导决策」的最后一段，需要跑 4~8 周。

## 11. 策略编辑与统一回测入口

### 11.1 一个入口，标的数量由你填

「回测」工作区不再区分单标的与组合：**标的框里填几个就是几个**。

- 标的框支持多值（逗号分隔）与中文/拼音首字母联想；
- 策略下拉：内置（`buy-and-hold` / `ma5-cross` / `amv-0amv`）与「我的策略」；
- 开始/结束日期**可以留空**：留空取本地数据全区间；
- 结果：指标卡 + 净值曲线（可切区间）+ 成交明细（标的显示中文名）。

接口层只有 `POST /backtest/run` 一个入口，`universe` 长度 1 与长度 N
走同一条代码路径；**买什么、买多少、什么时候买，全部由策略决定**，
引擎只管撮合、成本、整手、停牌/一字板与绩效。

### 11.2 在网页上写策略

「策略」工作区左侧是策略列表（内置只读 / 我的可编辑），右侧是代码编辑器：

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
- 内置策略（`amv-0amv`）沿用历史状态机，参数在表单里改，代码不可编辑；
- 策略编辑页的「预览」是 40 根合成行情上的试跑，只验证代码能跑通，不是业绩。

## 12. 部署到内网服务器（已在 172.20.158.99 跑起来）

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
scp -i $HOME\.ssh\ccri_ne_ed25519 _tmp2\qbw.tgz ccri_ne@172.20.158.99:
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
ssh -i $HOME\.ssh\ccri_ne_ed25519 -N -L 18777:127.0.0.1:8777 ccri_ne@172.20.158.99
# 浏览器打开 http://127.0.0.1:18777/app
```

开机自启（有 root 时）：`loginctl enable-linger ccri_ne` + 一个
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
  "generated_at": "2026-12-01 16:43:34",
  "summary": {"assets": 5924, "bars": 17589237, "bytes": 817834233, "start": "19901219", "end": "20261201"},
  "total": 5924,
  "offset": 0,
  "limit": 200,
  "rows": [{"code": "600519.SH", "name": "贵州茅台", "start": "20140102", "end": "20261130", "bars": 3138, "bytes": 140011}]
}
```

### 15.3 索引怎么来（为什么快）

- 只读 parquet 的**行组统计**（`ParquetFile.metadata` 里的 min/max），不读数据页；统计缺失时退回只读 `trade_date` 一列。
- 全量 5924 个文件、17.6M 根 K 线：**1.6 秒**建完；之后命中缓存 40~100 毫秒。
- 缓存文件 `data/_coverage_index.json`；签名 = 三类目录里的文件数 + `asset_names.json` 的 mtime/size，任一变化下次请求自动重建。
- 想手动重建：`python scripts/build_coverage.py`（`--limit 20` 可以顺便打印前 20 条）。

### 15.4 页面怎么用

1. 进「数据管理」，面板默认加载股票池（`GET /data/coverage`），顶部一行给出「几只有、什么区间、多少根 K 线、多大」。
2. 搜索框输代码（`600519`）、名称（`茅台`）、或留空看全部；回车或点「查询」。
3. 点表格任意一行，会把 `stock:600519.SH` 填进下面的「检查标的」，再点「检查区间覆盖」就能看这只的明细（`POST /data/availability`）。
4. 「加载更多」每次追加 200 条；「重建索引」等于带 `refresh=true` 再查一次（数据刚同步完时用）。

### 15.5 已知边界

- 名称来自 `data/asset_names.json`（5594 条）：**退市股大多没有名称**，只显示代码。
- 索引只覆盖 `daily`（日线）；`daily_basic` 的覆盖仍在 `/data/status` 里看。
- 一次最多返回 2000 条，全量 5924 条要翻 30 页或直接搜索。
- `/data/status` 的 `daily_ready_ratio` 现在会用 `data/universe/stock_basic.parquet` 当分母兜底（本地 `stock_basic` 只有样板行时不会再出现 >1 的比例）。
## 16. 基准指数与 ETF

下面这批是「主力宽基 + 风格」的标配，`scripts/sync_benchmarks.py` 一条命令补齐，数据落在
`data/index/daily/` 与 `data/etf/daily/`，页面「数据管理 → 入库区间清单」里能看到区间。

### 16.1 补齐了什么

| 指数 | 代码 | 区间 | 行数 | 对应 ETF（同指数规模最大） | ETF 代码 | 规模≈ |
|---|---|---|---|---|---|---|
| 上证指数 | 000001.SH | 1990-12-19 ~ 2026-12-01 | 8775 | 富国上证综指ETF | 510210.SH | 164 亿 |
| 深证成指 | 399001.SZ | 1991-04-03 ~ 2026-12-01 | 8687 | 易方达深证100ETF（代） | 159901.SZ | 37 亿 |
| 创业板指 | 399006.SZ | 2010-05-31 ~ 2026-12-01 | 4008 | 易方达创业板ETF | 159915.SZ | 1427 亿 |
| 科创50 | 000688.SH | 2019-12-31 ~ 2026-12-01 | 1676 | 华夏上证科创板50成份ETF | 588000.SH | 1491 亿 |
| 沪深300 | 000300.SH | 2002-01-04 ~ 2026-12-01 | 6042 | 华泰柏瑞沪深300ETF | 510300.SH | 2399 亿 |
| 上证50 | 000016.SH | 2003-12-31 ~ 2026-12-01 | 5565 | 华夏上证50ETF | 510050.SH | 758 亿 |
| 中证A500 | 000510.SH | 2004-12-31 ~ 2026-12-01 | 5322 | 华泰柏瑞中证A500ETF | 563360.SH | 440 亿 |
| 中证1000 | 000852.SH | 2004-12-31 ~ 2026-12-01 | 5322 | 南方中证1000ETF | 512100.SH | 820 亿 |
| 中证2000 | 932000.CSI | 2013-12-31 ~ 2026-12-01 | 3140 | 华泰柏瑞中证2000ETF | 563300.SH | 76 亿 |
| 红利低波 | H30269.CSI | 2005-12-30 ~ 2026-12-01 | 5080 | 华泰柏瑞中证红利低波动ETF | 512890.SH | 286 亿 |
| 红利低波全收益 | H20269.CSI | 2005-12-30 ~ 2026-11-30 | 5079 | — | — | — |
| 中证500（原有） | 000905.SH | 2014-01-02 ~ 2026-11-30 | 3138 | 南方中证500ETF | 510500.SH | — |

规模 = `fund_share(万份) × 收盘价`，取 2026-11-27（tushare 最新可用日）估算，只用于「挑哪一只」，不进回测。

### 16.2 口径与取舍

- **深证成指没有对应 ETF**，用跟踪深证100的 159901.SZ 代替，回测时别把它当成深证成指的代理做风格归因。
- **红利低波**同时留了价格指数 H30269 与全收益指数 H20269；算「含分红收益」用全收益，和 ETF 对比用价格指数（ETF 净值已含分红再投，两者差异就是分红，约 5%/年）。
- **ETF 存不复权价 + adj_factor**，读取时 `adjust=qfq` 前复权 / `hfq` 后复权；指数 adj_factor 恒为 1。
- 中证A500、中证2000 的 ETF 上市晚（2024-10、2023-09），ETF 历史明显短于指数，做长回测必须用指数。
- 指数历史比原有仓库（2014 起）长得多：上证指数可回溯到 1990，深证成指到 1991，做长期研究不用另找数据。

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
