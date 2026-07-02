# 策略驱动组合回测与结果展示设计

## 1. 背景

当前网站已经具备以下能力：

- 单股示例策略回测。
- 条件选股模块。
- 手动股票池组合回测。
- 个股 K 线与指标工作区。
- 本地行情同步与本地 parquet 查询。

但当前组合回测仍然偏“表单参数驱动”：前端暴露股票池、最大持仓、单股上限、现金保留等字段，后端固定走 `portfolio-screener` 逻辑。这不符合后续真实策略开发方式。真实策略应该由后端 Python 代码定义，包括选股指标、买卖条件、持仓约束、仓位规则和策略元信息；前端只负责选择策略和回测区间。

本设计用于把组合回测升级为“后端 Python 策略驱动”，并同步增强前端结果展示。

## 2. 目标

第一阶段目标：

1. 前端只暴露组合策略选择、起始日期和结束日期。
2. 策略参数、选股规则、买卖规则、仓位限制全部在后端 Python 策略类中定义。
3. 后端提供组合策略注册表，前端从接口获取可用策略列表。
4. 后端新增策略驱动组合回测入口，按策略名找到 Python 策略并运行。
5. 回测结果新增个股收益归因，前端展示最大收益个股和最大亏损个股。
6. 前端净值曲线升级为带坐标轴的可读图表，保留轻量实现，不引入新的前端构建链。
7. 保留当前本地单用户、本地文件持久化架构。

## 3. 非目标

第一阶段不做：

- 前端暴露策略参数编辑器。
- 在线编辑 Python 策略代码。
- 多账户、多用户、权限系统。
- 分钟级回测。
- 真实撮合、滑点、手续费、涨跌停和停牌约束。
- 行业归因、风格因子归因、时间加权收益归因。
- 异步任务队列、WebSocket 进度推送。
- 周线/月线策略回测。

这些能力可以在策略接口稳定后继续扩展。

## 4. 核心原则

### 4.1 策略在后端

策略必须以 Python 类形式存在于后端。前端只知道策略的：

- `name`
- `display_name`
- `description`

前端不直接知道：

- 指标参数。
- 买入条件。
- 卖出条件。
- 最大持仓数。
- 单股最大仓位。
- 现金保留。
- 排序规则。

### 4.2 结果结构统一

策略驱动组合回测仍然返回现有组合回测结果形状：

- `equity_curve`
- `trades`
- `positions`
- `daily_selections`
- `metrics`
- `payload`
- `warnings`

在此基础上新增：

- `asset_contributions`
- `best_asset`
- `worst_asset`

这样前端可以统一渲染历史记录和本次运行结果。

### 4.3 图表不承担业务计算

前端只渲染后端结果。最大收益/最大亏损个股由后端根据交易和持仓计算，前端不从交易表临时推断，避免口径不一致。

## 5. 后端架构

新增模块：

```text
app/
  portfolio_strategies/
    __init__.py
    base.py
    registry.py
    examples.py
```

### 5.1 `PortfolioStrategy`

策略基类定义策略元信息和策略配置生成逻辑。

```python
from dataclasses import dataclass

from app.indicators.models import IndicatorRequest
from app.portfolio_backtest.models import PositionLimit
from app.screener.models import ScreenerFilter, ScreenerSort, ScreenerUniverse


@dataclass(frozen=True)
class PortfolioStrategyDefinition:
    name: str
    display_name: str
    description: str
    universe: ScreenerUniverse
    indicators: list[IndicatorRequest]
    screening_rules: list[ScreenerFilter]
    ranking_rules: list[ScreenerSort]
    position_limits: PositionLimit


class PortfolioStrategy:
    name: str
    display_name: str
    description: str

    def build(self) -> PortfolioStrategyDefinition:
        raise NotImplementedError
```

第一阶段策略输出仍然可以适配当前 `PortfolioBacktestRequest`：

```text
PortfolioStrategy.build()
  -> PortfolioStrategyDefinition
  -> PortfolioBacktestRequest
  -> PortfolioBacktestEngine.run()
```

这样可以复用当前组合回测引擎，不立即重写执行器。

### 5.2 策略注册表

`registry.py` 提供：

```python
def list_portfolio_strategies() -> list[PortfolioStrategy]:
    ...

def get_portfolio_strategy(name: str) -> PortfolioStrategy:
    ...
```

未知策略抛出：

```text
Unknown portfolio strategy: <name>
```

API 层转换为 HTTP 400。

### 5.3 示例策略

第一阶段保留一个示例策略，例如：

```text
ma-volume-breakout
```

策略含义：

- 使用手动固定股票池，第一版可先包含 `000001`、`600000`、`601799`。
- 使用已有指标库中的均线和成交额。
- 选股条件：短均线强于长均线，成交额非空。
- 排序：按成交额降序。
- 最大持仓数：5。
- 单股最大仓位：20%。
- 现金保留：0。

该策略不是最终投资策略，只用于打通“后端 Python 策略驱动”链路。后续真实策略按同一接口新增。

## 6. API 设计

### 6.1 获取组合策略列表

```http
GET /portfolio-strategies
```

响应：

```json
[
  {
    "name": "ma-volume-breakout",
    "display_name": "均线放量突破",
    "description": "示例组合策略：均线过滤、成交额排序、固定仓位约束。"
  }
]
```

### 6.2 运行策略驱动组合回测

新增接口：

```http
POST /portfolio-strategies/run
```

请求：

```json
{
  "strategy_name": "ma-volume-breakout",
  "start_date": "20240101",
  "end_date": "20260702"
}
```

字段规则：

- `strategy_name` 必填。
- `start_date`、`end_date` 必填，格式 `YYYYMMDD`。
- `start_date <= end_date`。
- 第一阶段固定 `frequency="daily"`、`adjust="none"`。

执行流程：

1. 通过策略注册表加载策略。
2. 调用 `strategy.build()` 获取策略定义。
3. 根据策略定义构造 `PortfolioBacktestRequest`。
4. 根据策略股票池和日期范围执行数据准备。
5. 查询本地行情。
6. 调用 `PortfolioBacktestEngine.run()`。
7. 计算个股收益归因。
8. 持久化到 `BacktestRunStore`。
9. 返回 `{backtest_id, ...result}`。

失败响应：

```json
{
  "detail": "Unknown portfolio strategy: missing",
  "backtest_id": "..."
}
```

未知策略、日期错误、策略配置错误返回 HTTP 400。非预期异常返回 HTTP 500，并保存失败记录。

## 7. 个股收益归因

### 7.1 第一阶段口径

第一阶段采用“投入/回收/期末市值”归因：

```text
buy_amount = 该股票所有买入成交金额之和
sell_amount = 该股票所有卖出成交金额之和
ending_market_value = 回测最后一天该股票持仓市值，没有持仓则为 0
pnl = sell_amount + ending_market_value - buy_amount
return_rate = pnl / buy_amount
```

如果 `buy_amount == 0`：

```text
return_rate = null
```

### 7.2 结果 schema

新增结果字段：

```json
{
  "asset_contributions": [
    {
      "asset": {"asset_type": "stock", "code": "000001.SZ"},
      "buy_amount": 0.42,
      "sell_amount": 0.35,
      "ending_market_value": 0.12,
      "pnl": 0.05,
      "return_rate": 0.119047619,
      "first_trade_date": "20240103",
      "last_trade_date": "20240520"
    }
  ],
  "best_asset": {
    "asset": {"asset_type": "stock", "code": "000001.SZ"},
    "pnl": 0.05,
    "return_rate": 0.119047619
  },
  "worst_asset": {
    "asset": {"asset_type": "stock", "code": "601799.SH"},
    "pnl": -0.03,
    "return_rate": -0.071428571
  }
}
```

排序规则：

- `best_asset`：按 `pnl` 最大。
- `worst_asset`：按 `pnl` 最小。
- `asset_contributions` 默认按 `pnl` 从高到低排序。

如果没有交易：

```json
{
  "asset_contributions": [],
  "best_asset": null,
  "worst_asset": null
}
```

## 8. 前端设计

### 8.1 回测输入区

组合回测区域调整为：

- 策略选择下拉框。
- 起始日期。
- 结束日期。
- 运行按钮。

隐藏或移除第一阶段页面里的：

- 股票池 textarea。
- 最大持仓。
- 单股上限。
- 现金保留。

这些字段仍可在后端策略类里定义，不再由前端传入。

### 8.2 净值曲线

净值曲线改为带坐标轴：

- X 轴显示日期刻度，第一阶段显示首日、中间日、末日。
- Y 轴显示净值刻度，至少显示最小值和最大值。
- 曲线降采样逻辑保留，超过 `MAX_CHART_POINTS` 时仍降采样。
- 降采样提示保留。

第一阶段继续用 SVG，不再引入第二套图表库。原因是回测净值曲线不需要 K 线级交互，SVG 足够可控。

### 8.3 个股贡献展示

新增“个股贡献”面板，展示：

- 最大收益个股。
- 最大亏损个股。
- 个股贡献表。

卡片字段：

```text
最大收益个股
股票代码
收益金额
收益率
首次交易日
最后交易日
```

最大亏损个股同理。

贡献表字段：

```text
股票
买入金额
卖出金额
期末市值
收益
收益率
首次交易日
最后交易日
```

金额均基于归一化初始资金 `1.0`。

## 9. 数据准备

策略驱动组合回测必须在运行前准备行情数据：

```text
策略定义股票池 + 回测起止日期 -> DataPreparationService.prepare(scope)
```

如果同步失败：

- 保存失败回测记录。
- 返回 HTTP 400 或 500。
- 错误信息包含具体股票和原因。

第一阶段不在前端展示逐股票同步进度。

## 10. 与现有模块关系

### 10.1 保留现有接口

以下接口暂时保留：

- `POST /portfolio-backtest/run`
- 现有组合回测表单相关 JS 函数可以在实施时逐步迁移。

第一阶段前端默认使用新接口：

```text
POST /portfolio-strategies/run
```

### 10.2 不影响单股策略回测

`POST /strategy/run`、单股策略注册和单股回测引擎不在本阶段调整。

### 10.3 不影响条件选股页

条件选股页仍保留独立使用方式。组合策略内部可以复用 `ScreenerEngine` 和指标库，但前端选股页不因为本阶段变化而改变。

## 11. 错误处理

需要明确处理：

- 未知策略：HTTP 400。
- 日期格式错误：HTTP 422，由 Pydantic 校验。
- 开始日期晚于结束日期：HTTP 422 或 HTTP 400，实施时保持与现有请求模型风格一致。
- 策略构造出空股票池：HTTP 400。
- 数据同步失败：HTTP 400，保存失败记录。
- 回测结果无法序列化：HTTP 500，保存失败记录。

## 12. 测试策略

### 12.1 后端单元测试

新增测试覆盖：

- 策略注册表能列出示例策略。
- 未知策略返回清晰错误。
- 示例策略 `build()` 返回固定的指标、筛选规则、排序规则和仓位限制。
- 个股收益归因能正确计算：
  - 已平仓盈利。
  - 已平仓亏损。
  - 仍持仓的期末浮盈/浮亏。
  - 无交易时返回空归因。

### 12.2 API 测试

新增测试覆盖：

- `GET /portfolio-strategies` 返回策略元信息。
- `POST /portfolio-strategies/run` 能运行示例策略、持久化结果并返回 `asset_contributions`。
- 未知策略返回 HTTP 400 并保存失败记录。

### 12.3 前端静态测试

新增测试覆盖：

- 页面包含组合策略下拉框。
- 页面不再暴露组合策略参数字段。
- JS 包含 `/portfolio-strategies` 和 `/portfolio-strategies/run`。
- JS 包含 `renderAssetContributions()`。
- SVG 净值曲线包含 X/Y 轴渲染逻辑。

### 12.4 验证命令

实施完成后运行：

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check --no-cache
& 'C:\Users\赵一洲\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' --check app\web\static\app.js
git diff --check
```

## 13. 实施顺序建议

1. 新增组合策略基类和注册表。
2. 新增示例 Python 组合策略。
3. 新增个股收益归因计算模块。
4. 新增 `GET /portfolio-strategies`。
5. 新增 `POST /portfolio-strategies/run`。
6. 前端策略列表加载与新运行接口对接。
7. 前端净值曲线坐标轴增强。
8. 前端个股贡献面板。
9. 更新开发日志。
10. 提交并推送。

## 14. 已知限制

- 第一阶段策略股票池先由后端策略定义固定。后续如果需要动态全 A 股票池，需要先完善股票基础信息和全市场数据同步。
- 个股收益归因按归一化资金金额计算，不等同于实盘金额。
- 归因口径不考虑手续费、滑点、分红、复权和资金占用时间。
- 示例策略只用于验证系统链路，不代表最终投资逻辑。
