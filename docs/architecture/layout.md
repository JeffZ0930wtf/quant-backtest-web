# 架构与目录边界

qbw 是单机部署的模块化单体：FastAPI 提供同源网页与 API，原生 JavaScript 提供行情、回测、策略、表达式选股、数据管理和设置六个工作区。

## 执行与数据

网页/CLI → 回测执行服务 → 捕获策略源码与准备输入 → 唯一 `BacktestEngine` → 历史与结果。策略只提交决策，可以按需选股。选股负责候选集合和特征，引擎负责日期推进、成交、费用、账户及净值。

数据获取经过 provider、同步处理和存储模块进入本地 Parquet。`MarketDataStore` 负责文件存储，`DuckDBMarketData` 负责查询，`MarketHistoryService` 负责行情范围和复权；三者职责不同。策略输入准备共用这些设施，不另建行情仓库。

| 路径 | 当前职责 |
|---|---|
| `strategies/` | 实际可编辑的策略决策源码 |
| `app/strategy_runtime/` | 源码加载、策略目录和自动快照 |
| `app/backtest/` | 唯一执行引擎、账户、订单、费用、服务及结果分析 |
| `app/market/` | 标的范围、行情语义和策略输入准备 |
| `app/screener/` | 表达式与筛选流程、B1 输入能力；无旧通用因子执行器 |
| `app/data/` | 行情获取、同步、存储和维护 |
| `app/api/routes/` | 按业务职责划分的 HTTP 适配层 |
| `app/web/static/` | 六个工作区页面与交互 |
| `app/signals/` | 暂停计算后的历史读取及仅更新数据的调度 |
| `archive/` | 旧策略、旧执行代码、研究和退役测试；不参与活动策略发现 |
| `data/series/amv/` | 活动 0AMV 配对序列与日期标签；由有效 `settings.paths.data_dir` 决定数据根 |
| `data/reference/amv/` | 可选 AMV 参考 CSV；显式 `QBW_AMV_BT_DIR` 时沿用指定 legacy `data/` |
| `amv_bt/` | `.ts_token` 兼容位置及显式 legacy 参考数据入口；不再是活动 AMV 序列目录 |
| `docs/architecture/`、`docs/operations/` | 当前架构与运行说明 |
| `docs/history/` | 已被新设计取代的资料和原始结果 |

原 `app/strategy/`、组合执行器和独立研究回测循环已退出活动代码。旧入口只作必要的请求适配或明确返回 410。通用模块名如 `__init__.py` 保留 Python 约定；避免再创建表示同一职责的 active/new/v2 等并行实现。

## 可变内容与恢复

| 路径 | 恢复边界 |
|---|---|
| `data/` | 行情仓库、活动 AMV 序列与参考输入，不随源码回滚 |
| `amv_bt/.ts_token` | 既有兼容凭据位置；数据归并不读取或移动此文件 |
| `results/` | 历史、维护和运行状态，保留发布后的新增记录 |
| `strategies/.qbw/` | 自动源码/运行快照，保留 |
| `strategies/*.py` | 本次明确纳管两条迁移源码；未知源码保留，已编辑受管源码先拒绝覆盖 |
| `config/settings.toml`、`config/secrets.json`、凭据文件 | 受限配置，不进入 Git 或源码包 |
| `logs/`、缓存与临时目录 | 运行产物，与源码分开管理 |

旧 AMV 研究源码位于 `archive/research/2026-12-08/research-amv/`。AMV 数据布局、精确归档清单及恢复步骤见 [AMV 数据布局与迁移](../operations/amv-data-layout.md)。研究产物归档在项目外并保留原相对路径，不伪装成 Git 源码；按精确清单切换和回退，不能整包覆盖运行数据。

执行契约见 [接口契约](contracts.md)，迁移设计见 [单引擎架构](single-backtest-engine.md)。
