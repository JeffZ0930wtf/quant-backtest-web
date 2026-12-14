# qbw — 本地量化回测工作台

qbw 提供六个工作区：行情、回测、策略、表达式选股、数据管理和设置。FastAPI 同时提供网页与 JSON API；回测使用本地行情及策略声明的输入。

## 当前入口

- 页面：`/app`；API 文档：`/docs`；健康检查：`GET /health`。
- 新回测：`POST /backtest/run`，策略源码按 `DecisionStrategy` 加载，数据由 `app.market.strategy_inputs` 准备，执行只调用 `app.backtest.engine.BacktestEngine`。
- CLI：`python -m app.cli strategy run <strategy-key> --asset <type:code> --start-date YYYYMMDD --end-date YYYYMMDD`。该入口会走同一回测服务和引擎。
- 策略源码位于仓库根目录 `strategies/`，当前包括 `0AMV_multidx` 与 `b1-gate-v5`。其他有效的 `DecisionStrategy` 源码也按同一接口运行。
- 回测历史保留成交、期末持仓和盈亏；未平仓以持仓估值展示，不生成虚构的期末卖单。历史记录可读。旧引擎记录不可精确复现，旧执行记录的 replay 写入口返回 410。

## 工作区

- **行情**：浏览本地证券、指数和 ETF 日线及指标图表。
- **回测** 在「发起回测」配置通用、策略和引擎设置。运行时保存三块设置，可在进度条旁停止。历史记录可搜索、排序、收藏、备注和复用。勾选 1 条检查复现资格，勾选 2–5 条对比收益、净值和设置差异。收藏和备注独立存放在结果目录的 `backtest_annotations/`，与历史快照分开备份。
- **策略** 在编辑器中编写、校验和保存策略，点击「前往回测」使用已保存的版本。策略通过 `requirements()` 声明输入范围和特征，通过 `ui.parameters` 描述参数控件。
- **选股** 支持表达式选股、保存方案、打开历史结果并将候选名单送往回测。新建筛选默认使用本地日线的最新可用日期。
- **数据管理** 显示各数据集的可用日期和状态。高级维护中可以检查覆盖范围、补齐数据或重建面板。定时任务仅更新数据。
- **设置** 可配置行情源、自动更新和新回测的默认执行环境。接口说明与版本信息位于开发者信息中。

## 迁移边界

旧因子执行、组合回测、策略配置版本与版本面板、通用任务面板和信号计算/定时信号面板已退出当前流程。信号历史与账本只读保留。旧接口只在需要时映射到当前策略和同一引擎；归档策略名返回 410，缺少活动源码的未知名字返回 404。表达式筛选和活动策略源码仍可编辑。

活动代码主要位于 `app/backtest/`、`app/strategy_runtime/`、`app/market/`、`app/api/` 与 `app/web/static/`。旧执行模块、研究 NAV 循环和替代测试按字节保存在 `archive/`，不参与策略发现或默认 pytest 收集。默认 Python 测试路径由根目录 `pytest.ini` 限定为 `tests/`。

部署与运行目录说明见 [部署说明](docs/operations/deployment.md)。当前引擎接口和执行语义见 [执行政策与事件生命周期](docs/architecture/execution-policy.md)；产品收敛边界见 [单回测引擎架构](docs/architecture/single-backtest-engine.md)。源码基线与恢复见 [源码基线说明](docs/operations/source-baseline.md)。历史资料保留在 `docs/history/`，其中的结果数字与旧入口不代表当前实现。
