# 回测引擎第一期设计

## 背景

当前系统已经具备 A 股本地行情读取、策略注册、CLI/API 运行入口，以及标准化回测结果结构。现有示例策略仍在策略内部自行维护现金、持仓、交易记录、净值和指标，这会让后续真实策略重复实现同一套账户逻辑。

第一期回测引擎的目标是把账户和成交计算从策略中剥离出来。策略只表达交易意图，引擎统一生成交易、持仓、净值和指标。

## 目标

- 新增 `app/backtest/` 回测引擎模块。
- 支持日线、单资产、全仓买入、全仓卖出。
- 初始资金按 `1.0` 归一化处理。
- 策略输出 `buy`、`sell`、`hold` 信号。
- 默认避免未来信息泄露：策略信号只允许使用当前交易日之前的历史行情。
- 引擎统一输出现有 `StrategyResult`：
  - `equity_curve`
  - `trades`
  - `metrics`
  - `payload`
- CLI/API 返回结构保持不变。
- 用现有 `ma5-cross` 示例策略验证引擎链路。

## 非目标

第一期不实现以下能力：

- 手续费、印花税、滑点。
- 多资产组合调仓。
- 分钟级回测。
- 涨跌停、停牌、成交量约束。
- 策略参数优化。
- 选股模块。
- 回测任务持久化。

这些能力在引擎边界稳定后再逐步加入。

## 核心模型

### `BacktestEngine`

职责：

- 接收策略、`MarketScope`、行情数据。
- 按交易日期顺序推进。
- 为策略构造每日上下文。
- 执行策略返回的信号。
- 记录交易、净值和绩效指标。
- 返回 `StrategyResult`。

第一期限制：

- 只接受单资产 scope。
- 只支持 daily 数据。
- 使用当前交易日 `open` 价格成交，使用当前交易日 `close` 价格估值。
- 信号在当前交易日开盘前生成，只能基于当前交易日前的历史行情。
- 第一期开盘成交要求行情中存在 `open` 和 `close` 字段；缺少字段时抛出明确错误。

### 执行时序

第一期采用以下时序，避免用当日收盘价生成当日成交信号：

1. 引擎遍历到交易日 `T`。
2. `BacktestContext.history` 只包含 `T` 之前的行情，不包含 `T` 当日 bar。
3. 策略基于 `history` 和只读持仓状态生成 `buy`、`sell` 或 `hold` 信号。
4. 引擎使用 `T` 日 `open` 价格执行信号。
5. 引擎使用 `T` 日 `close` 价格计算当日净值。

这意味着第一期模型是“前一日及更早数据生成信号，下一交易日开盘成交，当日收盘估值”。这比“当日收盘信号、当日收盘成交”更保守，也更适合后续扩展到真实交易约束。

### `Portfolio`

职责：

- 维护现金和单资产持仓数量。
- 支持：
  - `buy_all(asset, trade_date, execution_price)`
  - `sell_all(asset, trade_date, execution_price)`
  - `value(close_price)`
- 返回标准 `TradeRecord`。
- 返回被忽略的信号记录，便于审查连续买入、连续卖出等情况。

约定：

- 初始现金为 `1.0`。
- 全仓买入时使用全部现金。
- 全仓卖出时卖出全部持仓。
- 无现金时忽略买入信号。
- 无持仓时忽略卖出信号。
- 每日均假设可交易；后续引入停牌、涨跌停、成交量约束时，在 `Portfolio` 执行前增加 `check_tradable` 扩展点。

### `BacktestContext`

职责：

- 提供策略在某一交易日开盘前可见的信息。
- 包含：
  - `scope`
  - `asset`
  - `history`
  - `execution_date`
  - `position_quantity`

约定：

- `history` 是只读行情视图，只包含 `execution_date` 之前的行情。
- `history` 第一版提供全部此前历史，不做窗口截断。
- `position_quantity` 是只读状态，用于避免策略重复发出无意义信号；策略不得直接修改账户。
- 策略不接收 `execution_date` 当日完整 bar，避免读取当日 `close`、`high`、`low` 造成未来信息泄露。

### `SignalStrategy`

职责：

- 定义信号型策略接口。
- 每个交易日根据上下文返回一个信号：
  - `buy`
  - `sell`
  - `hold`
- 每个信号型策略可以声明 `required_history_bars`。

第一期先让 `ma5-cross` 走该接口。`buy-and-hold` 可以继续保留旧实现，后续再迁移。

约定：

- 只有 `buy` 和 `sell` 触发交易。
- `hold` 表示无操作。
- `None` 等同于 `hold`，但策略实现应优先显式返回 `hold`。
- 非法信号值由引擎抛出 `ValueError`。
- 当 `history` 长度小于 `required_history_bars` 时，引擎不调用策略，直接按 `hold` 处理。

### 策略元信息

策略注册表需要暴露策略执行类型，避免 CLI/API 入口依赖脆弱的基类判断。

第一期使用两类：

- `signal`：交给 `BacktestEngine` 执行。
- `custom`：沿用策略自身 `run(context)` 的旧模式。

`ma5-cross` 属于 `signal`；`buy-and-hold` 第一阶段保留为 `custom`。

### 结果 schema 兼容性

`StrategyResult.to_dict()` 的字段保持不变：

- `strategy_name`: `str`
- `scope`: `dict`
- `payload`: `dict`
- `equity_curve`: `list[dict]`
- `trades`: `list[dict]`
- `metrics`: `dict`

`TradeRecord` 输出字段保持：

- `trade_date`
- `asset`
- `side`
- `price`
- `quantity`
- `amount`

`PerformanceMetrics` 输出字段保持：

- `start_value`
- `end_value`
- `total_return`
- `max_drawdown`

第一期引擎只能新增字段到 `payload`，不能删除或改名现有顶层字段。

第一期新增到 `payload` 的引擎诊断字段：

- `ignored_signals`: `list[dict]`
  - `trade_date`
  - `asset`
  - `signal`
  - `reason`
- `warnings`: `list[dict]`
  - `code`
  - `message`
  - `start_date`
  - `end_date`

历史数据不足 `required_history_bars` 时，引擎按 `hold` 处理并在 `payload.warnings` 中记录。若整个回测区间都因历史不足未调用策略，净值曲线预期保持 `1.0`，绩效指标预期为零。

## 数据流

1. CLI/API 根据策略名和 `MarketScope` 调用策略运行入口。
2. 策略运行入口从 `MarketHistoryService` 查询行情。
3. 若策略是信号型策略，交给 `BacktestEngine` 执行。
4. 引擎按日期遍历行情：
   - 检查当前交易日是否可交易。第一期总是返回可交易。
   - 若不可交易，记录诊断信息并跳过信号生成和交易执行。
   - 构造 `BacktestContext`。
   - 调用策略生成信号。
   - `Portfolio` 使用当前 `open` 根据信号执行交易。
   - 使用当前 `close` 记录当日净值。
5. 引擎计算 `PerformanceMetrics`。
6. 返回标准 `StrategyResult`。

## 错误处理

- 缺少 `start_date` 或 `end_date`：沿用当前 `run_strategy` 的 `ValueError`。
- 多资产传入第一期信号引擎：返回明确 `ValueError`。
- 行情为空：返回明确 `ValueError`。
- 行情缺少 `open` 或 `close` 字段：返回明确 `ValueError`。
- 策略返回非法信号：返回明确 `ValueError`。
- `history` 长度不足 `required_history_bars`：不报错，按 `hold` 处理并继续记录净值。
- 不支持的频率或复权模式：沿用 `MarketHistoryService` 校验。

## 归一化资金语义

第一期初始资金固定为 `1.0`，所有净值和绩效指标都基于该归一化资金计算。

- `equity_curve.value` 表示账户总资产相对初始资金的倍数。
- `return_rate` 表示相对初始资金的收益率。
- `metrics.total_return` 表示区间总收益率。
- 若未来需要显示实际货币收益，可由前端或上层服务用实际本金乘以归一化净值。

## 测试策略

新增测试覆盖：

- `Portfolio` 全仓买入、全仓卖出、无现金买入忽略、无持仓卖出忽略。
- `Portfolio` 连续买入、连续卖出时能记录被忽略信号及原因。
- `BacktestEngine` 可以根据一个固定信号策略生成交易、净值和指标。
- `BacktestEngine` 的信号时序不包含当日 bar，避免未来信息泄露。
- `BacktestEngine` 使用 `open` 成交、`close` 估值。
- `BacktestEngine` 对非法信号和缺少价格字段给出明确错误。
- `BacktestEngine` 输出的 `payload.ignored_signals` 包含被忽略信号。
- `BacktestEngine` 输出的 `payload.warnings` 包含历史不足诊断。
- `ma5-cross` 经由引擎运行后，仍能在上穿 MA5 时买入、下穿 MA5 时卖出。
- CLI/API 输出结构保持兼容。
- 全量 `pytest` 和 `ruff` 通过。

## 第一阶段实施顺序

1. 新增 `app/backtest/models.py`，定义 `Signal`、`BacktestContext`、`IgnoredSignal` 等模型。
2. 新增 `app/backtest/portfolio.py`，实现单资产归一化组合和被忽略信号记录。
3. 新增 `app/backtest/engine.py`，实现日线单资产回测循环。
4. 调整策略注册表，增加 `strategy_type` 元信息。
5. 调整策略接口，新增信号型策略基类和 `required_history_bars`。
6. 改造 `ma5-cross` 使用引擎。
7. 保持 `buy-and-hold` 暂不迁移，避免一次性改动过大。
8. 更新开发日志并提交。
