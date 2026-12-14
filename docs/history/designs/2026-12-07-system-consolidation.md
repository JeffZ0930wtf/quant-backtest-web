# 系统功能整合设计

日期：2026-12-07。基线：`main=0a581f3`。用户已批准本轮七项全部整改，并要求不影响前端功能。本设计落实已批准范围；各批次完成后持续推进，不能将基础接口完成等同于整体完成。

## 目标与边界

保留六个工作区、现有 URL、请求字段、主要响应字段、默认行为和策略计算；把同一用户流程背后的重复编排收敛为共用服务，并在现有页面接入可保存、可查询、可比较、可复用的对象。

继续使用 Python 3.12、FastAPI、原生 JavaScript、现有 Parquet/DuckDB 与 JSON 文件。无需新增依赖、数据库服务器、队列服务或前端构建。单机服务与隔离 stage 保持现有部署方式。

不合并不同回测引擎，不改交易规则、撮合时点、费用、指标公式、复权或 PIT 语义，不批量重写行情仓库，不自动修正旧 running 记录，不把手工持仓账本当模型仓位。既有代码中的实际兼容行为优先于过时注释。

## 现状与选择

- 前端回测页和策略页已调用 `/backtest/run`，选股生成策略模板已存在。本轮补齐共用服务、配置引用与复现信息，不重做六页导航。
- `/backtest/run` 与三个历史执行接口仍各自编排数据、引擎和结果。采用共同应用服务加适配器；只统一外层，不把引擎强制转换为同一种策略接口。
- 内置与用户策略已经能在 `/strategies` 返回；组合规则另有目录。采用统一描述目录和能力声明，保留各自编辑方式。
- 表达式选股与因子过滤排序的输入、评分和历史股票池处理不同。采用同一方案对象、任务与结果工作流，计算分别委托现有执行器。
- 日信号已经调用 AMV 回测函数。采用共同已保存配置和决策解释，不重复实现算法。

相较于仅增加 API facade，共用应用服务可以真正去掉重复状态处理；相较于大规模引擎重写，适配器能保留 Golden 行为并分批验证。因此选择增量服务收敛。

## 组件与数据流

```mermaid
flowchart TD
  UI[现有六工作区] --> API[兼容旧接口与新增对象接口]
  API --> Tasks[任务生命周期与历史]
  API --> Config[策略目录/版本与筛选方案]
  API --> Runs[回测执行服务]
  Runs --> Engines[保留现有各执行器]
  API --> Screening[筛选工作流服务]
  Screening --> Modes[表达式/PIT 与 因子排序执行器]
  API --> Signals[每日信号服务]
  Signals --> Config
  Signals --> AMV[已有 AMV 执行与解释]
  API --> Data[数据维护服务]
  Data --> Shared[共享写入/库存/名称服务]
  Runs --> Results[历史结果/比较/复现]
  Tasks --> Results
```

任务服务只管理生命周期与引用；完整结果由各领域保存。策略版本和筛选方案是用户配置，不与一次运行结果混为一体。

## 公共任务协议

实现位于 `app/tasks/{models,store,service}.py`；完整第一批 brief 位于 `.work/task-01-brief.md`。公共调用接口如下，后续领域不得另造一套状态机：

```python
TaskService(result_dir, *, owner_probe=None)
create(kind, input_snapshot, *, persist=True, legacy_ref=None) -> TaskRecord
start(task_id) -> TaskRecord
progress(task_id, done, total=None, message='') -> TaskRecord
succeed(task_id, *, result_ref=None, summary=None) -> TaskRecord
fail(task_id, error) -> TaskRecord
get(task_id) -> TaskRecord
list(*, kind=None, status=None, limit=100) -> list[TaskRecord]
reconcile_interrupted() -> list[str]
```

TaskRecord schema 1 字段：`schema_version/task_id/kind/status/created_at/started_at/finished_at/progress/input_snapshot/result_ref/summary/error/legacy_ref`。kind 为 `backtest/screen/data_update/signal`；status 为 `queued/running/succeeded/failed/interrupted`。引用为 `{kind,id}`，不接受任意路径。状态终结不可逆；同一终态重复提交幂等。进度不可负数或倒退；total 可未知。

`persist=False` 全生命周期仅在内存，连 task 目录也不创建；回测调用方也不得创建遗留 BacktestRunRecord。默认持久任务原子写入 `results/tasks/`。大结果通过引用关联现有存储或领域新存储。服务在应用启动时创建，路由从 application state/dependency 获取；不能每个请求生成新的 owner。

owner 包含主机、PID、进程实例身份及 owner UUID。启动恢复只中断本协议管理、属于上次且能够确认已经失活的实例的 active 记录；存活、跨主机或无法确定的 owner 保留。时间久不等于进程死亡。不得改写原 `results/backtests/` 的历史状态。历史任务聚合采用只读 projection，以 `legacy_ref` 去重；旧 running 在界面标明“历史状态未核实”，不冒充活跃进度。

input_snapshot 只含白名单业务参数、对象版本和数据标识；不存 token、env、headers、带凭据 URL、原始策略代码或 traceback。未知异常只存类型和安全通用信息。Task API 返回安全摘要。已有业务 API 错误语义保持；涉及敏感数据时不得回显秘密。

## 七个领域契约

### 1. 任务与历史

新增 `GET /tasks`、`GET /tasks/{task_id}`；列表返回 `{tasks:[...]}`，支持 kind/status/limit。历史聚合在查询服务中只读兼容旧 backtest/signal/sync 记录，不能启动时全量复制或改写。结果行保留原 ID 的打开方式。

现有筛选后台线程可以保留执行模型，但状态和持久记录委托 TaskService；`/screen/jobs` 的 job_id、进度和旧轮询字段保持兼容。选股完整结果保存在 `results/screens/`，task 引用它。回测同步接口继续同步返回；任务中心能查询其运行状态，不强迫旧调用方切换异步协议。

现有回测历史区域增补任务类型筛选、进度与详情入口；数据页和选股页显示本次 task 链接。任务失败、被确认中断、未核实旧历史分别呈现，不制造完成百分比。

### 2. 回测公共执行服务

新增 `app/backtest/execution.py`、`commands.py`、`adapters.py`。领域输入 `RunCommand` 为已验证的请求快照，含 `entry`、原策略/组合请求、scope、persist、可选策略 revision。entry 枚举 `unified/legacy_strategy/portfolio/portfolio_rule`。HTTP 模型与兼容输入转换留在薄路由；不得从业务服务反向调用路由函数或构造 HTTP Request。

`BacktestExecutionService(settings, tasks).run(command: RunCommand) -> RunOutcome` 统一任务开始/结束、原 BacktestRunStore、成功序列化和失败处理。RunOutcome 包含兼容 payload、可选 backtest_id、task_id；异常用领域错误表达并由各旧路由映射原状态码。数据加载、预热、派生股票池、各引擎调用与组合归因放在对应 adapter，逐段从原代码迁移。

现有 `/backtest/run`、`/strategy/run`、`/portfolio-backtest/run`、`/portfolio-strategies/run` 保持路径与原输入。`persist=False` 不产生任何持久 task/backtest 记录。默认请求仍返回原 backtest_id 和结果；只允许兼容的附加字段，不删改已有字段。

### 3. 数据维护共同核心

分为三层：维护意图（全历史补齐、单交易日更新、请求区间补齐）→ 共享 provider/转换/写盘执行 → 库存与名称查询。三种意图保留，不用一个 CLI 流程替代全部。

新增 `app/data/inventory.py`，提供 `scan_inventory(data_dir, *, refresh=False) -> InventorySnapshot` 与 `invalidate_inventory(data_dir, paths=None)`。条目包含资产/数据种类/相对路径、文件存在性、日期范围、行数、bytes、可用时的 schema 信息；签名必须识别已有文件内容替换，包括 size/mtime_ns，不能只看目录个数。Metadata scan 与交易日完整性计算分离：CoverageIndex 与 DataCoverageService 基于同一库存产生不同投影。

新增 `app/assets/catalog_service.py`，提供 `upsert_asset_metadata(data_dir, entries, *, replace=False)`；唯一原子写路径维护 asset_names。重建保留既有 benchmark/custom extras，规范 name/type/pinyin 合并规则并保持搜索响应兼容。catalog 读取与库存 availability 仍分离。

在现有 `app/data/sync/` 中收口抓取结果处理、字段/单位契约、merge/upsert、原子写入、manifest 与库存失效通知；`app/data/maintenance.py` 提供 `run_maintenance(settings, request, *, task=None) -> MaintenanceResult`，request.kind 为 `daily/full_history/ensure_scope`。CLI、脚本、定时与 HTTP 入口委托此服务，保留日期、限速、失败重试、资产分类和现有输出格式。

本轮不猜测存量数据的单位，不批量重算或改写。先建立输入与目标文件单位兼容表；不同历史入口使用显式格式 adapter，保持各入口原有语义并避免重复 normalize。已知来源按声明契约转换，无法判定的文件不能自动套用倍率。生产修改只在显式更新操作发生，不在启动/查询时转换存量仓库。

写入全部成功或部分失败都刷新受影响库存/名称缓存；失败批次保留明细，不能报整体成功。原 last_update、sync-runs 视图继续可用，附任务引用与同一批次摘要。

### 4. 策略统一目录与版本

新增 `app/strategy/catalog.py`、`versions.py`。`StrategyDescriptor` 含稳定 id（带 builtin/user/portfolio 类型）、原 key、label、kind、参数与 universe 描述、支持能力（backtest/signal/edit_source）、engine 标识。内部 key 不变；不将内置模板变可写，不把组合规则伪装成用户 Python 类。

`StrategyCatalog.list()/get(id)` 聚合既有注册表和 loader；`StrategyVersionStore.save(strategy_id, *, params, universe, label=None, configuration_id=None) -> StrategyRevision` 与 `get(configuration_id, revision=None)` 保存不可变配置。revision 为规范化内容哈希；保存生效参数、标的声明和源版本标识。用户代码 revision 的源码副本只进受保护的 `strategies/.qbw/versions/`，不进 task JSON/Git/响应摘要；内置代码记录版本指纹，不复制整棵应用。

新增 `GET /strategy-catalog`、`POST /strategy-configurations`、`GET /strategy-configurations/{id}`、`GET /strategy-configurations/{id}/versions`。配置对象有稳定 id，revision 不可变；再次保存产生新 revision，旧运行引用旧 revision。路径 ID 必须经过验证/编码，禁止通过冒号/斜杠形成文件路径。

未传 configuration_id 时创建独立配置 ID；传已有 configuration_id 时追加该配置的 revision，并验证它仍属于同一 strategy_id。StrategyRevision 返回 configuration_id/revision；相同配置重复保存相同内容幂等。旧 `/strategies` CRUD 和用户 `.py` 不迁移。策略页增加分类选择、保存参数配置、版本选择；回测页选择配置后展示并使用其参数和标的，允许用户明确编辑后生成新版本。组合规则的运行仍走原 adapter。用户删改当前源文件不影响已保存版本的可读性。

### 5. 两类筛选的统一工作流与方案

新增 `app/screener/plans.py`、`workflow.py`。`ScreenPlan` schema 1 含 id/name/revision/mode（expression/factor）、对应原请求结构；存储 `results/screen_plans/`。`ScreenWorkflow.run(mode, request, *, task=None) -> ScreenOutcome` 委托原执行器，保留表达式值、因子 filters/sort、PIT、警告和原返回结构。

新增 `/screen/plans` GET/POST、`/screen/plans/{id}` GET、`/screen/plans/{id}/run` POST。保存方案不固化成错误的历史股票池；运行可显式覆盖截至日。现有 `/screen/run`、`/screen/jobs`、`/screener/run` 继续可用。

选股页保留表达式模式，增加因子模式的字段/过滤/排序控件；两种模式都能保存、加载、运行方案和打开最近结果。已有“生成策略”继续工作，并附 plan revision、selection as_of、固定股票池标签与来源引用。一天的筛选结果只能作为明确的固定候选池，不能假装逐日历史选股；动态筛选仍走既有能力。

### 6. 结果比较与复现

新增 `app/backtest/results.py`、`replay.py`。新运行附安全 `request_snapshot`、strategy configuration/revision、adapter/engine/source 指纹、数据来源与有关文件身份、费用/复权/时间区间。沿用现有指标公式和结果主体；不为统一字段重算历史结果。

新增 `POST /backtests/compare`，输入 2–5 个 backtest_id，输出共同基础指标/曲线、每条结果可用扩展及口径差异。保留组合持仓/归因等扩展，不伪造普通回测缺失字段。前端历史可勾选 2–5 条并比较，显著展示数据源、区间、费用或策略版本差异。

新增 `POST /backtests/{id}/replay`。默认按记录快照通过同一 BacktestExecutionService 执行；缺完整快照的旧记录明确返回不可复现原因，不猜参数。数据或内置代码版本变化默认返回 409 和可读差异；用户在前端明确选择“使用当前数据/版本重跑”时才传相应 allow_changed 标志，新结果记录它是派生重跑而非精确复现。用户代码版本可用已保存 revision；不回滚整个应用执行旧内置代码。

数据身份至少包含实际使用来源、scope、文件路径标识及 size/mtime_ns/schema；可对本次使用文件计算并缓存内容 hash。元数据不足以证明内容相同的情形不得声称逐位复现，UI 展示校验级别。旧历史只读兼容，新快照原子保存；不能把旧记录缺字段当作默认值补写。

### 7. 每日信号绑定已保存策略配置

`app/signals/service.py` 保留现有 AMV 核心计算与手工 ledger；新增 `configuration.py` 负责解析 strategy configuration/revision 和 capability。只接受已有支持日信号语义的 AMV 配置；其他策略在目录中标明不支持，拒绝而非错误执行。

扩展 `/signals/run` 可选 configuration_id/revision；未传时保持原 price_code/params/defaults。新增 `/signals/configuration` GET/PUT 保存每日调度绑定，配置存于 `results/state/signal-configuration.json`。默认未绑定即沿用原行为。调度执行记录当次实际 revision，而不是在历史记录中隐式引用最新配置。

提取公共参数解析、价格源选择与解释构造供回测/信号使用；保持 `eod` 记账平仓与每日持仓判断的语义区别。原 run_amv_backtest 的计算不改。reference/warehouse 必须按实际能力明确选择；不支持的来源组合拒绝并解释，不能静默退回另一来源。

当前前端没有独立每日信号区域：在既有策略工作区新增局部“每日信号”面板，提供配置选择、固定版本、手动运行、数据日期、决策说明和关联回测；在既有设置工作区的调度设置旁提供保存绑定及当前绑定状态。保持六工作区，不新增导航工作区。实际持仓 ledger 继续单独编辑；信号重算不写 ledger。手动信号与每日调度共用同一解析与任务记录。

## 前端兼容与单写者原则

仅一位 frontend/integration owner 修改 `app/web/static/{app.js,index.html,styles.css}`、`app/main.py` 的服务初始化/路由挂载及导航绑定。可新增 `app/web/static/consolidation.js` 与相应局部样式，避免把所有新逻辑塞进 app.js；模块仅负责本轮能力，现有全局函数通过明确挂载点调用。不得整体重写现有 4790 行前端或引入框架。

保留六个 workspace ID、现有按钮与自动化定位、图表库、fetch base URL、所有旧端点与主要字段。新增控件渐进增强；某种对象缺历史快照或不支持某能力时禁用并给原因，不让整个工作区失败。后台计算状态不阻断其他工作区浏览。

## 验收与回滚原则

现有 baseline 441 tests 与 HTTP smoke 47 已由协调者在等价隔离 fixture 验证。每批通过针对性行为测试后，最终使用同一 fixture 跑全套与 smoke，比较原 endpoints 的关键结果。Golden AMV/reference、组合归因、表达式与因子原样结果、人工 ledger 均须保持。`persist=False` 修复单列为有意行为纠正。

新增能力必须通过浏览器验收：任务历史、配置版本、两种筛选方案复用、结果比较/重跑、每日信号绑定均能从原页面使用。HTTP 通过而 UI 没接入不算完成。

新持久对象只写受保护的 results/strategies 子目录；旧源码回滚时保留这些文件，不能用源码包覆盖运行数据。旧配置/历史/用户代码不做破坏性迁移；schema_version 增量支持，未知新版对象给清晰错误。回滚恢复源码与服务，保留新对象用于再次升级；降级代码不认识的新对象不注入旧 API。数据更新中的真实业务写入不靠源码回滚撤销，必须保留既有批次记录与业务写入语义。本轮测试和发布只使用隔离 fixture，不触发生产真实同步，不增加全量行情副本或新的运维系统。

发布前由协调者创建新 before 快照、after 包与校验清单，在隔离 stage 完成整包正反向和中断恢复演练；维护窗口才停生产/切换/启动。应用启动不得触发数据重写或对历史运行状态的批量修改。所有发布使用现有外置 source_release 工具，任务 worker 不自行上线。
