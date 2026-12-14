# System Consolidation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 已分派角色不得重新启动分工；遵循 root 的任务门控与文件 ownership。

**Goal:** 完成七项功能整合，并在现有六工作区中接通任务历史、策略配置版本、筛选方案、结果比较/复现与每日信号配置闭环，保留所有既有前端功能。

**Architecture:** 共用任务生命周期和应用服务，通过薄适配器保留现有各回测、筛选、同步执行器。新增可复用配置和版本对象，持久化使用现有受保护运行目录；前端由单一 owner 在现有页面渐进接入。

**Tech Stack:** Python 3.12 / FastAPI / pandas / NumPy / Parquet / DuckDB / 原生 JavaScript；不新增依赖或外部基础设施。

## Global Constraints

- 用户已批准七项全部整改；本轮持续完成，不在基础 API、部分子项目或未接 UI 时停止，不再逐段索取审批。
- 隔离工作树：`C:\Users\developer\.codex\worktrees\qbw-consolidation-20261207\qbw`；baseline main=`0a581f3`。所有 worker 并非独占代码库，不得覆盖他人修改。
- 设计契约见 [system-consolidation.md](../architecture/system-consolidation.md)，第一批精确接口见 `.work/task-01-brief.md`。
- 六个 workspace ID、旧 URL、现有表单按钮、图表和主要 JSON 字段保留；新字段仅兼容性增加，已有选股→策略及两页回测复用必须继续工作。
- 不合并引擎、不改交易/费用/撮合/指标/复权/PIT 计算，不批改历史 running，不改用户手工 ledger；`persist=False` 不再留下持久 running 是明确修正。
- 不读/复制生产 secrets，不把 env/token/raw source 写到任务日志。用户策略源码版本可保存在受保护策略目录，与任务输入快照分开。
- 运行数据与用户配置不纳 Git；新 runtime 对象放 results/strategies 子目录，版本化且原子写入；源码回滚不删除它们。
- 本地缺 pytest/FastAPI，不安装依赖。协调者负责新远端 stage 与快照；所有集成测试使用 `/home/qbw-user/quant-venv/bin/python` 和隔离 fixture，禁调度、不调用生产外部写入。
- baseline 441 tests + HTTP smoke 47 已验证，可复用同一 fixture。新增测试必须验证行为，不能只检查源码字符串或 mock 实现细节。
- 完整实施进度由 root 维护 `.superpowers/sdd/progress.md`；本计划文档不由 worker 任意改写。

## 分工与并行依赖

| Owner | 独占边界 | 不得并行改动的共享文件 |
| --- | --- | --- |
| A task-foundation | app/tasks/*、routes/tasks.py、task tests | main/web/业务路由留给后续 owner |
| B data | data inventory/maintenance/sync、catalog 写入、相关 ingestion 脚本与 data 路由/CLI | scheduler 集成由 I；backtest adapters 不得由 B 修改 |
| C execution/results | backtest execution/commands/adapters/results/replay、4 个执行路由、run_history、对应 tests | strategy catalog、screen、web 不碰 |
| D configurations/screen/signals | strategy catalog/versions、strategy-library 及新目录路由；screen plans/workflow/两筛选路由；signal configuration/service/routes、对应 tests | registry/engine 计算仅调用；scheduler/main/web 留给 I |
| I integration | main.py、signals/scheduler.py、全部 web/static、本轮端到端/静态契约 tests、更新 README/用户说明 | 不重写领域服务；接口调整先通知对应 owner |
| Root/Astra | 方案、跨任务决策、必要审查、隔离验证与发布 | 不抢写 worker 当前文件；文件责任转交先记录 |

owner 是职责，不要求五个 agent 同时运行。第一批 A 实施；B 可独立调查并准备测试，按 root 门控实施。第二批 A 稳定后 C 开工，B 继续数据核心。D 的配置先于 results/signals；screen 可独立于数据维护实施。I 在各服务接口稳定后逐批挂载并接 UI，不必等到最后才发现集成问题。任何跨 owner 文件变更由 root 排队交接。

依赖：A→C；A+B→数据维护；A+配置→signals；C+配置+inventory→compare/replay；A→screen jobs；全部领域→最终 UI/Golden/发布。每个批次都有可独立审查的行为测试，批次通过不代表整体完成。

## 统一接口与对象

TaskService 全部方法、schema、owner 恢复与保密约束严格使用设计文档和 task-01 brief。后续运行器统一用 create/start/progress/succeed/fail；完整结果保留在领域 store，task 的 result_ref/legacy_ref 仅 `{kind,id}`。

- `BacktestExecutionService(settings, tasks).run(RunCommand) -> RunOutcome`；RunCommand.entry 为 unified/legacy_strategy/portfolio/portfolio_rule，payload 保留各原请求语义，RunOutcome 包含兼容 payload 和可选运行 ID。
- `scan_inventory(data_dir, *, refresh=False) -> InventorySnapshot`；`invalidate_inventory(data_dir, paths=None)`；`upsert_asset_metadata(data_dir, entries, *, replace=False)`。
- `run_maintenance(settings, request, *, task=None) -> MaintenanceResult`；request.kind 为 daily/full_history/ensure_scope，输入结构和现有命令对应。
- `StrategyCatalog.list()/get(id)`；`StrategyVersionStore.save(strategy_id, *, params, universe, label=None, configuration_id=None) -> StrategyRevision`，`get(configuration_id, revision=None)`；配置引用始终有 stable configuration_id 与 immutable revision。
- `ScreenPlan` 的 mode 为 expression/factor，request 是对应现有请求结构；`ScreenWorkflow.run(mode, request, *, task=None) -> ScreenOutcome`。
- compare/replay 与 signal configuration 的 HTTP 契约以设计文档为准；新增路径不得被动态 `/{id}` 提前吞掉。

所有新领域服务可通过普通 Python 调用，不依赖 FastAPI Request；路由只做输入转换与响应兼容。TaskService 为应用生命周期单例；脚本服务有自己的真实 owner，不能每个请求重建 owner。

## Task 0：隔离、基线与契约冻结（Root）

Files: `.work/` 验证材料、`.superpowers/sdd/progress.md`，不改应用。

- [ ] 建新 stage，记录 source commit/package/fixture 指纹与生产边界；复用等价 fixture，不允许写入生产 data/results/strategies/config 的符号链接。
- [ ] 记录 441 + 47 基线证据和 Golden 使用的数据来源；缺参考 fixture 导致 skip 不计作 Golden 通过。
- [ ] 将第一批 brief 与设计公共协议发送 worker，登记 ownership；A 开工，B 先独立数据矩阵/测试准备。

验收：能明确说明每个测试写到哪里；stage 禁 scheduler；原生产只读无变更。

## Task 1：共用任务基础（A）

Create: `app/tasks/{__init__,models,store,service}.py`、`app/api/routes/tasks.py`、`tests/test_task_service.py`。

Interfaces: 使用 `.work/task-01-brief.md` 原样协议；路由先实现未挂载，I 后续初始化服务、挂载路由和只读历史聚合。

- [ ] 先写失败测试：生命周期、终态幂等/拒绝退回、非法 ID/进度、persist=False 不创建任何文件、过滤与错误安全输出。
- [ ] 验证原子写失败保留旧 JSON；未知异常不泄漏 sentinel token。
- [ ] 实现 stdlib JSON store、任务服务和安全 API；不要实现新队列或取消业务的抽象框架。
- [ ] 验证 owner 恢复：已死前实例→interrupted；当前/同目录其他存活实例/未知 liveness 不变；PID reuse 有身份校验；旧 backtest JSON 字节不变。
- [ ] 聚焦测试通过，交报告并提交此批；Astra 审查后冻结接口供 C/D/I 调用。

Run: `python -m pytest tests/test_task_service.py -q`（远端指定 Python，见末尾验证约定）。

## Task 2：数据库存、名称与共同写入原语（B）

Create: `app/data/inventory.py`、`app/assets/catalog_service.py`、`tests/test_data_inventory.py`、`tests/test_asset_catalog_write.py`。
Modify: `app/data/coverage.py`、`coverage_index.py`、`app/assets/catalog.py`、`app/data/sync/market_data.py`、`app/data/storage/parquet_store.py`，必要的相关测试。

Interfaces: 产出 inventory/invalidate/catalog upsert 三个公共函数；已有 CoverageIndex/DataCoverageService 外部返回格式不变。

- [ ] 建表明确 daily/daily_basic 与现有脚本输入/落盘字段、单位、去重键和覆盖范围。记录哪些是不同请求编排，哪些是真重复；不将未知存量单位推测为统一单位。
- [ ] 先写失败测试：已有同名 Parquet 更新后库存刷新；同一库存产生文件概览与某日完整性两种投影；不把 min/max 范围误当每天完整。
- [ ] 测试名称重建和增量写共同使用一处写路径，并保留 benchmark/custom extras、中文名称/pinyin/搜索兼容。
- [ ] 抽取共享扫描/失效通知、原子 merge/upsert 与格式适配；保持现有 entrypoint 的数据语义，不启动全仓转换。
- [ ] 跑 inventory/catalog 新测试和现有 coverage/store/normalize/schema 测试；比对小型固定数据的输出内容而非只验证函数被调用。

Run: `python -m pytest tests/test_data_inventory.py tests/test_asset_catalog_write.py tests/test_coverage_index.py tests/test_data_coverage.py tests/test_assets_catalog.py tests/test_market_data_store_bulk_upsert.py tests/test_data_normalize.py tests/test_data_schema.py -q`。

## Task 3：回测公共编排与兼容入口（C，依赖 Task 1）

Create: `app/backtest/{commands,adapters,execution}.py`、`tests/test_backtest_execution_service.py`。
Modify: `app/api/routes/{backtest_execution,legacy_strategy_api,portfolio_execution_api,portfolio_rule_api}.py`、`app/backtest/runs.py`，对应既有测试；必要的数据加载 helpers 原样迁入 adapter。

- [ ] 先捕捉四入口同一 fixture 的 payload、warning、资金/交易/归因行为及错误状态码；新测试断言服务调用真实保留引擎输出。
- [ ] 抽取 RunCommand/RunOutcome 和 adapters，将 create/save_success/save_failure 收敛到共同编排，所有旧接口仅适配。
- [ ] 任务记录与 backtest_id 通过 legacy_ref/result_ref 关联；运行异常、结果序列化失败都进入可解释终态；persist=False 成功/失败都不留持久任务或回测记录。
- [ ] 保存新运行的请求快照：策略键、公共参数、universe、日期、资金、复权、entry/engine、数据来源；source/revision 后续 Task 4 完成后补入此服务，由 C 自己修改其文件。
- [ ] 验证 user on_bar、builtin BaseStrategy、SIGNAL、PresetStrategy.run_backtest、portfolio engine 分派不变；预热与归因仍存在。
- [ ] 对照 Golden 与旧 API tests 通过后提交；I 挂载任务依赖，不向用户增加必须新填字段。

Run: `python -m pytest tests/test_backtest_execution_service.py tests/test_backtest_run_api.py tests/test_strategy_runner.py tests/test_portfolio_backtest_api.py tests/test_portfolio_strategies_api.py tests/test_golden_amv_api.py -q`。

## Task 4：策略统一目录、配置与不可变版本（D）

Create: `app/strategy/{catalog,versions}.py`、`app/api/routes/strategy_configurations.py`、`tests/test_strategy_configurations.py`。
Modify: `app/api/routes/strategy_library.py`、必要的 `app/strategy/loader.py`/`strategy_factory.py`，仅配置读取/保存层。

- [ ] 先写失败测试：内置/用户/组合规则都可发现；能力与可编辑性准确；旧 list/CRUD 返回仍兼容。
- [ ] 实现稳定配置 ID 与内容哈希 revision；保存生效参数/universe/source 指纹，用户代码快照保留在受保护 versions 目录，task 不存 raw source。
- [ ] 验证重命名或编辑当前用户代码后旧 revision 仍可读，保存新版不覆盖旧版；路径穿越/未知 revision/不支持参数明确拒绝。
- [ ] 提供设计中的 strategy-catalog/configurations API；C 将 configuration_id/revision 解析接入回测命令，I 将目录和版本控件接入策略/回测页。
- [ ] 验证保存配置→引用该 revision 运行→任务/结果可显示原 revision 的闭环，不能只验证 CRUD。

Run: `python -m pytest tests/test_strategy_configurations.py tests/test_strategy_saved.py tests/test_strategy_entrypoints.py tests/test_backtest_execution_service.py -q`。

## Task 5：筛选方案与任务工作流（D，依赖 Task 1；与数据维护可串行安排）

Create: `app/screener/{plans,workflow}.py`、`app/api/routes/screen_plans.py`、`tests/test_screen_plans.py`。
Modify: `app/screener/jobs.py`、`app/api/routes/{expression_screening,factor_screening}.py`、对应 tests。

- [ ] 先固定 expression 与 factor 两种请求的结果/排名/PIT/警告；测试保存、加载、改日期运行不会改变原 mode 语义。
- [ ] 实现 plan 不可变 revision 与统一 workflow；复用原表达式/PIT 和因子执行器，不翻译成另一种算法。
- [ ] 后台 job 委托 TaskService 生命周期，保留旧 job_id/进度/轮询结构；完整结果可持久读取，重启不把遗留任务误称仍在执行。
- [ ] I 接入选股页 mode/条件/排序与方案控件；已有生成策略携带 plan revision/as_of/固定股票池说明，旧按钮流程仍可用。
- [ ] 验证 expression 与 factor 方案各一次 save→load→run→生成策略→回测请求闭环；不要把最新截面股票池当动态历史筛选。

Run: `python -m pytest tests/test_screen_plans.py tests/test_screen_jobs.py tests/test_screen.py tests/test_screener_api.py tests/test_screener_engine.py tests/test_pit_universe.py -q`。

## Task 6：数据维护入口委托共同服务（B，依赖 Task 1/2）

Create: `app/data/maintenance.py`、`tests/test_data_maintenance.py`。
Modify: `app/data/sync/{market_data,full_market,scope_sync,runs}.py`、`app/data/preparation.py`、`app/api/routes/data.py`、`app/cli.py`、`scripts/ingestion/{daily_update,sync_all_a,sync_daily_basic,build_asset_names,sync_benchmarks}.py`；其他 ingestion 如确实存在重复写路径才纳入，先通知 root。

- [ ] 对 full_history/daily/ensure_scope 写行为先建 mock-provider 临时仓库测试：重复运行幂等、旧历史保留、部分失败、限速参数和日期范围保真。
- [ ] 将重复获取/规范化/merge/写盘/批次记录迁入共同服务；脚本只保留 CLI 参数和明确的编排 adapter。单位适配遵循 Task 2 矩阵，不能双重 normalize。
- [ ] 同一执行维护 task/sync-run/last-update 的引用；每次写入或部分成功使相关库存缓存失效；名称变化通知 catalog 缓存。
- [ ] I 连接 scheduler 与数据页：保留手动更新、覆盖率、最后更新时间和原日志摘要，补 task 进度/批次结果。脚本子进程可以保留隔离，不在 HTTP 请求或事件循环中加入不受控重阻塞。
- [ ] 验证同一 maintenance 意图经 CLI、HTTP、调度 adapter 得到同样数据结果和失败摘要；测试不访问真实 provider。

Run: `python -m pytest tests/test_data_maintenance.py tests/test_full_market_sync.py tests/test_scope_sync.py tests/test_market_data_sync.py tests/test_data_api.py tests/test_data_cli.py tests/test_sync_run_store.py -q`。

## Task 7：结果比较与可追溯重跑（C，依赖 Task 2/3/4）

Create: `app/backtest/{results,replay}.py`、`tests/test_backtest_replay_compare.py`。
Modify: `app/backtest/execution.py`、`app/api/routes/run_history.py`，必要的 run store 扩展；旧记录只读。

- [ ] 先写失败测试：2–5 个结果比较共同指标与口径差异、组合扩展保留；旧无快照记录不可精确重跑并给明确原因。
- [ ] 完整请求快照包含策略 source/version fingerprint、有效参数、universe、日期、资金、复权、费用与价格来源；任务只引用，用户 source 由版本 store 提供。
- [ ] 实现 compare 与 replay API；replay 使用同一公共执行服务，不复制执行逻辑；parent_backtest_id 与变化许可写入新结果。
- [ ] 测试数据/内置源指纹变化默认 409，不静默以新版冒充旧版；显式允许当前版本时成功但标明非精确复现。相同 fixture 与参数重跑结果等价（忽略新 ID/时间戳）。
- [ ] I 接入历史多选比较、打开口径说明、重跑与漂移提示；保存配置→执行→比较/重跑→历史可打开闭环完成。

Run: `python -m pytest tests/test_backtest_replay_compare.py tests/test_backtest_runs.py tests/test_backtest_run_api.py tests/test_golden_amv_api.py -q`。

## Task 8：每日信号绑定策略配置（D，依赖 Task 1/4；I 负责 scheduler）

Create: `app/signals/configuration.py`、`tests/test_signal_configuration.py`。
Modify: `app/signals/service.py`、`app/api/routes/signals.py`；如需公共 AMV 配置/解释 helper，新建单独文件，原计算函数不改。

- [ ] 先固定未绑定配置时的原 signal/default/source/as_of/ledger 行为；确认现有 AMV 核心复用不被替换。
- [ ] 实现配置绑定 GET/PUT、run 可选 configuration_id/revision、能力校验；未支持 signal 的策略明确拒绝，不对任意 user code 自动承诺每日信号能力。
- [ ] 信号和回测共用参数/来源解析与解释输入；保留末端 eod 与真实持仓判断区别，signal 重算绝不写 ledger。
- [ ] I 在既有策略工作区新增每日信号局部面板，接入配置选择/固定版本/手动运行/解释/关联回测；在设置工作区调度设置旁接入保存绑定和当前绑定状态；scheduler 使用同一配置解析，task/result 记录实际 revision。
- [ ] 验证保存 AMV 配置→回测→绑定日信号→手动与调度 adapter 同一 config revision；默认行为与 ledger 字节不变；参数/来源不支持时可读错误。

Run: `python -m pytest tests/test_signal_configuration.py tests/test_walkforward_and_signals.py tests/test_amv_strategy.py tests/test_golden_amv_api.py -q`。

## Task 9：现有前端与服务生命周期集成（I，贯穿各批次、最后统一验收）

Modify: `app/main.py`、`app/signals/scheduler.py`、`app/web/static/{app.js,index.html,styles.css}`、`tests/test_static_frontend.py`、`README.md`。
Create as needed: `app/web/static/consolidation.js`、`tests/test_consolidation_api.py`，小型 focused 样式允许；不引入前端框架。

- [ ] 在 main 初始化单例 TaskService，受控执行 reconcile，挂载新增 router；scheduler 通过 application/service API 接入，停止时先完成既有生命周期，不批改未知任务。
- [ ] 实现只读历史聚合并以 legacy_ref 去重；旧 backtest/signal/sync 原文件不变，未核实旧状态明确标注。
- [ ] 在现有回测历史加入 task 类型筛选、进度/结果链接及 compare/replay；策略/回测页接 catalog/config revision。
- [ ] 选股页接 expression/factor 两种方案保存/加载/运行和现有策略生成；数据页接统一维护任务进度/批次摘要；策略工作区新增每日信号局部面板、设置工作区调度旁接保存配置绑定。
- [ ] 保留所有旧工作区 ID、原请求字段与原图表按钮；新增 UI 有加载/空值/错误状态，单一失败不使全 app.js 初始化中止。
- [ ] API integration tests 使用真实 app + 临时仓库/fixture/mock provider，覆盖对象跨服务引用；静态测试不能代替浏览器操作。

Run: `python -m pytest tests/test_consolidation_api.py tests/test_static_frontend.py tests/test_health.py -q`。

浏览器必测清单（由 root/指定验证者记录实际观察，不以“应该可用”代替）：

1. 六工作区均能切换；行情搜索/K线、原回测参数运行与保存、策略源码 CRUD/校验、原表达式选股、数据状态/覆盖与设置均维持。
2. 策略目录选内置/用户/组合规则；保存配置 v1、修改成 v2；选择 v1 回测，结果显示 v1。
3. 表达式与因子各保存一个方案，刷新页面加载执行，生成固定池策略并运行；日期/来源标签准确。
4. 运行/成功/失败任务可在历史查询；任务详情链接回原结果；刷新后持久结果可见；不显示假进度。
5. 两条结果可比较；有口径差异有提示；重跑产生新 ID 与父引用；漂移时明确拒绝/选择当前版本，旧无快照记录说明原因。
6. 每日信号选择已保存 AMV revision、保存绑定、手动生成并打开关联回测；不支持类型禁用；手工 ledger 值不变。
7. 数据页一次 mock/fixture 更新显示任务与批次摘要，已有文件追加后覆盖信息刷新；失败有明细且不声称全成功。

## Task 10：完整验收、快照与发布（Root，Astra 必要审查）

- [ ] 各 owner 提交局部测试证据与差异；Astra 重点审查公共协议、版本漂移、旧路由语义、数据单位/写盘边界和 UI 真实接入，无需重复已匹配测试。
- [ ] 在最终同一 commit 的隔离 stage 运行完整 `python -m pytest -q` 与既有 `python scripts/operations/smoke_ui.py`，记录新增数量与 baseline441/47对比，确认没有新增 skip 替代原通过项。
- [ ] 对相同 fixture 比对既有四回测、两筛选、signals、chart/data 公共字段与关键数值；仅排除 ID/时间戳、明确新增元信息和 persist=False 修正。
- [ ] 完成 Task 9 浏览器七组闭环并存验证记录；七项矩阵全部具备服务接入、UI 接入、测试证据，才允许称“全部整改完成”。
- [ ] 创建本轮 before/after 发布快照、源码 manifest 和回滚引用；复用外置 source_release 工具，在隔离副本做整包 forward/reverse/强退 recover。runtime 数据和新配置哨兵均保留。
- [ ] 维护窗口确认无真实运行作业，优雅停服务、切源码、启动并健康/旧端点/新端点冒烟。失败按本轮 journal 恢复源码和服务；不删除新 runtime 配置、历史或用户策略版本。
- [ ] 报告最终 commit、测试与浏览器观察、可用的新流程、残余限制；不以旧代码回滚等同于撤销已发生的数据维护写入。

## 验证命令约定

各任务中的 `python` 均指远端 `/home/qbw-user/quant-venv/bin/python`，工作目录是协调者为本轮建立并核实隔离的 stage。root 设置并核验 `QBW_STAGE` 后使用：

```bash
cd "$QBW_STAGE"
/home/qbw-user/quant-venv/bin/python -m pytest tests/test_task_service.py -q
/home/qbw-user/quant-venv/bin/python -m pytest -q
/home/qbw-user/quant-venv/bin/python scripts/operations/smoke_ui.py
```

smoke 如需服务地址/启动参数，以既有 `--help` 和原47项验证调用为准；仅对禁调度的隔离实例。每次测试预期为对应行为全部通过；不能把尚未执行的命令写成通过。源码指纹变化后仅重跑受影响范围，最终集成再跑一次全套。

## 整体完成矩阵

| 七项 | 代码批次 | 必须看得见的用户能力 |
| --- | --- | --- |
| 任务/历史统一 | 1、3、5、6、8、9 | 同一历史入口查看任务进度/错误与原结果 |
| 回测执行服务 | 3、4、9 | 原两页回测与旧3入口行为保留，统一配置可运行 |
| 数据共同核心/inventory/names | 2、6、9 | 数据页更新、批次状态、覆盖和名称一致刷新 |
| 策略目录/版本参数 | 4、9 | 选择类型、保存参数版本、按版本运行 |
| 两类筛选方案 | 5、9 | 两种模式方案复用并生成带来源的策略 |
| 结果比较/复现 | 7、9 | 勾选比较、按快照重跑、漂移说明 |
| 信号共用配置解释 | 8、9 | 绑定保存的 AMV revision，日信号和关联回测可追溯 |


## 已记录的浏览器基线与 stage 访问

root 已只读验证生产六工作区切换、实际 K 线/指标渲染、策略/选股/数据/设置页面，console error 为空；此为本轮 UI 对照基线，生产未修改。前端切页 hash 更新是异步行为，验收应等待目标 heading 可见后截图，不能把立即快照的旧页误报为应用错误。

新增功能的浏览器操作全部在隔离 stage。现有 iab 可访问服务器；stage 临时端口通过本机 SSH 隧道或 loopback 代理访问，不向外公开敏感的隔离应用。使用 root 控制的禁调度、mock provider、fixture 数据实例，不能在生产点击会运行回测、写配置、同步或生成信号的新流程。
