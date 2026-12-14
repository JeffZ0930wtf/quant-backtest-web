> 历史资料：保留原始记录。当前目录、部署方式和有效接口约定请从 [项目入口](../../README.md) 查阅。

# zer0share 项目分析与个人 A 股量化回测网站架构建议

日期：2026-06-22  
参考项目：[zer0quant/zer0share](https://github.com/zer0quant/zer0share)  
本地源码位置：`D:\Desktop\backtrade\zer0share-main`  
目标项目：个人使用的 A 股量化回测网站，支持现实市场数据回测、策略选股、自定义指标，不涉及实盘交易。

## 1. 结论摘要

`zer0share` 适合作为你的项目的数据底座参考，但不适合作为完整回测网站直接改造。它的核心价值在于：

- 把 Tushare Pro 数据本地化，降低重复 API 调用和积分消耗。
- 使用 Parquet 分区文件保存行情、基础信息、复权因子、每日指标、ST、停牌、涨跌停、指数成分、行业成分等数据。
- 使用 DuckDB 直接查询本地 Parquet，避免部署复杂数据库服务。
- 提供类似 Tushare Pro 的本地 Python API，例如 `pro.daily()`、`pro.daily_basic()`、`pro.pro_bar()`、`pro.universe()`。
- 内置股票池构建逻辑，已经考虑 A 股常见过滤项：上市时间、ST、停牌、一字涨跌停、流动性、市值尾部过滤。

但它没有提供以下关键能力：

- 没有 Web 前端。
- 没有用户、项目、策略、回测任务、回测结果等业务模型。
- 没有回测撮合/组合引擎。
- 没有指标工厂、因子缓存、策略 DSL 或策略插件体系。
- 没有选股任务编排和结果解释。
- 没有回测结果图表、归因、持仓、交易明细、参数扫描。

因此建议采用“借鉴并封装 zer0share 数据层思想，另建回测与网站层”的架构，而不是直接把 zer0share 改成网站。

## 2. 参考项目定位

根据 GitHub README 和本地源码，`zer0share` 的项目定位是“中国 A 股、期货、期权数据本地化管道”。它从 Tushare Pro 拉取数据，保存为 Parquet 分区文件，并通过 DuckDB 查询。本地依赖在 `pyproject.toml` 中声明为：

- `tushare`
- `duckdb`
- `pyarrow`
- `apscheduler`
- `click`
- `loguru`
- `httpx`

源码主要模块：

| 模块 | 作用 | 对你项目的价值 |
|---|---|---|
| `zer0share/fetcher.py` | Tushare API 封装 | 可参考，但建议只保留 A 股相关接口 |
| `zer0share/storage.py` | Parquet 写入、DuckDB 元数据、交易日历索引 | 高价值，可作为数据湖设计参考 |
| `zer0share/pipeline.py` | 同步任务注册与运行 | 高价值，可改造成数据同步服务 |
| `zer0share/sync/*.py` | 各类数据同步任务 | 高价值，A 股部分可复用/移植 |
| `zer0share/query/*.py` | 本地查询 API | 高价值，可作为回测数据访问层 |
| `zer0share/universe.py` | 股票池构建 | 高价值，可扩展成你的选股基础池 |
| `zer0share/scheduler.py` | APScheduler 定时同步 | 可参考，生产环境建议改成任务队列 |
| `zer0share/cli.py` | 命令行入口 | 可参考，用于运维命令 |
| `tests/` | pytest 测试 | 有较完整单元测试思路 |

## 3. zer0share 的核心架构

```mermaid
flowchart LR
    A["Tushare Pro"] --> B["Fetcher"]
    B --> C["Sync Jobs"]
    C --> D["Parquet Data Lake"]
    C --> E["DuckDB MetaStore"]
    D --> F["Local Query API"]
    E --> C
    F --> G["Research Scripts / AI Skill / Examples"]
```

### 3.1 数据同步

`Pipeline` 在启动时加载配置、Tushare fetcher、通知器和元数据库，然后从 `sync` 目录注册同步任务。A 股相关同步表包括：

- `trade_cal`：交易日历
- `basic`：股票基础信息
- `daily_kline`：日线行情
- `adj_factor`：复权因子
- `daily_basic`：每日指标，如市值、换手、估值等
- `stock_st`：ST 状态
- `suspend_d`：停牌信息
- `stk_limit`：涨跌停价格
- `index_daily`：指数行情
- `index_weight`：指数成分与权重
- `industry`：申万行业分类与成分
- `ci_member`：中信行业成分

它区分两类任务：

- `SnapshotSyncJob`：单文件快照，例如股票基础信息。
- `DailySyncJob`：按交易日分区，例如日线、复权因子、每日指标。

日频同步会：

1. 从 `sync_meta` 查询上次同步日期。
2. 读取交易日历，跳过非交易日。
3. 检查目标分区是否已存在，避免重复写入。
4. 调用 Tushare 拉取数据。
5. 写入 `date=YYYYMMDD/data.parquet`。
6. 更新 DuckDB 元数据。
7. 失败时重试并发送通知。

### 3.2 存储设计

项目采用 Parquet 文件作为主存储，DuckDB 主要承担两个角色：

- 保存同步元数据和交易日历索引。
- 查询 Parquet 时作为执行引擎。

A 股核心数据大致结构：

```text
data/
  stock/
    basic/data.parquet
    trade_cal/exchange=SSE/data.parquet
    daily_kline/date=YYYYMMDD/data.parquet
    adj_factor/date=YYYYMMDD/data.parquet
    daily_basic/date=YYYYMMDD/data.parquet
    stock_st/date=YYYYMMDD/data.parquet
    suspend_d/date=YYYYMMDD/data.parquet
    stk_limit/date=YYYYMMDD/data.parquet
    industry/sw_classify/data.parquet
    industry/sw_member/data.parquet
    industry/ci_member/data.parquet
    universe/name=<universe_name>/date=YYYYMMDD/data.parquet
  index/
    index_daily/date=YYYYMMDD/data.parquet
    index_weight/index_code=<code>/date=YYYYMMDD/data.parquet
  db/
    meta.duckdb
```

这个设计对个人项目很合适：维护成本低、查询快、迁移方便、不需要先搭建复杂数据库集群。

### 3.3 查询 API

`LocalPro` 对外提供类似 Tushare 的本地 API：

- `stock_basic`
- `trade_cal`
- `daily`
- `adj_factor`
- `daily_basic`
- `stock_st`
- `suspend_d`
- `stk_limit`
- `index_daily`
- `index_weight`
- `universe`
- `pro_bar`
- `index_classify`
- `index_member_all`
- `ci_index_member`

查询层的优点：

- 字段白名单校验，避免随意拼接字段。
- 日期格式统一为 `YYYYMMDD`。
- 使用 DuckDB 参数绑定构造查询。
- 支持按日期、股票代码、字段列表、limit/offset 查询。
- `pro_bar` 能用本地复权因子计算前复权和后复权价格。

对你的回测网站而言，查询 API 不应该直接暴露给前端，而应包装成 `MarketDataService`，统一处理复权、停牌、涨跌停、幸存者偏差、未来函数等问题。

### 3.4 股票池构建

`universe.py` 是最接近你“基于策略选股”目标的部分。它构建了：

- `univ_research_base`
- `univ_trade_base`
- `univ_trade_hs300`
- `univ_trade_zz500`
- `univ_trade_zz1000`

核心过滤逻辑包括：

- A 股普通股。
- 当日已上市、未退市。
- 非 ST / 非 *ST。
- 上市满约 6 个月。
- 过去 20 个交易日日均成交额不低于 1000 万元。
- 总市值不在市场尾部。
- 交易池进一步排除停牌、一字涨停、一字跌停。

这些规则是 A 股回测中非常重要的基础设施。你的项目应把它升级为“股票池规则引擎”，允许在网页中配置：

- 市场范围：全 A、沪深主板、创业板、科创板、北交所、指数成分。
- 排除规则：ST、停牌、新股、次新、退市整理、上市不足 N 天。
- 流动性规则：成交额、换手率、成交量、价格下限。
- 规模规则：市值、流通市值、行业内排名。
- 行业规则：申万/中信行业包含或排除。

## 4. zer0share 的优势

### 4.1 数据本地化路线正确

个人回测网站最容易踩坑的是每次回测都直接请求远程行情 API。这样会遇到：

- 请求慢。
- 积分消耗高。
- 接口限频。
- 回测结果不稳定，数据源更新后历史快照变化。
- 无法离线重复验证。

`zer0share` 的本地 Parquet + DuckDB 路线可以解决这些问题。

### 4.2 对 A 股微观约束有意识

它已经覆盖了 ST、停牌、涨跌停、复权、交易日历、指数成分、行业映射等 A 股回测常见要素。这比只保存 OHLCV 的数据仓库更适合真实市场回测。

### 4.3 模块边界清楚

同步、存储、查询、调度、通知、CLI 基本分离。你可以参考这种边界来设计自己的后端服务。

### 4.4 测试覆盖意识较强

`tests/` 中覆盖了配置、同步任务、查询 API、股票池、调度器、存储等模块。虽然我没有安装项目依赖并运行完整测试，但本地只读语法解析通过，测试目录中存在大量 `def test_` 用例。

## 5. zer0share 的限制与风险

### 5.1 不是回测框架

它没有事件驱动回测、向量化回测、订单撮合、调仓、手续费、滑点、涨跌停成交约束、持仓约束、组合净值计算等功能。你的项目不能只在它上面加一个页面就完成。

### 5.2 没有任务系统和 Web 状态模型

网站需要处理异步任务：

- 数据同步任务
- 因子计算任务
- 股票池生成任务
- 回测任务
- 参数扫描任务
- 结果导出任务

`zer0share` 当前是 CLI + APScheduler 风格，适合脚本和定时任务，不适合直接支撑 Web 多任务状态。

### 5.3 缺少指标与策略抽象

你的目标明确包含自定义指标。`zer0share` 没有：

- 指标注册表。
- 指标依赖声明。
- 指标缓存。
- 横截面因子计算。
- 行业内标准化。
- 表达式指标。
- 用户自定义 Python 策略沙箱。

这些需要单独设计。

### 5.4 数据质量与版本管理还不够完整

个人项目也应该记录：

- 数据源版本。
- 同步批次。
- 数据修正记录。
- 缺失分区。
- 停牌和空数据是否为真实空值。
- 回测使用的数据快照。

否则后续策略结果难以复现。

### 5.5 Tushare 权限依赖

README 中提示部分接口需要 Tushare 积分门槛。你的项目架构应该允许后续接入其他数据源，例如 AkShare、本地 CSV、聚宽导出数据或 Wind/Choice 导出文件，而不是把系统锁死在 Tushare。

## 6. 你的项目推荐架构

推荐采用单体优先、模块化边界清楚的架构。个人使用阶段不需要微服务。

```mermaid
flowchart TB
    UI["Web 前端<br/>策略配置 / 回测结果 / 选股列表"] --> API["FastAPI 后端"]
    API --> Task["任务队列<br/>RQ / Celery / APScheduler"]
    Task --> DataSync["数据同步模块"]
    Task --> FactorEngine["指标与因子引擎"]
    Task --> BacktestEngine["回测引擎"]
    Task --> Screener["选股引擎"]

    DataSync --> Lake["Parquet Data Lake"]
    FactorEngine --> Lake
    BacktestEngine --> Lake
    Screener --> Lake

    API --> DB["PostgreSQL / SQLite<br/>业务元数据"]
    BacktestEngine --> ResultStore["回测结果存储<br/>Parquet + DB 索引"]
    Screener --> ResultStore

    Lake --> DuckDB["DuckDB 查询层"]
    DuckDB --> FactorEngine
    DuckDB --> BacktestEngine
    DuckDB --> Screener
```

### 6.1 技术选型

| 层级 | 推荐 | 原因 |
|---|---|---|
| 前端 | React + Vite + TypeScript | 适合做交互式配置、图表、表格 |
| UI | Ant Design 或 shadcn/ui | 个人项目优先效率，表格/表单能力重要 |
| 图表 | ECharts | 适合净值曲线、回撤、行业暴露、持仓图 |
| 后端 API | FastAPI | Python 生态友好，适合量化计算服务 |
| 任务队列 | RQ + Redis，或 Celery + Redis | 回测和因子计算必须异步 |
| 数据湖 | Parquet 分区文件 | 继承 zer0share 优势 |
| 查询引擎 | DuckDB | 本地分析性能好，部署简单 |
| 业务库 | PostgreSQL；个人 MVP 可 SQLite | 保存策略、任务、结果索引、配置 |
| 回测计算 | 自研轻量引擎 + pandas/Polars | A 股约束强，建议自己掌控撮合规则 |
| 部署 | Docker Compose | 本地/小服务器维护简单 |

如果你只在本机使用，MVP 可以先用：

- FastAPI
- React
- SQLite
- Redis/RQ
- Parquet
- DuckDB

等功能稳定后再换 PostgreSQL。

## 7. 推荐后端模块

```text
app/
  api/
    routes/
      data.py
      strategy.py
      backtest.py
      screener.py
      factor.py
      universe.py
  core/
    config.py
    logging.py
    security.py
  data/
    providers/
      tushare_provider.py
    sync/
      jobs.py
      pipeline.py
    storage/
      parquet_store.py
      duckdb_query.py
      data_quality.py
    calendar.py
  market/
    market_data_service.py
    adjustment.py
    trade_rules.py
    universe_builder.py
  factors/
    registry.py
    expressions.py
    technical.py
    fundamental.py
    custom.py
    cache.py
  strategies/
    base.py
    signal.py
    rebalance.py
    templates/
  backtest/
    engine.py
    broker.py
    portfolio.py
    accounting.py
    metrics.py
    reports.py
  screener/
    engine.py
    ranking.py
    filters.py
  tasks/
    worker.py
    jobs.py
  models/
    strategy.py
    backtest_run.py
    screener_run.py
    factor.py
```

## 8. 数据层设计

建议保留 zer0share 的数据湖风格，但只保留 A 股市场，并增加指标、策略、回测结果分区。

```text
data/
  raw/
    tushare/
      stock/
      index/
  lake/
    stock/
      basic/data.parquet
      daily/date=YYYYMMDD/data.parquet
      adj_factor/date=YYYYMMDD/data.parquet
      daily_basic/date=YYYYMMDD/data.parquet
      stock_st/date=YYYYMMDD/data.parquet
      suspend_d/date=YYYYMMDD/data.parquet
      stk_limit/date=YYYYMMDD/data.parquet
      universe/name=<name>/date=YYYYMMDD/data.parquet
    index/
      index_daily/date=YYYYMMDD/data.parquet
      index_weight/index_code=<code>/date=YYYYMMDD/data.parquet
    industry/
      sw_member/data.parquet
      ci_member/data.parquet
    factor/
      name=<factor_name>/date=YYYYMMDD/data.parquet
    signal/
      strategy_id=<id>/date=YYYYMMDD/data.parquet
    backtest/
      run_id=<id>/
        equity.parquet
        trades.parquet
        positions.parquet
        orders.parquet
        daily_metrics.parquet
  db/
    meta.duckdb
```

业务数据库保存：

- 策略定义。
- 指标定义。
- 股票池定义。
- 回测任务状态。
- 回测参数。
- 结果文件路径。
- 数据同步状态。
- 用户自定义配置。

不要把大规模行情和持仓明细全塞进业务数据库。

## 9. 指标与因子引擎

你的目标里“自定义指标”是核心。建议把指标分为四类：

### 9.1 内置技术指标

- 均线：MA、EMA。
- 动量：ROC、收益率、突破。
- 波动率：rolling std、ATR。
- 成交量：量比、换手率变化。
- 价格位置：N 日高低点、均线偏离。

### 9.2 基本面/估值指标

来自 `daily_basic`：

- 总市值、流通市值。
- PE、PB、PS。
- 换手率。
- 量价结合因子。

### 9.3 横截面因子

选股常用：

- 行业内 z-score。
- 全市场 percentile rank。
- 市值中性化。
- 行业中性化。
- 多因子加权打分。

### 9.4 用户自定义指标

MVP 阶段建议先支持“表达式指标”，不要一开始开放任意 Python：

```text
rank(-return_20d) * 0.4
+ rank(turnover_rate_20d) * 0.2
+ rank(-pe_ttm) * 0.2
+ rank(momentum_60d) * 0.2
```

后续再支持高级 Python 策略，但必须做隔离：

- 限制可导入模块。
- 限制文件访问。
- 限制运行时间。
- 限制内存。
- 禁止网络请求。

## 10. 回测引擎设计

个人 A 股回测推荐先做“日频、调仓型、组合回测”，不要一开始做分钟级或事件驱动实盘级系统。

### 10.1 核心流程

```mermaid
sequenceDiagram
    participant User as 用户
    participant API as FastAPI
    participant Task as 回测任务
    participant Data as MarketDataService
    participant Strategy as Strategy Engine
    participant Broker as Broker Simulator
    participant Result as Result Store

    User->>API: 提交策略与参数
    API->>Task: 创建异步回测任务
    Task->>Data: 加载交易日、行情、股票池、因子
    Task->>Strategy: 生成调仓目标
    Strategy->>Broker: 下发目标权重/订单
    Broker->>Broker: 应用涨跌停、停牌、手续费、滑点
    Broker->>Result: 写入净值、持仓、成交、指标
    API->>User: 返回任务状态与结果
```

### 10.2 A 股规则必须建模

最低限度应支持：

- T+1：当日买入不能当日卖出。
- 涨跌停：涨停不能买入，跌停不能卖出，可配置是否允许排队成交。
- 停牌：不能交易，持仓按最新可用价格或停牌价估值。
- ST：可选择排除或保留。
- 新股上市不足 N 天过滤。
- 手续费、印花税、过户费。
- 调仓日：每日、每周、每月、每 N 个交易日。
- 成交价格：次日开盘价、次日 VWAP、当日收盘价信号次日成交等。
- 复权：策略计算与收益计算必须统一。

### 10.3 推荐策略接口

```python
class Strategy:
    def prepare(self, context):
        pass

    def select_universe(self, context, trade_date):
        pass

    def compute_signals(self, context, trade_date, universe):
        pass

    def target_weights(self, context, trade_date, signals):
        pass
```

MVP 可以内置几类模板：

- 单因子排序选股。
- 多因子加权选股。
- 均线趋势策略。
- 动量反转策略。
- 指数成分内选股。

## 11. 选股引擎设计

选股和回测要解耦。选股引擎负责生成某个日期的候选股票列表，回测引擎负责验证这个列表在历史中的表现。

选股配置建议包括：

- 基础股票池。
- 硬过滤条件。
- 指标计算窗口。
- 排序因子。
- 多因子权重。
- 行业/市值中性约束。
- 选股数量。
- 输出字段。

输出结果：

```text
trade_date
ts_code
name
industry
score
rank
factor_values
filter_reasons
```

`filter_reasons` 很重要。个人研究时不仅要知道选中了什么，也要知道某只股票为什么被过滤掉。

## 12. Web 功能规划

### 12.1 MVP 页面

1. 数据面板
   - 数据同步状态
   - 各表最后更新时间
   - 缺失交易日检查

2. 股票池页面
   - 查看内置股票池
   - 配置自定义股票池
   - 某日股票池成分查询

3. 指标页面
   - 内置指标列表
   - 自定义表达式指标
   - 指标预览

4. 策略页面
   - 策略模板选择
   - 参数配置
   - 调仓规则
   - 风控规则

5. 回测页面
   - 提交任务
   - 任务进度
   - 净值曲线
   - 回撤曲线
   - 年化、波动、夏普、最大回撤、胜率、换手率
   - 持仓明细
   - 交易明细

6. 选股页面
   - 选择日期
   - 选择股票池和因子模型
   - 输出候选股票列表
   - 导出 CSV

### 12.2 后续增强

- 参数网格搜索。
- 因子 IC/RankIC 分析。
- 分组回测。
- 行业归因。
- 风格暴露。
- 策略对比。
- 数据质量监控。
- 回测报告导出 PDF/HTML。

## 13. 推荐落地路线

### 阶段 1：数据底座

目标：跑通本地 A 股数据湖。

- 从 zer0share 移植或参考 A 股数据同步模块。
- 去掉期货、期权模块，减少复杂度。
- 保留 `trade_cal`、`basic`、`daily_kline`、`adj_factor`、`daily_basic`、`stock_st`、`suspend_d`、`stk_limit`、`index_weight`、`industry`。
- 建立 DuckDB 查询服务。
- 建立数据同步状态页面。

### 阶段 2：股票池与指标

目标：完成真实可用的选股基础设施。

- 实现股票池规则引擎。
- 实现内置技术指标。
- 实现表达式指标。
- 实现指标缓存到 Parquet。
- 实现选股任务与选股结果页面。

### 阶段 3：日频回测

目标：支持调仓型股票组合回测。

- 实现回测引擎。
- 实现手续费、印花税、滑点。
- 实现停牌、涨跌停、T+1。
- 实现净值、持仓、成交、指标输出。
- 实现回测结果页面。

### 阶段 4：研究增强

目标：把系统从“能跑”提升到“能研究”。

- 因子 IC 分析。
- 分组回测。
- 参数扫描。
- 策略对比。
- 行业/市值暴露。
- 回测报告导出。

## 14. 对 zer0share 的具体借鉴建议

建议直接借鉴：

- Parquet 按日期分区。
- DuckDB 查询 Parquet。
- Tushare-like 本地查询 API。
- `sync_meta` 同步元数据。
- 基础股票池过滤规则。
- 交易日历驱动同步。
- 已存在分区跳过机制。
- 查询字段白名单。

建议改造：

- `Pipeline` 改成 Web 任务可调用的 service。
- `LocalPro` 改成 `MarketDataService`，不要直接让策略到处调用底层 API。
- `universe.py` 改成可配置股票池规则引擎。
- `scheduler.py` 改成任务队列 + 后台 worker。
- 配置改成环境变量 + 数据库配置混合。

建议不要复用：

- 期货/期权模块。你的目标只包含 A 股，早期保留会增加维护成本。
- 直接把 CLI 当后端入口。
- 直接把当前 API 暴露给前端。
- 在策略里直接操作 Parquet 文件路径。

## 15. 最终推荐方案

你的项目可以命名为一个独立系统，架构上采用：

```text
zer0share-inspired data lake
+ A-share market data service
+ factor/indicator engine
+ screener engine
+ daily portfolio backtest engine
+ FastAPI backend
+ React web frontend
```

核心原则：

- 数据先本地化，再回测。
- 股票池先规则化，再策略化。
- 指标先缓存，再复用。
- 回测先日频组合级，再扩展事件驱动。
- 网站先服务个人研究流程，不做实盘、不做多用户复杂权限。

如果从零开始开发，推荐第一个可交付版本只做：

1. 数据同步状态页。
2. A 股日线/复权/基础指标本地查询。
3. 自定义股票池。
4. 单因子/多因子选股。
5. 月度调仓 Top N 组合回测。
6. 净值、回撤、持仓、交易明细展示。

这条路线最贴近你的目标，也最大化利用了 `zer0share` 的已有价值。

## 16. 参考来源

- GitHub 项目主页：[zer0quant/zer0share](https://github.com/zer0quant/zer0share)
- GitHub README 原始文件：[README.md](https://raw.githubusercontent.com/zer0quant/zer0share/main/README.md)
- GitHub 项目依赖：[pyproject.toml](https://raw.githubusercontent.com/zer0quant/zer0share/main/pyproject.toml)
- 本地源码：`D:\Desktop\backtrade\zer0share-main`

