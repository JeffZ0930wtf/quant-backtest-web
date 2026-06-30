# 组合回测与条件选股设计

## 背景

当前系统已经完成：

- 本地 A 股行情存储、查询、可用性检查和手动 `ensure-scope` 同步。
- 单资产信号型回测引擎。
- 回测结果持久化和历史查询。
- 第一阶段指标库和 `/chart/data` 图表数据接口。

但当前主线仍偏“单股票策略验证”。用户实际目标是个人量化研究网站，需要支持：

- 根据指标和条件在指定日期选股。
- 把条件选股作为独立网站页面直接查看。
- 在组合回测中复用同一套选股逻辑。
- 策略同时对多只股票产生买入、卖出、持有行为。
- 支持个股仓位限制、最大持仓数、买卖规则、调仓规则和风控规则。
- 网站输入股票时使用自然代码格式，例如 `002074`，不要求用户输入 `stock:002074.SZ`。

因此后续开发不能继续围绕旧的单资产引擎扩展，而应新增“条件选股模块 + 组合回测引擎”的主路径。旧单资产引擎保留为示例策略和回归测试路径。

## 目标

- 建立统一的股票代码规范化能力，让网站输入 `002074` 或 `002074.SZ` 均能解析为 `stock:002074.SZ`。
- 在策略运行和选股运行前自动准备数据：检查本地覆盖范围，缺失时调用 Tushare 同步。
- 新增条件选股模块，支持任意指定日期的条件选股。
- 让条件选股模块可同时被网站页面和组合回测引擎调用。
- 新增组合回测引擎，支持多股票持仓、目标权重调仓、交易记录、持仓快照和组合净值。
- 定义组合策略必备元素，使后续真实策略可以稳定扩展。
- 重排网站页面路线，把“条件选股”和“组合回测”作为独立页面。

## 非目标

第一期不实现：

- 分钟级或 Tick 级回测。
- 融资融券、做空、期权、期货。
- 复杂订单撮合、盘口成交、逐笔成交。
- 多账户、多用户权限。
- 策略脚本在线编辑器。
- 真实交易下单。
- 机器学习训练流水线。

第一期允许保留简化假设：

- 默认日线级别交易，不在回测页面强调“日线”。
- 第一版成交价使用次日开盘价或当日开盘价的固定约定，必须在组合回测设计中写清。
- 手续费、滑点、涨跌停、停牌先作为扩展点预留，第一版可关闭。

## 当前问题

### 标的输入不符合使用习惯

当前前端要求：

```text
stock:000001.SZ
```

目标网站输入应支持：

```text
002074
002074.SZ
600000
600000.SH
```

API 内部仍使用结构化资产：

```json
{"asset_type": "stock", "code": "002074.SZ"}
```

原因：内部结构化资产便于区分股票、指数、板块；网站输入则应对个人使用友好。

### 回测缺失数据时不会自动同步

当前已有：

- `DataAvailabilityService`
- `ScopeSyncService`
- `POST /data/ensure-scope`

但 `POST /strategy/run` 只查询本地 parquet。缺失股票行情时，回测直接失败：

```text
No market data for asset: stock:002378.SZ
```

后续应在回测和选股前统一调用数据准备服务。

### 单资产引擎不能表达组合持仓

当前 `BacktestEngine` 明确只支持一个资产：

```text
BacktestEngine first phase supports exactly one asset.
```

当前 `Portfolio` 只有：

```text
cash
position_quantity
```

它不能表达：

- 同时持有多只股票。
- 每只股票不同数量和市值。
- 单股仓位上限。
- 持仓快照。
- 组合调仓。

因此不能在旧 `Portfolio` 上做小修小补，应新增组合模型。

## 总体架构

新增四个模块：

```text
app/assets/
  normalization.py       # 股票代码输入规范化

app/data/preparation.py  # 回测/选股前的数据准备

app/screener/
  models.py              # 条件选股请求、规则、结果模型
  engine.py              # 指定日期执行条件选股
  rules.py               # 条件判断与排序

app/portfolio_backtest/
  models.py              # 组合回测请求、持仓、交易、结果模型
  portfolio.py           # 多股票组合账户
  engine.py              # 组合回测循环
```

数据流：

```text
网站输入股票池/日期/指标条件/买卖规则/仓位限制
        ↓
资产输入规范化
        ↓
数据准备服务检查并同步行情
        ↓
指标库计算指定股票池的指标
        ↓
ScreenerEngine 输出指定日期候选股
        ↓
PortfolioBacktestEngine 生成目标权重并调仓
        ↓
输出组合净值、持仓快照、交易记录、每日选股结果
```

## 股票代码规范化

新增 `normalize_stock_code(input_text: str) -> AssetRef`。

规则：

- 去除前后空格。
- 接受 `002074`、`002074.SZ`、`stock:002074.SZ`。
- `0`、`2`、`3` 开头默认补 `.SZ`。
- `6`、`9` 开头默认补 `.SH`。
- 已带 `.SZ` 或 `.SH` 时保留。
- 其他市场后缀第一期拒绝。
- 空字符串、非 6 位数字、无法判断市场时返回明确错误。

示例：

| 输入 | 输出 |
| --- | --- |
| `002074` | `stock:002074.SZ` |
| `300750` | `stock:300750.SZ` |
| `600000` | `stock:600000.SH` |
| `002074.SZ` | `stock:002074.SZ` |

前端只展示代码格式，不展示内部 `stock:` 前缀。

## 数据准备服务

新增 `DataPreparationService`，统一用于：

- 策略回测。
- 条件选股。
- 图表加载。

接口：

```python
prepare(scope: MarketScope) -> DataPreparationResult
```

行为：

1. 调用 `DataAvailabilityService.check(scope)`。
2. 对不覆盖请求区间的股票调用 `ScopeSyncService.ensure(scope)`。
3. 同步后再次检查覆盖情况。
4. 返回每只股票的状态。

结果模型：

```text
asset
before_availability
after_availability
synced
sync_rows
status: ready | missing | sync_failed
message
```

错误处理：

- Tushare token 缺失：返回可读错误，不启动回测。
- Tushare 返回空数据：标记该股票 `missing`，选股时可跳过，回测时按策略配置决定跳过或失败。
- 数据同步异常：标记 `sync_failed`，保留错误消息。

第一期策略：

- 单股票回测：目标股票缺数据则尝试同步；同步后仍缺失则失败。
- 条件选股：股票池中部分股票缺失可跳过，并在结果 warnings 中列出。
- 组合回测：默认跳过缺失股票；如果所有股票都缺失则失败。

## 条件选股模块

条件选股模块是独立能力，不属于回测引擎内部。

### 输入模型

```json
{
  "trade_date": "20260630",
  "universe": {
    "type": "manual",
    "codes": ["002074", "002378", "600000"]
  },
  "indicators": [
    {"id": "ma", "params": {"windows": [5, 20]}},
    {"id": "macd", "params": {"fast": 12, "slow": 26, "signal": 9}}
  ],
  "filters": [
    {"field": "close", "operator": ">", "value": 5},
    {"field": "ma5", "operator": ">", "field_ref": "ma20"},
    {"field": "amount", "operator": ">=", "value": 100000000}
  ],
  "sort": [
    {"field": "amount", "direction": "desc"}
  ],
  "limit": 20
}
```

### 股票池

第一期支持：

- `manual`：手工股票列表。
- `all_a`：全 A 股票池，依赖本地 `stock_basic`。

后续扩展：

- 指数成分股。
- 行业/板块股票池。
- 自定义保存的股票池。
- 排除 ST、北交所、新股、停牌等规则。

### 指标调用

选股模块复用 `app/indicators/`：

- 对每只股票取足够历史窗口。
- 调用指标计算器。
- 在指定 `trade_date` 抽取指标值。
- 把指标值和基础行情字段合并成一行候选数据。

第一期只支持当前指标库已有指标：

- MA
- BOLL
- volume
- amount
- MACD
- KDJ

### 条件表达式

第一期支持简单条件：

```text
field operator value
field operator field_ref
```

支持操作符：

```text
>, >=, <, <=, ==, !=
```

所有条件默认 `AND`。

后续再扩展：

- `OR`
- 分组条件
- 公式表达式
- 分位数条件

### 输出模型

```json
{
  "trade_date": "20260630",
  "universe_count": 3000,
  "candidate_count": 18,
  "results": [
    {
      "asset": {"asset_type": "stock", "code": "002074.SZ"},
      "rank": 1,
      "fields": {
        "close": 12.3,
        "amount": 180000000,
        "ma5": 12.1,
        "ma20": 11.4,
        "dif": 0.2,
        "dea": 0.1
      }
    }
  ],
  "warnings": []
}
```

## 组合策略模型

组合策略由以下元素组成：

```text
name
universe
indicators
screening_rules
ranking_rules
buy_rules
sell_rules
position_limits
rebalance_rules
risk_rules
```

### 股票池 `universe`

定义策略每天从哪些股票中寻找机会。

示例：

```json
{"type": "all_a"}
```

或：

```json
{"type": "manual", "codes": ["002074", "002378", "600000"]}
```

### 指标 `indicators`

声明策略需要哪些指标。

示例：

```json
[
  {"id": "ma", "params": {"windows": [5, 20]}},
  {"id": "macd", "params": {}}
]
```

### 选股规则 `screening_rules`

决定候选股票。

示例：

```json
[
  {"field": "ma5", "operator": ">", "field_ref": "ma20"},
  {"field": "amount", "operator": ">=", "value": 100000000}
]
```

### 排序规则 `ranking_rules`

候选过多时决定优先买哪些。

示例：

```json
[{"field": "amount", "direction": "desc"}]
```

### 买入规则 `buy_rules`

决定候选股是否进入持仓。

第一期可以等同于“通过选股且进入排名前 N”。

后续扩展：

- 突破买入。
- 回踩买入。
- 指标金叉买入。
- 风险过滤后买入。

### 卖出规则 `sell_rules`

决定已有持仓是否卖出。

第一期支持：

- 不再满足选股条件则卖出。
- 跌破某个指标则卖出。
- 排名掉出前 N 则卖出。

后续扩展：

- 止盈。
- 止损。
- 最大持仓天数。
- 交易日历事件。

### 仓位限制 `position_limits`

第一期支持：

```json
{
  "max_positions": 10,
  "max_weight_per_asset": 0.1,
  "cash_reserve": 0.0
}
```

含义：

- 最多持有 10 只股票。
- 单只股票目标仓位不超过 10%。
- 可保留现金比例。

### 调仓规则 `rebalance_rules`

第一期支持：

```json
{"frequency": "daily"}
```

虽然回测默认日线交易，但调仓频率仍是策略规则。后续可扩展为 weekly、monthly、custom_dates。

### 风控规则 `risk_rules`

第一期只预留结构，不强制实现复杂风控。

后续支持：

- 单票最大亏损。
- 组合最大回撤停机。
- 行业集中度上限。
- 停牌/涨跌停不可交易约束。

## 组合回测引擎

新增 `PortfolioBacktestEngine`，不替换旧 `BacktestEngine`。

### 回测循环

第一期按交易日循环：

```text
for trade_date in trading_dates:
    准备截至 trade_date 前一日的历史数据
    对股票池运行 ScreenerEngine
    对已有持仓运行 sell_rules
    对候选股票运行 buy_rules
    生成目标权重
    按执行价调仓
    用收盘价估值
    记录持仓、交易、净值、当日选股结果
```

时序原则：

- 选股和信号只使用执行日前已知数据。
- 成交使用执行日开盘价。
- 估值使用执行日收盘价。
- 如果后续引入 T+1、停牌、涨跌停，放入交易可行性检查点。

### 目标权重

第一期推荐策略输出目标权重，而不是逐笔买卖信号。

原因：

- 组合策略天然需要仓位分配。
- 选股结果变化后，引擎可以统一计算买卖差额。
- 单股仓位限制、最大持仓数、现金保留更容易实现。

目标权重示例：

```json
{
  "002074.SZ": 0.1,
  "002378.SZ": 0.1,
  "600000.SH": 0.1
}
```

权重总和不超过 `1 - cash_reserve`。

### 多股票组合账户

新增 `PortfolioAccount`：

```text
cash
positions: dict[asset_key, Position]
```

`Position`：

```text
asset
quantity
last_price
market_value
weight
```

核心方法：

```text
rebalance(target_weights, execution_prices, trade_date)
value(close_prices)
snapshot(close_prices)
```

### 输出模型

组合回测结果包含：

```text
strategy_name
scope
equity_curve
trades
positions
daily_selections
metrics
payload
warnings
```

`positions` 为每日持仓快照：

```json
{
  "trade_date": "20260630",
  "cash": 0.05,
  "total_value": 1.12,
  "positions": [
    {
      "asset": {"asset_type": "stock", "code": "002074.SZ"},
      "quantity": 1000,
      "close_price": 12.3,
      "market_value": 0.12,
      "weight": 0.1071
    }
  ]
}
```

## API 设计

### `POST /assets/normalize`

用于前端输入校验和预览。

请求：

```json
{"input": "002074"}
```

响应：

```json
{
  "asset": {"asset_type": "stock", "code": "002074.SZ"},
  "display_code": "002074.SZ"
}
```

### `POST /screener/run`

运行指定日期条件选股。

第一期同步执行，返回完整结果。

### `POST /portfolio-backtest/run`

运行组合回测。

第一期同步执行，并复用现有 backtest run 持久化机制，生成 `backtest_id`。

### `GET /portfolio-backtests`

第一期可复用现有 `/backtests`，但结果 payload 需要标记：

```json
{"run_type": "portfolio"}
```

后续再拆独立列表。

## 网站页面规划

### 页面 1：策略回测

用于组合回测。

控件：

- 策略选择。
- 股票池选择。
- 起止日期。
- 最大持仓数。
- 单股最大仓位。
- 运行回测。

展示：

- 组合净值。
- 指标摘要。
- 每日持仓。
- 交易记录。
- 每日选股结果。

### 页面 2：条件选股

用于指定日期直接查看选股。

控件：

- 选股日期。
- 股票池。
- 条件模板或策略。
- 排序字段。
- 结果数量。

展示：

- 候选股票表。
- 指标值。
- 排名。
- 过滤 warnings。
- 点击股票跳转图表页。

### 页面 3：图表工作台

用于查看个股、指数、大盘走势。

控件：

- 股票/指数代码。
- 日线、周线、月线展示周期。
- 复权类型。
- 主图指标。
- 副图指标。

说明：

- 这里的周线/月线切换用于行情展示，不代表回测交易颗粒度。
- 回测默认日线交易，不在回测表单强调。

### 页面 4：数据管理

用于查看数据覆盖和手动同步。

展示：

- 本地数据目录。
- 股票基础信息状态。
- 行情覆盖范围。
- 单股票同步。
- 股票池批量同步。

## 开发阶段重排

### 阶段 A：输入规范化与自动数据准备

交付：

- `app/assets/normalization.py`
- `DataPreparationService`
- 前端单股票输入从 `stock:000001.SZ` 改成 `000001`。
- `POST /strategy/run` 缺数据时自动同步。
- 错误信息区分 token 缺失、同步失败、无数据。

### 阶段 B：条件选股模块

交付：

- `app/screener/`
- `POST /screener/run`
- 指定日期选股结果。
- 复用指标库。
- 手工股票池和全 A 股票池。

### 阶段 C：条件选股页面

交付：

- 网站新增条件选股页面。
- 表格展示候选股、指标值、排名、warnings。
- 股票点击跳转图表页。

### 阶段 D：组合回测引擎

交付：

- `app/portfolio_backtest/`
- 多股票 `PortfolioAccount`
- 目标权重调仓。
- 持仓快照。
- 组合净值和交易记录。
- 组合回测 API。

### 阶段 E：组合回测页面

交付：

- 策略回测页面改为组合策略入口。
- 展示组合净值、交易、持仓、每日选股。
- 历史回测支持组合结果详情。

### 阶段 F：图表工作台前端

交付：

- Lightweight Charts 本地 vendor 文件。
- 个股/指数行情页面。
- 日线、周线、月线展示切换。
- 主图/副图指标叠加。

## 测试策略

### 输入规范化测试

- `002074` -> `002074.SZ`
- `600000` -> `600000.SH`
- `002074.SZ` 保持不变
- 非 6 位数字报错
- 空输入报错

### 数据准备测试

- 本地数据已覆盖时不调用同步。
- 本地数据缺失时调用同步。
- 同步后仍缺失时返回 missing。
- token 缺失时返回 sync_failed。

### 条件选股测试

- 手工股票池可选出符合条件股票。
- 指标字段可参与过滤。
- `field_ref` 条件可比较两个指标。
- 排序和 limit 生效。
- 部分股票缺数据时输出 warning。

### 组合回测测试

- 多股票目标权重生成交易。
- 单股最大仓位限制生效。
- 最大持仓数限制生效。
- 卖出规则触发后持仓消失。
- 每日持仓快照和净值计算正确。
- 数据缺失股票被跳过并记录 warning。

### API 测试

- `/screener/run` 成功返回候选股。
- `/portfolio-backtest/run` 成功返回 `backtest_id`。
- 参数非法返回 422。
- 规则字段不存在返回 400。

## 风险与边界

- 全 A 股票池逐日计算指标会比单股票慢。第一期可以先手工股票池和小规模全 A 测试，再做缓存。
- 条件表达式不能一开始做成任意 Python 表达式，否则安全和可测试性差。第一期使用结构化规则。
- 组合回测不能复用单资产 `Portfolio`，否则后续会反复返工。
- 自动同步会消耗 Tushare 调用额度，需要在数据准备结果中明确 synced、rows 和失败原因。
- 周线/月线属于图表展示能力，不应混入回测交易频率。

## 下一步建议

下一步先实施阶段 A：输入规范化与自动数据准备。

原因：

- 这是你当前测试时已经遇到的实际阻塞。
- 它不依赖组合引擎，改动范围较小。
- 后续条件选股和组合回测都会复用数据准备服务。
- 先解决“输入代码”和“缺数据自动同步”，可以让当前单资产示例策略继续可用。
