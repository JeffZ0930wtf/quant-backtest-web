# 因子选股底座设计

## 1. 背景

当前系统已经具备以下能力：

- 本地 A 股行情数据同步与 parquet 查询。
- 指标库：MA、成交量、成交额、MACD、KDJ、BOLL 等。
- 条件选股模块：基于手工股票池、指定交易日、指标字段、过滤规则和排序规则选出候选股。
- 策略驱动组合回测：前端只选择后端 Python 策略和回测区间，策略内部定义股票池、指标、筛选、排序和仓位规则。
- 个股 K 线工作区：可查看个股历史走势和指标。

当前缺口是：选股能力还偏“行情字段 + 指标字段”的简单模式，无法系统表达市值、板块、指定区间涨跌幅、成交量/成交额窗口统计、自定义指标等更真实的多因子条件。后续真实策略需要在任意交易日调用同一套选股能力，选股页也需要直接展示同样的结果。

因此下一阶段应先抽象“因子选股底座”，让网页选股、组合回测策略、未来真实策略共享同一套因子计算和筛选结果。

## 2. 目标

第一阶段目标：

1. 新增统一因子模型，支持静态因子、行情窗口因子和指标库因子。
2. 新增股票池解析服务，支持 `manual` 和 `all_a`。
3. 让 `ScreenerEngine` 不再直接负责指标计算，而是消费 `FactorEngine` 输出的字段。
4. 组合策略可以声明选股所需因子，并在回测每个调仓日调用同一套选股流程。
5. 条件选股页面可以复用因子选股能力，在指定日期展示条件选股结果。
6. 数据准备阶段根据因子依赖自动扩展所需历史区间。
7. 对全 A 股票池设置第一阶段保护，避免一次请求盲目同步几千只股票导致长时间阻塞。

## 3. 非目标

第一阶段不做：

- 因子持久化缓存表。
- 分钟级因子。
- 复权因子计算。
- 行业中性化、标准化、去极值、因子 IC/IR 分析。
- 因子表达式语言或前端可视化因子编辑器。
- 在线编辑 Python 策略。
- 自动全市场历史行情批量补齐任务。
- 多进程或异步任务队列。
- 严格处理停牌、涨跌停、真实滑点和手续费。

这些能力应在因子模型和数据流稳定后再扩展。

## 4. 核心原则

### 4.1 因子结果是选股的唯一字段来源

选股过滤和排序不再直接依赖散落在 `ScreenerEngine` 内部的行情字段或指标字段。统一流程应为：

```text
股票池 + 交易日 + 因子请求
-> FactorEngine
-> 每只股票的一行字段
-> ScreenerEngine 过滤 / 排序 / limit
```

`ScreenerFilter.field` 和 `ScreenerSort.field` 只能引用因子输出字段或基础行情字段。字段缺失时应返回清晰错误，而不是静默忽略。

### 4.2 指标库继续作为指标因子的计算来源

MA、MACD、KDJ、BOLL 等已有指标不重写。指标类因子通过 `IndicatorRequest` 调用现有指标库，再把最后一个交易日的指标值摊平成字段。

例如：

```text
IndicatorRequest(id="ma", params={"windows": [5, 20]})
-> ma5, ma20
```

后续自定义指标只要注册到指标库，即可被因子选股调用。

### 4.3 策略参数仍在后端 Python 中定义

组合回测前端不暴露因子参数。真实策略中的市值阈值、涨跌幅区间、指标窗口、板块限制、仓位限制等仍由 Python 策略类定义。

条件选股页面可以暴露少量模板参数用于人工查询，但不影响策略驱动回测的后端定义原则。

### 4.4 先保护性能，再扩大全市场能力

`all_a` 股票池第一阶段必须有保护：

- 需要读取本地 `stock_basic`。
- 默认只使用本地已有行情覆盖的股票。
- 如果候选股票超过上限，返回明确错误或截断策略指定的 `max_universe_size`。
- 不在同步请求里自动为全 A 几千只股票逐只补齐长历史。

后续全市场每日数据应通过独立数据任务补齐，不应由一次回测请求隐式触发。

### 4.5 关键实现约束

进入实现前必须固定以下契约：

1. `FactorEngine` 默认输出基础行情字段：`open`、`high`、`low`、`close`、`volume`、`amount`、`trade_date`。
2. API/因子层统一字段单位：`volume=股`、`amount=元`、`pct_chg/return_pct=小数收益率`。
3. 所有 `FactorRequest` 必须通过 `FactorRegistry` 校验。
4. `alias` 对单输出因子表示字段名；对多输出因子表示字段前缀。
5. `return_pct(window=N) = close(trade_date) / close(N 个交易日前) - 1`，需要 `N + 1` 根交易数据。
6. `avg_amount(window=N)` 和 `avg_volume(window=N)` 使用最近 `N` 个有行情交易日，包含 `trade_date`。
7. `UniverseService` 返回 `UniverseResult`，不是单纯的 `list[AssetRef]`。
8. `all_a` 第一阶段 `local_data_only=true`，不自动补齐全市场历史行情。
9. `all_a` 过滤后超过 `max_universe_size` 返回错误，不自动截断。
10. `trade_date` 必须是本地存在行情的交易日；第一阶段不自动回退到前一交易日。
11. `NaN`、`inf`、`-inf` 在 API 响应前统一转为 `null`。
12. 市值因子在 daily basic 接入前标记为 `unavailable`，请求时返回明确错误。
13. `daily_selections` 记录 `selection_date` 和 `execution_date`，避免选股日和交易日混淆。

## 5. 模块结构

新增模块建议：

```text
app/
  universe/
    __init__.py
    models.py
    service.py
  factors/
    __init__.py
    models.py
    registry.py
    engine.py
    calculators.py
```

现有模块调整：

```text
app/screener/
  models.py      # 保留请求/响应/过滤/排序模型，增加 factor_requests
  engine.py      # 改为消费因子字段，不直接计算指标

app/portfolio_strategies/
  base.py        # PortfolioStrategyDefinition 增加 factor_requests
  examples.py    # 示例策略迁移到因子请求
```

## 6. 股票池模型

### 6.1 UniverseDefinition

建议新增：

```python
from typing import Literal

from pydantic import BaseModel, Field


UniverseType = Literal["manual", "all_a"]


class UniverseDefinition(BaseModel):
    type: UniverseType = "manual"
    codes: list[str] = Field(default_factory=list)
    exchanges: list[str] = Field(default_factory=list)
    markets: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    exclude_st: bool = True
    local_data_only: bool = True
    min_list_days: int | None = None
    max_universe_size: int = 500
```

第一阶段字段语义：

- `manual`：使用 `codes`，代码统一规范化为 `000001.SZ` / `600000.SH` / `430047.BJ`。
- `all_a`：从本地 `stock_basic` 读取 A 股列表。
- `exchanges`：可选过滤交易所，例如 `SSE`、`SZSE`、`BSE`。
- `markets`：可选过滤主板、创业板、科创板、北交所等，具体取决于 `stock_basic.market`。
- `industries`：可选过滤本地 `stock_basic.industry`。
- `exclude_st`：第一阶段如果 `stock_basic` 没有 ST 字段，可暂不生效，但必须在 warnings 中说明。
- `local_data_only`：第一阶段对 `all_a` 固定为 `true`，只使用本地已有行情文件的股票，不在选股或回测请求中自动补齐全市场历史。
- `min_list_days`：过滤上市天数不足的股票，避免新股缺历史。
- `max_universe_size`：保护同步和回测耗时。

### 6.2 UniverseService

职责：

```text
UniverseDefinition + trade_date -> UniverseResult
```

建议返回模型：

```python
class UniverseResult(BaseModel):
    trade_date: str
    assets: list[AssetRef]
    raw_count: int
    filtered_count: int
    warnings: list[str] = Field(default_factory=list)
```

规则：

- `manual` 如果代码为空，返回校验错误。
- `all_a` 如果本地无 `stock_basic`，返回明确错误：`stock_basic is missing; sync stock basic first`。
- `all_a` 第一阶段按固定顺序处理：读取 `stock_basic` -> 应用 exchange/market/industry/min_list_days/exclude_st 过滤 -> 当 `local_data_only=true` 时只保留本地已有行情文件的股票 -> 判断数量是否超过 `max_universe_size`。
- `all_a` 过滤后超过 `max_universe_size`，第一阶段返回错误，不自动截断，避免结果不可解释。
- 所有输出统一为 `AssetRef(asset_type="stock", code="xxxxxx.SZ")`。
- `exclude_st`、本地行情过滤等产生的说明进入 `UniverseResult.warnings`，并一路透传到选股响应或回测结果。

## 7. 因子模型

### 7.1 FactorDefinition 与 FactorRegistry

所有 `FactorRequest` 必须先经过 `FactorRegistry` 校验，不能让计算器隐式接受任意 `id`。注册表负责回答：

- 因子是否存在。
- 因子属于哪一类。
- 默认参数是什么。
- 参数是否合法。
- 默认输出字段是什么。
- 至少需要多少根历史 bar。
- 因子当前是否可用。

建议新增：

```python
from typing import Any, Literal

from pydantic import BaseModel, Field


FactorKind = Literal["static", "market", "window", "indicator"]
FactorStatus = Literal["stable", "experimental", "unavailable"]


class FactorDefinition(BaseModel):
    id: str
    kind: FactorKind
    name: str
    description: str
    default_params: dict[str, Any] = Field(default_factory=dict)
    output_fields: list[str] = Field(default_factory=list)
    required_bars: int = 0
    status: FactorStatus = "stable"
```

示例：

```python
FactorDefinition(
    id="avg_amount",
    kind="window",
    name="近 N 日平均成交额",
    description="最近 N 个有行情交易日成交额均值，包含 trade_date。",
    default_params={"window": 20},
    output_fields=["avg_amount_20"],
    required_bars=20,
)
```

市值因子在接入 daily basic 或其他市值数据源前，应注册为 `unavailable`：

```text
total_mv: unavailable
circ_mv: unavailable
```

如果策略请求 `unavailable` 因子，直接返回明确错误：

```text
Factor total_mv is defined but unavailable; daily basic data is not configured.
```

不要用 warning + 全部 `None` 的方式半支持市值因子，否则策略可能把所有股票过滤掉且难以排查。

### 7.2 FactorRequest

建议新增统一因子请求：

```python
from typing import Any

from pydantic import BaseModel, Field


class FactorRequest(BaseModel):
    id: str
    kind: FactorKind
    params: dict[str, Any] = Field(default_factory=dict)
    alias: str | None = None
```

字段规则：

- `id` 是因子类型，例如 `market_cap`、`return_pct`、`avg_amount`、`ma`、`macd`。
- `kind` 决定计算器来源。
- `params` 保存窗口、字段、指标参数等。
- `alias` 可选。设置后输出字段使用 alias；不设置时使用默认字段名。

`alias` 命名规则必须固定：

- 单输出因子：`alias` 表示最终字段名。例如 `return_pct(window=20, alias="ret20") -> ret20`。
- 多输出因子：`alias` 表示字段前缀。例如 `macd(alias="macd_fast") -> macd_fast_dif / macd_fast_dea / macd_fast_macd`。
- MA 这类参数决定多输出的指标同样使用前缀规则。例如 `ma(windows=[5, 20], alias="trend") -> trend_ma5 / trend_ma20`。
- 未设置 `alias` 时使用指标默认输出字段。
- 同一请求内如果产生重复字段名，视为策略配置错误，直接返回明确错误。

### 7.3 因子类别

第一阶段支持四类：

#### static

来自股票基础信息或其他静态表：

```text
industry
market
exchange
list_date
```

市值也属于静态/截面基础因子，但当前本地数据还没有 daily basic 表。第一阶段只在 `FactorRegistry` 中定义为 `unavailable`，不实现真实计算。

建议市值因子字段：

```text
total_mv
circ_mv
```

如果策略请求这些字段，直接返回 unavailable 错误，等接入 daily basic 后再改为 `stable`。

#### market

来自当日行情行：

```text
open
high
low
close
volume
amount
pct_chg
```

API 层统一输出 `volume`，底层兼容 Tushare 的 `vol`。

字段单位约定：

- `volume`：股。底层如为 Tushare `vol`（手），在 API/因子层统一乘以 100。
- `amount`：元。底层如为 Tushare `amount`（千元），在 API/因子层统一乘以 1000。
- `pct_chg`：小数收益率，`0.0123` 表示 `1.23%`。
- `return_pct`：小数收益率，`0.10` 表示 `10%`。

#### window

来自指定历史窗口：

```text
return_pct_n      # 近 N 个交易日涨跌幅
return_pct_range  # 指定起止日期涨跌幅
avg_volume_n
avg_amount_n
max_close_n
min_close_n
volatility_n
```

第一阶段优先实现：

- `return_pct`：支持 `window` 或 `start_date/end_date`。
- `avg_volume`：支持 `window`。
- `avg_amount`：支持 `window`。

窗口基于交易日，不基于自然日。精确口径：

- `return_pct(window=N) = close(trade_date) / close(N 个交易日前) - 1`，需要 `N + 1` 根交易数据，历史不足时输出 `None`。
- `avg_amount(window=N)` 使用最近 `N` 个有行情交易日的 `amount` 平均值，包含 `trade_date`，需要 `N` 根交易数据。
- `avg_volume(window=N)` 使用最近 `N` 个有行情交易日的 `volume` 平均值，包含 `trade_date`，需要 `N` 根交易数据。
- `return_pct(start_date/end_date)` 第一阶段只在手工查询中使用；组合回测优先使用 `window`，避免每个调仓日的区间语义不清。

#### indicator

调用指标库：

```text
ma
macd
kdj
boll
```

输出字段沿用指标 series id：

```text
ma5
ma20
dif
dea
macd
k
d
j
upper
mid
lower
```

如果同一策略多次请求同一指标但参数不同，必须使用 `alias`，并由前缀规则生成不冲突字段。没有 `alias` 且输出字段冲突时，直接返回策略配置错误。

## 8. FactorEngine

### 8.1 输入输出

建议接口：

```python
class FactorEngine:
    def calculate(
        self,
        *,
        trade_date: str,
        assets: list[AssetRef],
        factor_requests: list[FactorRequest],
        market_data: dict[str, pd.DataFrame],
        static_data: dict[str, dict[str, object]] | None = None,
    ) -> FactorResult:
        ...
```

输出：

```python
FieldValue = float | int | str | bool | None


class FactorRow(BaseModel):
    asset: AssetRef
    fields: dict[str, FieldValue]


class FactorResult(BaseModel):
    trade_date: str
    rows: list[FactorRow]
    warnings: list[str]
```

### 8.2 默认基础行情字段

`FactorEngine` 对每只有效股票默认输出基础行情字段，不需要在 `factor_requests` 中显式声明：

```text
open
high
low
close
volume
amount
trade_date
```

因此过滤规则可以直接引用 `close`、`amount`、`volume` 等字段。基础字段属于 `FactorResult` 的默认字段来源，不算用户额外请求的因子。

输出前必须将 `NaN`、`inf`、`-inf` 统一转换为 `None`，API 响应中禁止出现字符串 `"nan"`。

### 8.3 行情历史边界

对每只股票，`FactorEngine` 只能使用 `trade_date` 当日及之前的数据。

在回测场景中：

- 调仓执行日为 `execution_date`。
- 选股计算日为 `previous_date`。
- 因子计算使用 `previous_date` 及之前历史。
- 交易仍在 `execution_date` 发生。

这保持现有组合回测的“前一交易日选股，下一交易日执行”语义，避免未来信息泄露。

`daily_selections` 必须同时记录：

```text
selection_date  # 因子计算日期
execution_date  # 交易执行日期
```

否则前端和历史结果中无法解释“为什么执行日买入的是上一交易日选出的股票”。

### 8.4 trade_date 交易日约束

第一阶段使用严格模式：

- `trade_date` 必须是本地存在行情的交易日。
- 如果 `trade_date` 当天没有任何本地行情数据，返回 400：`No market data found on trade_date; please choose a valid trading day.`
- 不自动回退到前一交易日，避免用户输入日期和结果日期不一致。

后续可扩展：

```text
date_policy: exact | previous_trading_day
```

第一阶段固定为 `exact`。

### 8.5 缺数据行为

第一阶段规则：

- 某股票完全无行情：该股票不进入 `rows`，写 warning。
- 某股票在 `trade_date` 无行情：该股票不进入 `rows`，写 warning。
- 某因子窗口历史不足：字段值为 `None`，不抛错。
- 策略过滤引用 `None` 字段时，由现有过滤规则自然判定为不满足大小比较。
- 策略引用不存在字段：抛出明确错误。

这样可以区分“字段存在但值不足”和“策略配置写错字段名”。

## 9. ScreenerEngine 调整

当前 `ScreenerEngine` 负责：

- 规范化股票池代码。
- 查询每只股票历史。
- 计算基础行情字段。
- 调用指标库。
- 执行过滤和排序。

调整后：

```text
ScreenerRequest
-> UniverseService.resolve()
-> DataPreparationService.prepare()
-> MarketHistoryService.query()
-> FactorEngine.calculate()
-> ScreenerEngine.filter_and_sort()
```

`ScreenerEngine` 第一阶段可保留类名，但职责收缩为：

```text
FactorResult + filters + sort + limit -> ScreenerResponse
```

为了渐进迁移，可以先让 `ScreenerEngine.run()` 内部调用 `FactorEngine`，保持外部 API 不立即大改。

## 10. API 设计

### 10.1 条件选股接口

现有：

```http
POST /screener/run
```

请求建议扩展为：

```json
{
  "trade_date": "20260702",
  "universe": {
    "type": "all_a",
    "industries": ["银行"],
    "exclude_st": true,
    "max_universe_size": 500
  },
  "factors": [
    {"id": "amount", "kind": "market"},
    {"id": "return_pct", "kind": "window", "params": {"window": 20}, "alias": "ret20"},
    {"id": "avg_amount", "kind": "window", "params": {"window": 20}, "alias": "avg_amount20"},
    {"id": "ma", "kind": "indicator", "params": {"windows": [20]}}
  ],
  "filters": [
    {"field": "ret20", "operator": ">", "value": 0.1},
    {"field": "close", "operator": ">", "field_ref": "ma20"},
    {"field": "avg_amount20", "operator": ">", "value": 100000000}
  ],
  "sort": [
    {"field": "avg_amount20", "direction": "desc"}
  ],
  "limit": 50
}
```

兼容规则：

- `indicators` 字段暂时保留。
- 如果请求只有旧 `indicators`，后端自动转换为 `kind="indicator"` 的 factor。
- 新代码优先使用 `factors`。

### 10.2 因子预览接口

第一阶段可新增只读预览：

```http
POST /factors/preview
```

用途：

- 调试某个日期、某个股票池、某组因子的原始字段。
- 前端选股页排查为什么某股票未入选。
- 默认最多返回 100 行，`max_limit=500`，避免全 A 请求一次性返回过大响应。

返回：

```json
{
  "trade_date": "20260702",
  "universe_count": 300,
  "row_count": 280,
  "returned_count": 100,
  "fields": ["close", "amount", "ret20", "ma20"],
  "rows": [
    {
      "asset": {"asset_type": "stock", "code": "600000.SH"},
      "fields": {"close": 10.16, "amount": 915838540.0, "ret20": 0.08, "ma20": 9.97}
    }
  ],
  "warnings": []
}
```

这个接口不是策略回测必需，但对调试因子非常有用。若第一阶段时间紧，可以先只做后端测试，不接前端。

## 11. 组合策略接入

`PortfolioStrategyDefinition` 增加：

```python
factor_requests: list[FactorRequest] = field(default_factory=list)
```

迁移规则：

- 旧 `indicators` 可短期保留。
- 新策略优先写 `factor_requests`。
- `screening_rules` 和 `ranking_rules` 继续沿用现有 `ScreenerFilter` / `ScreenerSort`。

示例策略：

```python
PortfolioStrategyDefinition(
    name="factor-demo",
    universe=UniverseDefinition(type="all_a", industries=["银行"], max_universe_size=200),
    factor_requests=[
        FactorRequest(id="return_pct", kind="window", params={"window": 20}, alias="ret20"),
        FactorRequest(id="avg_amount", kind="window", params={"window": 20}, alias="avg_amount20"),
        FactorRequest(id="ma", kind="indicator", params={"windows": [20]}),
    ],
    screening_rules=[
        ScreenerFilter(field="ret20", operator=">", value=0.05),
        ScreenerFilter(field="close", operator=">", field_ref="ma20"),
        ScreenerFilter(field="avg_amount20", operator=">", value=100000),
    ],
    ranking_rules=[ScreenerSort(field="avg_amount20", direction="desc")],
)
```

策略快照必须保存 `factor_requests` 和解析后的 `universe`，否则历史回测不可解释。

## 12. 数据准备

### 12.1 因子依赖窗口

每个因子需要声明最小历史需求：

```text
market amount          -> 0
window return_pct 20   -> 21 trading bars
indicator ma windows20 -> 20 trading bars
indicator macd         -> 建议 60 trading bars
indicator kdj period9  -> 9 trading bars
```

第一阶段可以先用自然日估算：

```text
required_calendar_days = max_required_bars * 3
```

例如最大窗口 60，则向前取 180 个自然日。后续可接交易日历精确回退。

### 12.2 all_a 数据准备保护

第一阶段规则：

- `manual` 股票池：允许逐只准备行情。
- `all_a` 股票池：默认只检查本地数据，不自动逐只同步。
- 如果 `all_a` 中某些股票缺行情，跳过并写 warning。
- 如果有效股票数为 0，返回运行失败。
- 如果策略显式设置 `allow_auto_sync=True`，第一阶段仍不支持，返回明确错误，避免误触发大规模同步。

这样能先支持“基于已有本地数据的全 A 选股”，同时避免网站请求卡死。

## 13. 前端设计

### 13.1 条件选股页

第一阶段可以保留模板式表单，不做完整因子编辑器。

新增展示：

- 股票池类型：手工 / 全 A。
- 因子模板：例如“近 20 日涨幅 + 成交额 + 均线”。
- 字段列动态来自后端返回。
- warnings 展示缺数据、跳过股票、因子不足等信息。

不建议第一阶段做任意因子编辑器。真实策略仍在后端 Python 定义。

### 13.2 组合回测页

组合回测页继续只展示：

- 策略选择。
- 起止日期。
- 运行按钮。
- 策略说明。

策略说明可增加：

```text
股票池：全 A / 银行 / 最多 200 只
因子：ret20, avg_amount20, ma20
状态：example / stable / experimental
```

不暴露具体阈值，避免把策略参数编辑提前做复杂。

## 14. 错误处理

需要按接口类型明确错误分类。

### 14.1 `/screener/run` 与 `/factors/preview`

这些接口不创建回测记录：

- 请求错误：返回 400 / 422。
- 数据缺失：返回 400。
- 因子计算失败：返回 500。
- warnings 随正常响应返回。

### 14.2 `/portfolio-strategies/run`

请求尚未进入策略运行阶段时，不创建 `backtest_id`：

- `strategy_name` 缺失。
- 日期格式错误。
- 未知策略。
- 因子请求格式错误。

策略已解析并开始运行后，创建 failed 回测记录：

- 未知因子类型。
- 因子参数类型错误。
- `all_a` 超过 `max_universe_size`。
- 过滤或排序字段不存在。
- 未知股票池类型。
- 本地 `stock_basic` 缺失。
- `manual` 股票池行情同步失败。
- 数据准备失败。
- 因子计算器内部异常。
- 全部股票因缺数据被跳过。
- 回测引擎异常。

warnings，不中断：

- 某股票缺行情。
- 某股票窗口历史不足导致字段为 `None`。
- 某静态字段暂不可用。
- `exclude_st` 因本地无 ST 字段暂未生效。

## 15. 测试策略

### 15.1 UniverseService

- `manual` 股票池规范化代码。
- `manual` 空代码报错。
- `all_a` 从本地 `stock_basic` 读取股票。
- `all_a` 支持 industry/market 过滤。
- `all_a.local_data_only=true` 时只保留本地已有行情文件的股票。
- `all_a` 超过 `max_universe_size` 报错。
- 本地缺 `stock_basic` 报错。
- `UniverseResult` 返回 raw_count、filtered_count 和 warnings。

### 15.2 FactorRegistry

- 未知因子 id 报错。
- unavailable 因子请求报错。
- 默认参数能合并到请求参数。
- `required_bars` 能被数据准备阶段读取。
- 多输出因子 alias 前缀生成字段名。

### 15.3 FactorEngine

- 默认输出 open/high/low/close/volume/amount/trade_date。
- market 因子输出字段单位统一为股、元、小数收益率。
- window 因子计算近 N 日涨跌幅。
- window 因子计算近 N 日平均成交额。
- `return_pct(window=20)` 历史不足 21 根时输出 `None`。
- indicator 因子调用现有 MA 指标并输出 ma20。
- 历史不足时字段为 `None`。
- 完全缺行情时写 warning 并跳过股票。
- 重复指标字段冲突时返回明确错误。
- `NaN`、`inf`、`-inf` 输出前转为 `None`。
- 非交易日 `trade_date` 返回明确错误，不自动回退。

### 15.4 ScreenerEngine

- 使用 FactorResult 执行过滤和排序。
- 字段不存在时报错。
- `None` 字段在大小比较中过滤掉。
- 旧 `indicators` 请求仍能工作。

### 15.5 API

- `/screener/run` 支持 factors 请求。
- `/screener/run` 兼容旧 indicators 请求。
- `/factors/preview` 返回字段列表、行和 warnings。
- `/factors/preview` 默认限制返回 100 行，并返回 `returned_count`。
- `all_a` 缺 stock_basic 返回清晰错误。
- screener 请求失败不创建回测记录。

### 15.6 Portfolio Strategy

- 策略快照包含 `factor_requests`。
- 组合回测按因子选股结果生成 daily_selections。
- `daily_selections` 同时包含 `selection_date` 和 `execution_date`。
- `all_a` 策略不自动大规模同步行情。

## 16. 实施顺序建议

1. 新增 `FactorDefinition` 和 `FactorRegistry`。
2. 新增 `UniverseDefinition`、`UniverseResult` 和 `UniverseService`。
3. 新增 `FactorRequest`、`FactorResult`、`FactorEngine`。
4. 先实现默认基础行情字段和 market 因子。
5. 再实现 window 因子。
6. 再接入 indicator 因子。
7. 改造 `ScreenerEngine` 使用 `FactorEngine`。
8. 扩展 `/screener/run` 支持 `factors`，保留旧 `indicators` 兼容。
9. 新增 `/factors/preview`。
10. 扩展 `PortfolioStrategyDefinition` 支持 `factor_requests`。
11. 新增一个因子驱动示例策略。
12. 前端选股页展示动态字段和因子 warnings。
13. 前端组合回测页展示策略股票池/因子摘要。
14. 更新开发日志并提交。

## 17. 已知限制

- 第一阶段市值因子在 `FactorRegistry` 中标记为 `unavailable`，接入 daily basic 或其他市值数据源后再开放。
- `all_a` 第一阶段基于本地已有行情运行，不负责自动补齐全市场历史。
- 因子计算不做缓存，股票池过大时会慢。
- 窗口回退第一阶段可按自然日估算，后续再基于交易日历精确回退。
- 不做复权收益率，涨跌幅基于当前本地未复权日线。
- 不做停牌、涨跌停、ST 精细处理。
