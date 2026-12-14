# CONTRACT — 回测平台接口契约（所有并行工作者必须遵守）

本文记录平台的数据字段、单位和 HTTP 约定。涉及兼容性的变更应同步更新本文及对应测试。
当前运行环境与目录管理见 [部署说明](../operations/deployment.md)；本文件不规定具体开发机器路径。

## 1. 价格与复权

`MarketScope.adjust` 取值 `none|qfq|hfq`，**回测默认 `qfq`（前复权，2026-12-07 起）**。

- `MarketHistoryService.query(scope)` 必须返回按 `adjust` 处理后的 OHLC（`open/high/low/close`），
  另带 `raw_close` 列（原始不复权收盘），供图表展示。
- 复权公式：`hfq_price = raw_price * adj_factor`；`qfq_price = hfq_price / adj_factor[last]`。
- parquet 存储列固定：`trade_date(int8 str "YYYYMMDD"), open, high, low, close, volume, amount, adj_factor`
  （close 为**不复权收盘**；adj_factor 单独存）。

## 2. 成本模型（`app/backtest/costs.py`）

```python
@dataclass(frozen=True)
class TradeCost:
    commission_bps: float = 0.8      # 佣金，单边，万分之几（0.8 = 万分之 0.8），最低 5 元
    min_commission: float = 5.0      # 单笔最低佣金（元）
    stamp_duty_bps: float = 5.0      # 印花税，仅卖出
    slippage_bps: float = 2.0        # 滑点，单边
    lot_size: int = 100              # 整手
    allow_fractional: bool = False
```

- 买入成本 = 成交额*(commission+slippage)/1e4，且 ≥ min_commission
- 卖出成本 = 成交额*(commission+stamp_duty+slippage)/1e4，且 ≥ min_commission
- 数量：`qty = floor(cash / (price*(1+rate)) / lot_size) * lot_size`（A股/ETF 均 100 份起）

## 3. 交易记录 `TradeRecord`

```python
trade_date: str        # YYYYMMDD
asset: AssetRef
side: Literal["buy","sell"]
price: float           # 实际成交价（已含滑点）
quantity: float        # 股/份，整手
amount: float          # price*quantity（成交额）
fee: float             # 本笔全部费用（佣金+印花税+滑点金额）
reason: str            # "signal" | "ma_break" | "peak_stop" | "amv_stop" | "amv_two_day" | "eod" | "liquidate"
```

## 4. 绩效指标 `PerformanceMetrics`（**符号统一为负**）

```python
initial_value: float      # 起始资金（演示用 1_000_000）
final_value: float
total_return: float       # 0.42 表示 +42%
cagr: float               # 年化，按 252 交易日
max_drawdown: float       # 负数，例 -0.1483
volatility: float         # 年化波动
sharpe: float             # rf=0
sortino: float
calmar: float             # cagr / abs(max_drawdown)
exposure: float           # 持仓天数占比 0~1
turnover: float           # 年化换手（成交额/平均权益/年数）
trade_count: int          # 完整回合数
win_rate: float
avg_trade_return: float
profit_factor: float
```

## 5. HTTP JSON 契约（前端只能依赖这里）

`POST /strategy/run` body：`{"strategy_name": "...", "scope": {...}, "params": {...}}`（params 可省）

响应：
```json
{
  "backtest_id": "20261201-093000-ab12",
  "strategy_name": "amv-0amv",
  "scope": {...},
  "payload": {"...": "策略自定义，前端原样展示"},
  "equity_curve": [{"trade_date":"20161104","value":1000000.0,"return_rate":0.0,"drawdown":0.0}],
  "trades": [{"trade_date":"...","asset":{"asset_type":"etf","code":"512100.SH"},"side":"buy",
              "price":1.0,"quantity":100,"amount":100.0,"fee":0.05,"reason":"signal"}],
  "metrics": {"initial_value":1000000.0, "...": 0.0, "max_drawdown": -0.1483}
}
```

- 所有比率统一用**小数**（0.16 表示 16%），不要百分比。
- `equity_curve[].value` 为账户权益（元）。
- 其它端点保持既有形状；新增字段只能追加，不能改名/删除。

### 5.1 每日信号记录（`app/signals/service.py`）
`GET /signals/latest`、`POST /signals/run`、`GET /signals/{as_of}` 返回同构对象：

```json
{
  "as_of": "2026-11-30",
  "price_code": "512100.SH",
  "params": {"entry_threshold": 4.0, "entry_floor": 2.0, "peak_stop": 0.04,
             "ma_window": 10, "amv_stop": -2.3, "cost_bps": 2.0},
  "position": {"in_position": true, "entry_date": "2026-11-27", "entry_price": 2.464,
               "peak_price": 2.513, "peak_drawdown": 0.0, "close": 2.513,
               "unrealized_return": 0.0199, "holding_days": 1},
  "action": "hold | buy | sell | flat",
  "action_text": "继续持有",
  "reason": "hold | peak_stop | ma_break | amv_stop | entry_single | entry_two_day | none",
  "signal": {"amv_pct": 1.85, "amv_two_day": 13.11, "amv_level": 13393961447744.9,
             "ma": 13393961447744.9, "ma_broken": false,
             "entry_single_hit": false, "entry_two_day_hit": true, "entry_signal": false,
             "amv_stop_hit": false, "peak_stop_hit": false},
  "next_order": {"side": null, "when": null, "reason": null},
  "data": {"last_bar": "2026-11-30", "lag_days": 1, "fresh": true, "message": ""},
  "ledger": {"in_position": false, "entry_date": null, "entry_price": null, "note": ""},
  "reconcile": {"model_in_position": true, "ledger_in_position": false, "match": false},
  "run_metrics": {"...": "同 PerformanceMetrics"},
  "bars": 2445, "trades": 150
}
```

- `held[t]` = 「t 日开盘时已持仓」；引擎最后一根 bar 的 `exit_why="eod"` 是**记账性平仓**，
  不是卖出信号——判定持仓必须排除它。
- `GET /signals/history` 返回 `{"count": n, "signals": [...]}`；
  `GET /signals/ledger` 返回 `{"ledger": {...}, "model": {...}}`，`PUT` 只写 `ledger`。
- 返回联合类型（`dict | JSONResponse`）的路由必须声明 `response_model=None`。

### 5.2 标的名称与联想（`app/assets/catalog.py`）

```json
// GET /assets/search?q=zz1000&limit=10
{"query": "zz1000", "count": 2, "items": [
  {"code":"000852.SH","name":"中证1000","asset_type":"index",
   "pinyin":"zhongzheng1000","initials":"zz1000",
   "label":"中证1000（000852.SH）","ref":"index:000852.SH","available":true}
]}

// GET /assets/catalog  ->  {"count": 5594, "items": [{code,name,asset_type,label,available}]}
// GET /assets/resolve?codes=512100.SH,etf:510300.SH  ->  {"items": {"512100.SH": {...,"label":...}}}
```

- `label` 恒为 `名称（代码）`，前端所有展示只用它，不要自己拼。
- `ref` 恒为 `type:CODE`，可以直接填进 `scope.assets`。
- 名称表来源 `data/asset_names.json`，由 `scripts/ingestion/build_asset_names.py` 生成；`available` 由本地 `data/<type>/daily/code=CODE` 是否存在决定，**一次列目录**得到，不要逐个 `exists()`。

### 5.3 设置（`app/api/routes/settings.py`）

```json
// GET /settings  |  PUT /settings 同构
{"app":{"name":"quant-backtest-web","env":"development"},
 "paths":{"data_dir":"data","result_dir":"results","secrets_file":"config/secrets.json"},
 "tushare":{"has_token":true,"token_masked":"868b…e48b","source":"secrets.json",
            "locked_by_env":false,"editable":true},
 "scheduler":{"running":true,"cron":"mon-fri 18:30","jobs":[{"id":"daily-amv-signal","next_run":"..."}],
              "enabled":true}}
```

- `PUT` body：`{"tushare_token": "...", "scheduler_enabled": true}`，两者都可省；`tushare_token: ""` 表示清除。
- **永不回显完整 token**，只有 `token_masked`。
- `PUT /settings` 必须是 `async def`：`AsyncIOScheduler.start()` 需要事件循环，同步路由跑在线程池里会抛 `RuntimeError: no running event loop`。
- `start_scheduler()` 必须幂等（已在跑就返回），否则设置页重复保存会抛 `SchedulerAlreadyRunningError`。
- token 解析优先级：`TUSHARE_TOKEN` 环境变量 → `config/secrets.json` → `config/settings.toml [tushare] token` → `../amv_bt/.ts_token`；`source` 字段要如实反映。
- 定时任务固定为每个交易日 **18:30**（`mon-fri 18:30`，Asia/Shanghai），先补数据再算信号，见 §5.5。

### 5.4 图表与自定义指标（`app/api/routes/chart.py`、`app/indicators/expression.py`）

`POST /chart/data` 在原有字段之外支持：

```json
{
  "asset": {"asset_type": "etf", "code": "512100.SH"},
  "frequency": "daily",
  "adjust": "hfq",
  "bars": 250,                       // 可选，1..10000；只返回最后 N 根
  "overlays": [{"id": "ma", "params": {}}],
  "panes": [{"id": "volume", "params": {}}],     // 现在允许 0..6 个
  "custom": [
    {"key": "bias", "expression": "close/MA(close,60)-1", "label": "乖离率",
     "location": "overlay", "type": "line", "color": "#f0a020", "params": {}},
    {"key": "vr", "expression": "volume/MA(volume,20)", "location": "pane"}
  ]
}
```

- `start_date`/`end_date` 现在**都可省略**：省略时后端把本地该标的的全区间当作查询区间（前端默认行为）。
- `bars` 的语义是**“算完再截尾”**：指标在完整历史上计算，只把最后 N 根返回。`meta.total_bars` 是本地总根数，
  `meta.bars_returned` 是本次返回根数，`meta.bars_requested` 是请求值。
- `custom[].location`：`overlay` → 主图叠加（`scale=price`）；`pane` → 另开副图（`scale=independent`）。
- `custom[].key` 必须匹配 `^[A-Za-z0-9_\-\u4e00-\u9fa5]+$` 且不可重复（重复 → 422）；最多 8 个。
- 单条表达式非法或除零**不报 422**，只在 `warnings` 里留一条中文说明，其余指标照常返回。
- 表达式 DSL 是手写词法+递归下降，**禁止改成 `eval`**；函数白名单见 `app/indicators/expression.py::FUNCTIONS`，
  窗口参数上限 `MAX_WINDOW=500`，表达式长度上限 `MAX_EXPRESSION_LENGTH=400`。
- 前端只能依赖 `custom:{key}` 这个 id 前缀来着色/加图例，不要自己另起命名。

### 5.5 数据每日更新（`scripts/ingestion/daily_update.py`、`app/api/routes/data.py`）

定时任务每个交易日 18:30 先跑 `daily_update.py` 补数据，再跑每日信号；**tushare 的当日日线通常 17:00 之后才发布**，所以不放在收盘后的 15:10。任一步失败都不阻断下一步：补数据失败时 `/signals/latest` 仍按已有数据出信号，只是 `data.fresh=false`。

```json
// GET /data/last-update  ->  results/last_update.json 原样返回，外加 available
{"available": true, "path": ".../results/last_update.json",
 "started_at": "2026-12-04T15:54:47", "finished_at": "2026-12-04T15:55:31",
 "elapsed_sec": 44.5, "days_updated": 0,
 "amv": {"status": "appended", "days": ["20261201", "20261202", "20261203"],
         "scale": 1.0, "amv_last": 1.43e13, "amv_date": "20261203", "amv_pct": -1.06}}

// POST /data/update-now  ->  同步跑一次 run_data_update_job()
{"status": "ok", "returncode": 0, "elapsed_sec": 44.5, "tail": "..."}
```

- 文件路径固定为 `<项目根>/results/last_update.json`。路由在 `app/api/routes/data.py`（深 3 层），必须用
  `Path(__file__).resolve().parents[3]` 定位项目根；写成 `parents[2]` 会指到 `app/results/`，接口永远
  `available:false`。`app/signals/scheduler.py` 在 `app/signals/`（深 2 层），那边才是 `parents[2]`。
- `GET /data/last-update` **不做字段加工**，文件里有什么就回什么；只剩 `available:false` 时前端显示「还没有记录」。
- `POST /data/update-now` 与定时任务共用 `run_data_update_job()`（子进程 `scripts/ingestion/daily_update.py`，超时 3600s），
  返回后把 `last_update.json` 合并进响应；前端请求超时 15 分钟。
- 补数据只做**增量**：按本地各标的最后一根日线往后补，再追加 0AMV；不会重下全历史。2026-12-07 的一次性全历史补录见 §12.4，不改变每日增量逻辑。

## 6. 文件归属（严禁越界）
| 归属 | 路径 |
|---|---|
| lead（总控） | `app/backtest/**`、`app/strategy/base.py`、`app/core/**`、`app/main.py`、`app/api/**` |
| A1 数据 | `app/data/**`、`app/market/**`、`app/assets/**`、`app/universe/**`、`scripts/ingestion/build_warehouse.py`、`tests/test_data_*`、`tests/test_market_*`、`tests/test_asset_*`、`tests/test_universe_*` |
| A2 前端 | `app/web/static/**`、`tests/test_static_frontend.py` |
| A3 策略 | `app/strategy/amv.py`(新)、`app/strategy/registry.py`、`app/strategy/sweep.py`(新)、`scripts/research/run_amv.py`(新)、`tests/test_amv_strategy.py`(新) |

## 7. 验收口径（0AMV 金标准，禁止改动）

中证1000ETF `512100.SH`，2016-11-04~2026-11-30，2bp 双边成本、1 倍杠杆、次日开盘/14:50 当日成交规则：

- 总收益 +343.9%，年化 16.60%，最大回撤 −14.83%，75 笔，胜率 52%
- 允许误差：年化 ±0.35pp（复权口径差异），笔数必须完全一致（75）
- 数据源：`amv_bt/data/etf512100_qfq.csv`（前复权）与 `amv_bt/data/amv_partial.npy` + `amv_bt/data/calendar.json`
- 0AMV 生产序列现为 8,778 个交易日（1990-12-19 ~ 2026-12-04）；2026-12-07 已按指南针口径对全序列重标定，所有日涨跌幅不变，2014-04-01 后的 3,084 天收益/回撤/成交与旧序列一致；口径见 §12.4。

## 8. 汇报格式（每个工作者结束时）

≤30 行，包含：改了什么文件、跑通了哪条命令（原样粘贴关键输出 3~5 行）、
未解决/需要 lead 决策的点、给其它工作者的接口变化（若有）。

## 9. 统一回测入口与策略编辑（2026-12-01）

### 9.1 只有一个回测入口

`POST /backtest/run`

```json
{
  "strategy": {"name": "amv-0amv", "params": {}},
  "universe": ["etf:512100.SH"],
  "start_date": "20161104",
  "end_date": "20261130",
  "initial_cash": 1000000,
  "adjust": "qfq",
  "persist": true
}
```

- `strategy.name`：内置策略，或 `strategies/` 下的用户策略 key（普通 `Strategy` 或 `PresetStrategy` 包装，见 §9.10）。
- `strategy.source`：直接内联一段策略代码（网页编辑器点「运行」走这条）。
- `strategy.params`：覆盖策略默认参数；`PresetStrategy` 先用源码里的参数快照，再用这里的同名键覆盖；**不得再传 `initial_cash`**（全局字段只在顶层，见 §9.9）。
- `strategy.universe`：可选，策略级标的；仅 `ui.universe.mode="input"` 的策略生效，优先于顶层 `universe`。
- `initial_cash`：回测表单唯一的初始资金字段，默认 1000000；后端注入所有内置策略（dataclass 的 `initial_cash` 字段），对用户策略仍由引擎账户使用。
- `adjust`：默认 `qfq`（前复权），可选 `none` / `qfq` / `hfq`。
- `universe`：`type:code` 字符串数组；**长度 1 就是单标的，N 就是组合**，
  引擎只有一条代码路径。`type ∈ stock/index/etf`。兼容旧客户端的顶层字段；`derived` / `fixed` 策略会忽略它并在服务端按 `ui.universe` 解析（见 §9.9）。
- `start_date/end_date` 可省略：省略时取本地数据全区间。
- 响应与 `/strategy/run` 同构（`equity_curve` / `trades` / `metrics`），
  另带 `payload.entry="backtest/run"` 与 `payload.universe`。

### 9.2 谁决定「买什么、什么时候买」

**策略**。引擎只负责撮合、成本、记账、绩效：

| 语义 | 规则 |
|---|---|
| `ctx.target_weights({...})` / `ctx.buy(...)` / `ctx.sell(...)` | 默认 T 日收盘决策 → **T+1 开盘成交** |
| `when="close"` | T 日收盘价立即成交（14:50 类信号） |
| `ctx.stop(asset, price)` | 次日**盘中**触发，成交价 `max(止损价, 开盘价)` |
| 整手 | 买入向下取整到 100 股；清仓可卖零股 |
| 停牌 / 一字板 | 当日不可成交，`next_open` 委托顺延 |
| 同一标的同向重复下单 | 以最后一次为准 |

### 9.3 策略仓库与代码执行

- 文件：`qbw/strategies/<key>.py`；`key` 正则 `^[a-z][a-z0-9_-]{1,39}$`。
- 接口：`GET /strategies`（内置 + 用户；用户项带 `base` / `universe`，包装策略带 `ui`）、`POST /strategies`、
  `GET/PUT/DELETE /strategies/{key}`、`POST /strategies/validate`。
- **保存前必须编译校验**：语法错误带行号返回 400，坏代码不落盘。
- 执行环境：受限 `exec` 命名空间，只放行 `pd`/`np`/`math`/`datetime`/
  `app.strategy.api` 与少量内置函数；`import os` 之类会被拒绝。
  这挡得住误触，但**不是进程级沙箱**（本机单人工具）。
- 一个文件只能定义一个 `Strategy` 子类，必须实现 `on_bar(ctx)`。

### 9.4 内置策略的例外

`amv-0amv` 等内置策略仍走各自的历史状态机（保证 §7 金标准不变），
但入口、请求体与响应结构与用户策略完全一致；前端不得为它单开接口。

### 9.5 标的写法与期末记账（2026-12-01 补充）

**标的写法**：策略里写标的时，下面三种写法等价，引擎内部会归一成
`universe` 里的那个 key：

| 写法 | 例子 |
|---|---|
| 与 `universe` 相同 | `"etf:512100.SH"` |
| 纯代码 | `"512100.SH"` |
| `AssetRef` 对象 | `ctx.assets[0]`（本身就是 key） |

不在本次 `universe` 里的标的会抛 `ValueError`，`/backtest/run` 返回 **400**，
`detail` 形如 `标的 '510300.SH' 不在本次回测的 universe 里（可选：etf:512100.SH）`。
**禁止静默跳过**：策略写错标的必须是显式错误，不能跑出一条空净值。

**期末记账性平仓**：最后一个交易日收盘后，仍持有的仓位会按当日收盘价生成一笔
`sell`、`reason="eod"` 的成交并计入净值。原因：不平仓的策略（买入持有）否则会得到
`trade_count=0 / win_rate=0`，让人误以为没交易过。前端展示时这一笔要标成
「期末记账」而不是真实卖出。

**`exposure` 定义**：持仓天数 / 回测天数（`_held_days` 计数），不是「净值 > 0 的天数」。
按后者算永远是 100%，没有意义。

**`trade_count` 定义**：已平仓的回合数（`round_trips` 长度），不是成交笔数；
成交笔数看 `trades` 数组长度。

---

## 10. 时点股票池（PIT universe）

`GET /universe/as-of?date=YYYYMMDD` 返回：

```json
{
  "trade_date": "20200302",
  "count": 3797,
  "listed_count": 3797,
  "excluded_st": 0,
  "excluded_suspended": 0,
  "codes": ["000001.SZ", "..."],
  "warnings": [],
  "filter": {"exclude_st": true, "exclude_suspended": true, "local_only": false}
}
```

规则：

1. `list_date <= date` 且（`delist_date` 为空或 `delist_date > date`）才算「当时在市」；
2. `exclude_st=true` 时用 `namechange` 的名称区间判定（名称含 `ST`/`*ST` 即视为 ST）；
3. `exclude_suspended=true` 时用 `suspend_d` 的区间判定，缺表则跳过并给 warning；
4. `local_only=true` 时只返回本地已有日线的标的（用于控制回测规模）；
5. 缺 `stock_basic.parquet` 时返回空列表 + `warnings`，**不抛 500**。

`GET /universe/status` 返回 `stock_basic_rows / namechange_codes / suspend_codes / local_daily_codes / ready`。
---

## 11. 选股（screen）与仓位分配（allocate）契约 —— 已定稿

### 11.1 返回格式固定、条数变化

`ctx.screen()` 永远返回**记录数组**（不是纯代码列表），条数由筛选条件决定：

```json
{"code": "000001.SZ", "name": "平安银行", "score": 1.83, "rank": 1,
 "close": 11.2, "amount": 3.4e8, "extra": {"roc20": 12.4}}
```

策略只依赖字段名，不依赖条数。**同一天、同表达式、同参数、同数据快照必须返回同一结果**（缓存键 `(as_of, expr, params, data_version)`）。

实现细节：`fields` 不是嵌套对象，而是**平铺进行里**（`code/name/score/rank` + 你请求的列），前端表格可以直接映射；排序键用表达式（如 `ROC(close,20) desc`）时，该键也会以同名字段出现在行里。

### 11.2 选股是纯函数：`screen(as_of, expr, universe, ...)`

- `as_of` 必填，只允许使用 `as_of` 收盘及以前的数据；引擎在 `as_of` 之后调用并买入属于未来函数，测试必须拦住。
- `universe` 走 PIT 名单（`/universe/as-of` 同一套逻辑），退市股在退市前照常出现。
- **财务因子必须按公告日**（`ann_date`）而非报告期（`end_date`）对齐；没有公告日数据时禁止使用财务字段。
- 组合条件用表达式内的 `and / or / not`，不做「列表交并差」的字符串拼接。
- `order_by` + `limit` 保留排序与截断，排序信息通过 `score/rank` 传回。
- **布尔表达式 = 过滤器**：根节点是比较或 `and/or/not` 时（如 `close > MA(close,60) and ROC(close,20) > 0`），只返回结果为真的行；数值表达式（如 `ROC(close,20)`）则全部返回、按数值打分。
- `order_by` 可以写任意表达式：`"ROC(close,20) desc"`、`"amount asc"`、`"score desc"`（默认）。
- 板块过滤：`boards`/`exclude_boards` 接受 `main/chinext/star/bse` 与中文别名（`创业板`/`科创板`/`北交所`/`双创`=创业板+科创板），按代码段判断，与数据源无关；返回行必带 `board`，响应必带 `board_summary`。

### 11.3 可交易性：默认拦截，可显式放开

默认（`tradable="strict"`）：

| 情形 | 默认 | 说明 |
|---|---|---|
| 停牌（当日无 K 线或 volume=0） | 禁止买卖 | 订单顺延到下一可交易日 |
| 一字涨停（high==low 且涨幅≥9.5%） | 禁止买入 | 卖不受限 |
| 一字跌停（high==low 且跌幅≤-9.5%） | 禁止卖出 | 买不受限 |
| ST/*ST | 选股默认剔除 | `exclude_st=false` 可放回 |

**口子**：`tradable="loose"` 或单笔 `ctx.buy(..., allow_limit_up=True)` 放开涨停买入；放开后必须记录 `reason="limit_up_open"`，并在绩效里单独统计这部分成交，便于事后判断是不是靠假设赚的钱。

### 11.4 仓位

- 选股只给候选，**权重由策略决定**（`ctx.target_weights`）。
- 用 `ctx.allocate(rows, method="equal"|"score"|"amount", max_holdings, max_weight, min_weight)` 时，引擎负责整手、现金约束、最小仓位，买不进要记账（`insufficient_cash_for_lot`），不能静默跳过。
- 不在新名单里的持仓默认清仓；`ctx.allocate(..., keep_others=True)` 可只调新增/剔除。

### 11.5 成本与容量

- 默认**零市场冲击**（资金量小，按收盘价/开盘价全额成交）。
- 仍保留印花税/佣金/滑点（`TradeCost`）；将来资金变大再加 `impact_bps` 与成交额占比上限，默认关闭。

### 11.6 可复现

每次 run 的 payload 必须记录：`expr`、`params`、`as_of` 序列、命中的 `data_version`、每次 screen 的 `count`。缺少这些字段的 run 视为不合规。
### 11.7 HTTP 接口

`POST /screen/run`：

```json
{"expression": "close > MA(close,20)", "as_of": "20200302", "universe": "all_a",
 "order_by": "score desc", "limit": 50, "exclude_st": true,
 "exclude_suspended": true, "tradable": true}
```

返回 `as_of/expression/universe/scanned/count/data_version/warnings/rows/local_codes`，`rows` 每行 `code/name/score/rank` 加请求字段（默认 `close/amount`）。表达式错误、日期非法、股票池为空都返回 400，`detail` 用中文说明原因。

`GET /screen/fields` 返回可用列、函数、运算符与示例，供前端提示。

策略侧对应 `ctx.screen(...)` 与 `ctx.allocate(...)`，签名与上面一致；每次调用记录进 `engine.screen_calls`（`as_of/expression/count/universe`），随 run payload 一起落盘。

---

## 12. 数据覆盖索引（`GET /data/coverage`）

### 12.1 契约

```
GET /data/coverage?asset_type=stock&q=&limit=200&offset=0&order=code&descending=false&refresh=false
```

- `asset_type` 只接受 `stock` / `etf` / `index`，其他值 **400**：`{"detail": "不支持的资产类型 xxx（可用：stock / etf / index）"}`。
- `rows[]` 字段固定为 `code / name / start / end / bars / bytes`，`start`、`end` 是 `YYYYMMDD` 字符串，`start <= end`。
- `summary` 为全量（不受 `q` 过滤影响）的汇总：`assets / bars / bytes / start / end`。
- `total` 是**过滤后**的条数，`rows` 是当前页；`limit` 上限 2000。
- `name` 来自 `data/asset_names.json`（`app/assets/catalog.py`），缺失时为空字符串（**不是 null**）。
- `generated_at` 是索引生成时间（本地时区 `YYYY-MM-DD HH:MM:SS`）。
- `refresh=true` 立即重扫 parquet 元数据并覆写 `data/_coverage_index.json`；否则按「目录文件数 + 名称表 mtime」判断是否复用缓存。

### 12.2 实现约束

- 索引必须**只读 parquet 元数据**（行组 min/max），不允许为了拿区间把整列读进内存——5926 个文件全量读要几十秒。
- 名称只在建索引时合并一次，**不要**在请求里逐行查名称表。
- 扫描失败的文件跳过并继续，不能让一个坏 parquet 让整个接口 500。

### 12.3 /data/status 口径补充

- 响应新增 `expected_count`：本次口径的分母（该时点在市、或区间内存在过的股票数）。
- 健康度 = `ready / expected_count`，阈值 0.95 / 0.80；`ready_count = 0` 时记为 `missing`。
- 单只标的的覆盖判定按 `list_date` / `delist_date` 收缩期望窗口：`expected_start = max(start_date, list_date)`、`expected_end = min(end_date, delist_date)`；窗口为空视为本来就该没有数据。
- `daily_basic` 与 `daily` 用同一套分母与窗口规则。

### 12.4 全历史区间与 0AMV 前延（2026-12-07）

**一次性补录**（不属于每日增量任务）：

- 个股 daily：5,926 只 / 18,509,017 根，1990-12-19 ~ 2026-12-04；daily_basic：5,926 只 / 18,817,358 根，同区间。
- 补录对象 917 只（daily）+ 947 只（daily_basic），新增 894,849 + 1,234,674 行，失败 0；写盘原子替换，写后逐值断言 2014 年后的旧行未变。
- 交易日历 13,162 行（1990-12-19 ~ 2026-12-31，8,797 个交易日）；universe 5,927 行；名称表 5,949 条。
- 中证500 指数补到 2005-01-04（5,324 行）；510500 ETF 补到 2013-03-15（3,332 行）。
- 备份在 `~/private/qbw/_bak_20261207_backfill/`；补录脚本为一次性运维脚本，不在 `scripts/ingestion/daily_update.py` 里。

**0AMV**：生产读 `amv_bt/data/amv_partial.npy` + `amv_bt/data/calendar.json`，现为 8,778 天（1990-12-19 ~ 2026-12-04）。分两步：

1. **前延**：前 5,694 天由 `data/stock/daily_basic` 按 `amv_bt/ts_amv.py` 的公式重建（原始值留在 `amv_bt/data/amv_pre2014_raw.csv`），仅保留日收益、以旧 2014-04-01 首值 `138,896,933,035` 锚定整体缩放（factor `0.0661773`）后拼接。
2. **重标定**：2026-12-07 以指南针活跃市值 `146,953` 亿元（11:30，-0.61%）为锚，反推 12-04 = `147,854.91498138646` 亿元，全序列乘 factor `1.0581049393342041`。新 12-04 = `14,785,491,498,138.646` 元，新首值 = `3,184,866.3551587393`。

- **所有 8,778 天的日涨跌幅不变**，实测最大偏差 `4.44e-16`；2014-04-01 及以后 3,084 天的收益、回撤、成交与旧序列完全一致（金标准回归通过）。
- 2014-04-01 后的绝对水平也随全序列缩放，不再要求逐值不变；前延段与 2014 后现在同一标尺，可直接看连续曲线。早期样本少、噪声大。
- `amv_bt/data/amv_ts.csv` 是另一套 2014-04 ~ 2026-11 的独立序列，不随本次重标定改动，也不得用它覆盖 npy。
- 回滚：重标定前用 `_bak_amv_rebase_20261207_1300/` 下的 npy/calendar；前延前用 `_bak_amv_extend_20261207_114952/`。

### 11.8 具名选股规则（preset）

内置规则用短 key 引用，HTTP / 策略 / 网页三个入口语义一致。

| 字段 | 说明 |
|---|---|
| `preset` | 规则 key，目前有 `b1`（B1选股）；未知 key → 400「不认识的选股规则」 |
| `expression` | 与 `preset` 互斥：preset 的表达式以服务端为准；同时给且不一致 → 400 |
| 响应 `preset` | 命中的规则 key，未用规则时为 `null` |
| `score` | 规则自定义的强度分（B1 = 上涨日均量 ÷ 下跌日均量） |
| `params` | 规则参数（B1：`window`=20、`ratio`=1.0、`min_days`=3、`j_max`=13）。`j_max` 同时作为表达式参数参与「J 值 < j_max」判断 |

规则定义在 `app/screener/presets.py`：

```python
ScreenPreset(key, name, expression, description, conditions, post_filter, defaults)
POST_FILTERS = {"volume_trend": volume_trend_score}
```

新增规则 = 加一个 `ScreenPreset` +（必要时）一个后置函数；引擎侧不需要改。
后置条件在截面过滤之后逐只执行，返回 `None` 视为不满足，返回数值则作为 `score`。
`GET /screen/presets` 返回 `{presets: [{key, name, expression, description, conditions, defaults}]}`，
`GET /screen/fields` 的 `examples` 里也会带上规则示例（只有 `preset`、没有 `expression`）。


### 9.6 `amv-scale`（分批减仓）语义

| 项 | 约定 |
|---|---|
| 入场 | 与 `amv-0amv` 相同（14:50 规则：信号日收盘价买入） |
| 出场 1 | 盘中峰值回撤 `peak_stop` → 全部卖出，`reason="peak_stop"` |
| 出场 2 | 0AMV 收盘 < MA → 次日开盘全清；同日 ❗ amv_stop 也触发则当日收盘全清，`reason="ma_break"` |
| 出场 3 | 仅 `amv_stop` 触发（未破线）→ 进入分批；每个反弹日卖 `1/tranches`，成交价用当日收盘，全部由 `exit_why="scale"` 归入 `reason="amv_stop"` |
| 明细 | 分批交易的卖出行显示「平均净卖出价」= 累计净回款 / 原始股数；`payload.scale_legs` 给出总腿数，`payload.exit_breakdown` 给出各出场原因笔数 |
| 参数校验 | `tranches` 必须在 1~10，`rebound` 只能是 `amv` / `price`，否则 400 |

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

### 9.8 `amv-v5-portfolio`（固定权重多指数组合，2026-12 增补）

把 v5 闸门（`two_day_exit=3.4` / `two_day_floor=1.5`）套在固定权重的指数腿上。
0AMV 是市场级信号，所有腿同开同关，所以组合结果 = 各腿 v5 净值按权重加权；
`rebalance` 只决定权重是否每天拉回目标。

| 项 | 约定 |
|---|---|
| `sleeves` | `代码:权重` 逗号分隔（中英文逗号/分号都认），每段必须带代码；权重按比例归一化（`idx2000:70,idx500:20,idx300:10` 等价 `idx2000:0.7,idx500:0.2,idx300:0.1`）；空、缺冒号、非正数 → 400 |
| 可识别代码 | `idx2000` / `idx500` / `idx300` / `etf512100_qfq` / `etf510300` / `etf510500`，价格读 `amv_bt/data/*.csv`（与 `amv-0amv` 同一套参考数据） |
| `rebalance` | `none`（默认，权重漂移）/ `daily`（每日收盘拉回目标，不计调仓成本）；其他值 → 400 |
| 出场原因 | v5 两日清仓记为 `reason="amv_two_day"`（§3 新增枚举值） |
| `scope` | 响应里的 `scope.assets` 被改写成三条腿对应的指数代码；请求的 `universe` 只用于行情校验，不参与选股 |
| `payload` | `sleeves[]`（code / asset / weight / trade_count / total_return / cagr / max_drawdown / first_date / last_date）、`rebalance`、`effective_start` / `effective_end`、`two_day_exit_count`、`amv_source` |
| 成交 | 每条腿的买卖按 `weight × initial_cash` 放大；同一腿内 `cash0` 随该腿净值复利，与单标的 `amv-0amv` 口径一致 |
| 注册 | `GET /strategies` 里 name=`amv-v5-portfolio`，默认参数含 `sleeves` / `rebalance` / `two_day_exit` / `two_day_floor` |

### 9.9 策略目录元数据与回测表单（2026-12-07 增补）

`GET /strategies` 的内置策略项额外带 `ui`（用户策略没有）：

```json
{
  "name": "amv-v5-portfolio",
  "strategy_type": "custom",
  "parameters": {"sleeves": "idx2000:0.7,idx500:0.2,idx300:0.1", "rebalance": "none"},
  "ui": {
    "universe": {"mode": "derived", "source": "sleeves", "fallback": "etf:512100.SH",
                 "assets": {"idx2000": "index:932000.CSI", "idx500": "index:000905.SH", "idx300": "index:000300.SH"}},
    "parameters": {"rebalance": {"options": [
      {"value": "none", "label": "不再平衡（买入后权重漂移）"},
      {"value": "daily", "label": "每日再平衡（收盘拉回目标）"}]}}
  }
}
```

- `parameters` 是扁平默认字典，并已过滤全局键 `initial_cash`；`initial_cash` 只由 `POST /backtest/run` 顶层传入，策略参数里出现也无效。
- `ui.parameters.<key>.options[]` 的 `value` 必须与原始参数类型一致（布尔 `true`/`false`，数字为数字）；前端据此渲染 `<select>`，不要再维护第二份枚举表。没有 `options` 的参数仍渲染文本输入。
- `ui.universe.mode` 决定标的栏的归属，共三种：
  - `input`：用户手填。`{"mode":"input","label":"标的","default":"etf:512100.SH","required":true,"hint":"..."}`。`b1-gate` / `b1-gate-v5` 的 `default` 为空、`required=true`、`label="股票池（B1 名单从中选股）"`；前端空值时不允许提交。
  - `derived`：标的由策略参数派生并只读。`source` 是参数名，`assets` 把参数里的代码映射成 `type:code`，`fallback` 用于参数为空或无法识别；前端随 `source` 变化重算。`amv-0amv` / `amv-scale` 用 `source="price_code"`；`amv-v5-portfolio` 用 `source="sleeves"`。
  - `fixed`：`{"mode":"fixed","assets":["etf:512100.SH"],"label":"..."}`；服务端固定用 `assets`，前端只读展示。
  - 没有 `ui.universe` 的策略按 `input` 处理（默认空、必填）；未知 `mode` 也回退 `input`。
- 请求优先级：`input` 策略用 `strategy.universe`，没有再用顶层 `universe`；`derived` / `fixed` 忽略请求里的标的，按 `ui.universe` 解析。最终生效标的写进 `scope.assets` 与 `payload.universe`；`input` 策略两者都为空时返回 400「策略 X 需要标的：请在策略设置里填写至少一个标的」。
- 新增枚举参数时，在 `app/strategy/registry.py` 的 `_PARAMETER_OPTIONS` 写 `{"参数名": {"options": [...]}}`，并在 `STRATEGY_UI` 挂到对应策略；不要在前端硬编码。

### 9.10 策略另存为与 PresetStrategy（2026-12-07 统一）

内置策略只读；回测页「另存为我的策略」不再写 JSON 预设，而是生成一个普通用户策略文件 `<项目根>/strategies/<key>.py`。文件继承 `app.strategy.api.PresetStrategy`，有完整源码，在「策略」工作区与手写策略一样显示、编辑、保存、校验和删除。

```python
from app.strategy.api import PresetStrategy


class Preset_amv_v5_portfolio_a27767(PresetStrategy):
    key = "amv_v5_portfolio_a27767"
    label = "AMV v5 多指数组合 副本"
    base = "amv-v5-portfolio"
    params = {"sleeves": "idx500:1", "rebalance": "daily", ...}
    universe = []
```

```json
// GET /strategies
// -> {"strategies": [内置...], "user": [{"key": "...", "label": "...", "base": "...",
//                                      "universe": [], "params": {...}, "ui": {...}}]}
// 不再返回 presets 字段

// POST /strategies
{"label": "我的 v5", "base": "amv-v5-portfolio",
 "params": {"sleeves": "idx500:1", "rebalance": "daily"}, "universe": []}
// -> {"ok": true, "strategy": {...}}
```

- `label` 1~40 字；`base` 必须是 `has_strategy()` 认可的内置策略；`params` 用 `get_strategy(base, params)` 校验，非法键返回 400。源码保存**完整参数快照**（过滤 `initial_cash` 与 `name`），后续新增参数仍按 base 默认值补齐。
- `key` 由 `app.strategy.strategy_factory` 生成：base 净化后加 6 位 hex，匹配 `^[a-z][a-z0-9_-]{1,39}$`，不会覆盖已有文件。
- `POST /backtest/run` 的 `strategy.name` 直接写该 key（没有 `preset:` 前缀）。`PresetStrategy.__init__` 合并源码 `params`；`run_backtest()` 懒加载 `base` 内置策略，把顶层 `initial_cash` 注入后整段执行，`on_bar()` 不参与回测。
- `input` 包装的 `universe` 写进源码；请求的 `strategy.universe` / 顶层 `universe` 优先，二者都空时回退源码。`derived` / `fixed` 仍按 base 的 `ui.universe` 解析。
- `POST /strategies/validate` 对 `PresetStrategy` 只校验 base/params，然后返回成功并带 warning「这是内置策略的参数包装：运行时整段执行 base，未做合成行情预览。」，`preview=null`；不会跑合成行情。
- `DELETE /strategies/{key}` 只删源码文件，不影响 base、历史回测记录或 `/backtests` 结果。
- 旧 `strategies/presets.json` 已迁移成普通策略文件并删除；`app/strategy/presets.py` 不再被路由使用。

## §13 出场规则与回测记录（2026-12 增补）

- `b1-gate` 的 `big_drop` 默认 `0.0`（关闭）；负值才启用。
- 新增 `shadow_bear_trim`（默认 0.6667）。阴线减仓比例＝该值；阳线固定三档 1/3。
- 破线判定统一为「连续两个交易日收盘在该线下方」，`stage` 只前进不后退。
- `GET /backtests` 的每条 summary 增 `scope` 字段（原样返回创建时写入的 scope），页面用它渲染「参数」列。
- `BacktestRunStore.list()` 默认上限由 100 提升到 500。

## §14 白线减仓与补回（b1-gate v3）

- 参数：`white_trim: bool = True`、`readd_on_signal: bool = True`，与其余出场参数一并透传到 `run_b1_gate_backtest()`。
- 语义：`below_white >= 2` 时卖出 `floor(slot_shares/3/100)*100` 股（不足一手按全部剩余），随后 `below_white` 清零并置 `rearm=True`；当日 B1 名单再次出现该票时把仓位补回 `slot_shares`，成交后 `rearm=False`。
- 黄线仍是最高优先级清仓：`below >= 2` → `exit_why="ma_break"`，与白线减仓互不冲突（同日先减白线、再看黄线）。
- `exit_why` 取值新增 `white_trim`；结果 dict 新增 `readd_count`（补回次数），用于衡量换手代价。
- 记录：网格结果写入同一 `BacktestRunStore`，`scope={"grid": "white-trim-v3", "variant": "full|recent", ...}`，页面「回测记录」可用参数列筛选。
- `b1-gate` 的 `cost_model` 默认 `real`：佣金万 0.8 + 过户费万 0.1（双边）、印花税卖出端 2023-08-28 前千 1、之后万 5；`cost_model="flat"` 回退到 `cost_bps`。
- `b1-gate` 的 `amv_liquidate` 默认 `True`：0AMV 出清信号（跌破 MA10 或 ≤ −2.3%）→ 次日收盘全部清仓，直到新的入场信号前不开仓；`False` 时退化为「只挡新开仓」。
