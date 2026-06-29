# 回测引擎第一期设计

## 背景

当前系统已经具备 A 股本地行情读取、策略注册、CLI/API 运行入口，以及标准化回测结果结构。现有示例策略仍在策略内部自行维护现金、持仓、交易记录、净值和指标，这会让后续真实策略重复实现同一套账户逻辑。

第一期回测引擎的目标是把账户和成交计算从策略中剥离出来。策略只表达交易意图，引擎统一生成交易、持仓、净值和指标。

## 目标

- 新增 `app/backtest/` 回测引擎模块。
- 支持日线、单资产、全仓买入、全仓卖出。
- 初始资金按 `1.0` 归一化处理。
- 策略输出 `buy`、`sell`、`hold` 信号。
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
- 使用当前 bar 的 close 价格成交。

### `Portfolio`

职责：

- 维护现金和单资产持仓数量。
- 支持：
  - `buy_all(asset, trade_date, price)`
  - `sell_all(asset, trade_date, price)`
  - `value(close_price)`
- 返回标准 `TradeRecord`。

约定：

- 初始现金为 `1.0`。
- 全仓买入时使用全部现金。
- 全仓卖出时卖出全部持仓。
- 无现金时忽略买入信号。
- 无持仓时忽略卖出信号。

### `BacktestContext`

职责：

- 提供策略在某一交易日可见的信息。
- 包含：
  - `scope`
  - `asset`
  - `current_bar`
  - `history`
  - `position_quantity`

策略可以用 `history` 计算指标，但不直接修改账户。

### `SignalStrategy`

职责：

- 定义信号型策略接口。
- 每个交易日根据上下文返回一个信号：
  - `buy`
  - `sell`
  - `hold`

第一期先让 `ma5-cross` 走该接口。`buy-and-hold` 可以继续保留旧实现，后续再迁移。

## 数据流

1. CLI/API 根据策略名和 `MarketScope` 调用策略运行入口。
2. 策略运行入口从 `MarketHistoryService` 查询行情。
3. 若策略是信号型策略，交给 `BacktestEngine` 执行。
4. 引擎按日期遍历行情：
   - 构造 `BacktestContext`。
   - 调用策略生成信号。
   - `Portfolio` 根据信号执行交易。
   - 记录当日净值。
5. 引擎计算 `PerformanceMetrics`。
6. 返回标准 `StrategyResult`。

## 错误处理

- 缺少 `start_date` 或 `end_date`：沿用当前 `run_strategy` 的 `ValueError`。
- 多资产传入第一期信号引擎：返回明确 `ValueError`。
- 行情为空：返回明确 `ValueError`。
- 不支持的频率或复权模式：沿用 `MarketHistoryService` 校验。

## 测试策略

新增测试覆盖：

- `Portfolio` 全仓买入、全仓卖出、无现金买入忽略、无持仓卖出忽略。
- `BacktestEngine` 可以根据一个固定信号策略生成交易、净值和指标。
- `ma5-cross` 经由引擎运行后，仍能在上穿 MA5 时买入、下穿 MA5 时卖出。
- CLI/API 输出结构保持兼容。
- 全量 `pytest` 和 `ruff` 通过。

## 第一阶段实施顺序

1. 新增 `app/backtest/models.py`，定义信号、上下文和组合模型。
2. 新增 `app/backtest/portfolio.py`，实现单资产归一化组合。
3. 新增 `app/backtest/engine.py`，实现日线单资产回测循环。
4. 调整策略接口，新增信号型策略基类。
5. 改造 `ma5-cross` 使用引擎。
6. 保持 `buy-and-hold` 暂不迁移，避免一次性改动过大。
7. 更新开发日志并提交。
