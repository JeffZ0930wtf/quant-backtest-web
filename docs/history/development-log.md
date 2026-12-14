> 历史资料：保留原始记录。当前目录、部署方式和有效接口约定请从 [项目入口](../../README.md) 查阅。

# 开发日志

## 2026-07-13 电脑A开发汇总

当前电脑：电脑A
主机名：`LAPTOP-58T6KUHO`
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：
- 在 A 股数据底座第一阶段收尾后，继续规划下一阶段“全 A 股票池与批量行情同步”。
- 明确下一阶段不直接进入真实策略开发，而是先补齐 `stock_basic` 字段契约、交易日历服务、全 A 日线 CLI 同步、区间 daily basic CLI 同步、覆盖率增强和数据管理页状态展示。
- 继续保持网页端不开放长区间全市场同步按钮，长任务优先走 CLI。
- 根据设计审查意见修订数据工程边界：全 A 日线同步改为按交易日拉取全市场 daily 截面；新增 `DataManifest`、`coverage_mode`、同步记录 progress/checkpoint、Universe skip reasons 和数据健康度。
- 根据第二轮审查继续冻结关键语义：明确 parquet 是唯一事实来源、manifest 是派生索引；新增 Normalize Layer；明确 strict coverage 的单资产与股票池阈值语义；CLI 批量同步增加 dry-run。
- 根据实现前细节建议补齐：Normalize 后增加 Schema Validation，manifest 增加 `manifest_version` / `schema_version` 和 batch commit，Store 增加 bulk upsert 设计，SyncRunStore 增加 `duration_seconds`，全 A 默认口径和 dry-run 存储估算写入文档。
- 按 Slice 1 plan 开始实现全 A 数据底座第一批后端能力：`stock_basic` schema 扩展、Normalize Layer、Schema Validation、TradingCalendarService 和 bulk parquet upsert。
- 按 Slice 2 plan 继续实现全 A 数据底座第二批后端能力：`DataManifestService`、provider 按交易日拉取全市场 daily 截面接口、`SyncRunStore`。
- 按 Slice 3 plan 实现全市场批量同步 CLI：新增 `FullMarketSyncService`、全市场日线按交易日同步、daily basic 区间同步、dry-run 估算、同步记录落盘和 manifest batch 更新。
- 按 Slice 4 plan 增强数据覆盖率状态：新增 ready ratio、health 字段、只读 `/data/sync-runs`，并扩展 `/data/status` 与 CLI `data status` 输出。

今日新增或重点修改：
- `docs/superpowers/specs/2026-07-13-all-a-universe-batch-sync-design.md`：新增全 A 股票池与批量行情同步设计，覆盖数据契约、交易日历服务、批量同步服务、同步记录、覆盖率增强、`UniverseService` 增强、CLI/API/前端边界、错误处理、测试策略和实施顺序。
- `docs/superpowers/specs/2026-07-13-all-a-universe-batch-sync-design.md`：按审查意见修订，明确 `fetch_daily_by_trade_date()`、交易日截面同步、`DataManifestService`、`SyncRunStore.request/progress/checkpoint`、`coverage_mode=range|strict`、`skip_reasons`、`strict_filters`、`empty_expected/empty_unexpected` 和新的实施顺序。
- `docs/superpowers/specs/2026-07-13-all-a-universe-batch-sync-design.md`：继续补充 manifest 一致性原则、`rebuild()`、Normalize Layer、`checkpoint.dimension/last_success`、`min_ready_ratio`、互斥 skip reason 审计等式、`DataQualityService` 预留和 CLI `--dry-run`。
- `docs/superpowers/specs/2026-07-13-all-a-universe-batch-sync-design.md`：补充 Schema Validation、manifest 版本拆分、manifest 批量提交、Store bulk upsert、daily/basic close 一致性限制、默认全 A 定义、`strict_count` / `strict_exact` 分层和 dry-run 存储体积估算。
- `docs/superpowers/plans/2026-07-13-all-a-data-foundation-slice-1.md`：新增 Slice 1 实施计划，并完成 Task 1-5。
- `app/data/normalize.py`：新增 daily、daily basic、stock basic 归一化函数。
- `app/data/schema.py`：新增写入前 schema validation，阻止关键字段缺失和明显非法值写入 parquet。
- `app/data/calendar.py`：新增 `TradingCalendarService`，支持交易日判断、区间交易日、回退、最近交易日和交易日计数，并带实例级 lazy cache。
- `app/data/providers/tushare_provider.py`：扩展 `DEFAULT_STOCK_BASIC_FIELDS`，补齐 `exchange`、`list_status`、`delist_date`、`is_hs`。
- `app/data/storage/parquet_store.py`：`stock_basic` 写入按 `ts_code` 去重；daily bars 增加 upsert 语义；新增 `bulk_upsert_daily_bars()` 和 `bulk_upsert_daily_basic()`。
- `app/data/sync/market_data.py`：同步写入路径改为 normalize -> validate -> store。
- `tests/test_data_normalize.py`、`tests/test_data_schema.py`、`tests/test_trading_calendar_service.py`、`tests/test_market_data_store_bulk_upsert.py`：新增 Slice 1 单元测试。
- `tests/test_market_data_sync.py`：补充 stock_basic 默认字段和去重测试。
- `docs/superpowers/plans/2026-07-13-all-a-data-foundation-slice-2.md`：新增 Slice 2 实施计划，并完成 Task 1-4 的代码、测试和验证部分。
- `app/data/manifest.py`：新增 `DataManifestService`，明确 manifest 为 parquet 派生索引，支持空加载、原子保存、按资产/数据集更新、从 parquet 重建、区间覆盖检查、精确交易日检查和 batch commit。
- `app/data/providers/tushare_provider.py`：新增 `fetch_daily_by_trade_date()`，用于后续按交易日同步全市场 daily 截面。
- `app/data/sync/market_data.py`：扩展 `MarketDataProvider` protocol，纳入 `fetch_daily_by_trade_date()` 契约。
- `app/data/sync/runs.py`：新增 `SyncRunStatus`、`SyncRunRecord` 和 `SyncRunStore`，支持同步任务 request/progress/checkpoint/duration 字段、原子 JSON 写入和最近记录倒序列表。
- `tests/test_data_manifest.py`、`tests/test_sync_run_store.py`：新增 manifest 与同步记录存储测试。
- `tests/test_market_data_sync.py`：补充 provider 按交易日拉取 daily 截面测试。
- `docs/superpowers/plans/2026-07-13-full-market-sync-slice-3.md`：新增 Slice 3 实施计划，并完成全市场批量同步 CLI 的代码、测试和验证。
- `docs/superpowers/plans/2026-07-13-data-coverage-status-slice-4.md`、`docs/superpowers/plans/2026-07-13-universe-explainability-slice-5.md`、`docs/superpowers/plans/2026-07-13-data-management-frontend-slice-6.md`：补齐后续 Slice 4-6 实施计划。
- `app/data/sync/full_market.py`：新增全市场同步服务，支持 `sync_daily()`、`sync_daily_basic()`、`dry_run_daily()`、`dry_run_daily_basic()`，按交易日循环拉取截面、归一化校验、bulk upsert、manifest batch commit 和同步记录保存。
- `app/cli.py`：新增 `data sync-full-market-daily` 和 `data sync-daily-basic-range`，支持 `--dry-run`、`--coverage-mode`、`--skip-existing`、`--continue-on-error`、`--sleep-seconds`。
- `tests/test_full_market_sync.py`：新增全市场日线同步、daily basic 区间同步和 dry-run 单元测试。
- `tests/test_data_cli.py`：新增全市场日线 dry-run CLI 和 daily basic range 执行 CLI 测试。
- `docs/superpowers/plans/2026-07-13-data-coverage-status-slice-4.md`：完成 Slice 4 实施计划。
- `app/data/coverage.py`：`StockCoverage` 新增 `daily_ready_ratio`、`daily_basic_ready_ratio`、`daily_health`、`daily_basic_health`。
- `app/api/routes/data.py`：新增只读 `GET /data/sync-runs`，并扩展 `/data/status` 输出健康度字段；修正返回注解避免 ready ratio 被 FastAPI 序列化为布尔值。
- `app/cli.py`：`data status` 输出新增 ready ratio 和 health 字段。
- `tests/test_data_coverage.py`、`tests/test_data_api.py`、`tests/test_data_cli.py`、`tests/test_health.py`：补充 Slice 4 覆盖率、API、CLI 和旧契约回归测试。
- `docs/development-log.md`：记录本次设计文档工作。

今日验证：
```text
rg -n "TBD|TODO|待定|placeholder|\?\?\?|以后再说|暂定" docs\superpowers\specs\2026-07-13-all-a-universe-batch-sync-design.md
无匹配。

rg -n "^## |^### " docs\superpowers\specs\2026-07-13-all-a-universe-batch-sync-design.md
确认章节编号连续，覆盖背景、目标、非目标、核心原则、数据契约、服务设计、CLI、API/前端、错误处理、测试策略、实施顺序和已知限制。

rg -n "按股票|逐只|empty_response|缺 `stock_basic`|coverage_mode|DataManifest|fetch_daily_by_trade_date|skip_reasons|strict_filters|checkpoint|progress" docs\superpowers\specs\2026-07-13-all-a-universe-batch-sync-design.md
确认旧的按股票正向循环同步表述已移除，仅保留“不是按股票循环”的反向说明；`缺 stock_basic` 只用于请求股票池过滤的场景；新增关键设计点均已落文档。

rg -n "source of truth|事实来源|Normalize Layer|dry-run|min_ready_ratio|DataQualityService|checkpoint.dimension|raw_count = filtered_count" docs\superpowers\specs\2026-07-13-all-a-universe-batch-sync-design.md
确认 manifest 事实来源边界、归一化层、dry-run、严格覆盖阈值、数据质量预留、通用 checkpoint 和 skip reason 审计等式均已落文档。

rg -n "Schema Validation|manifest_version|schema_version|bulk upsert|duration_seconds|estimated_storage_mb|strict_count|strict_exact" docs\superpowers\specs\2026-07-13-all-a-universe-batch-sync-design.md
确认写入前 schema 校验、manifest 版本、批量写入、同步耗时、存储估算和三档覆盖检查均已落文档。

.\.venv\Scripts\python.exe -m pytest tests\test_market_data_sync.py::test_tushare_stock_basic_default_fields_include_universe_filters tests\test_market_data_sync.py::test_write_stock_basic_deduplicates_by_ts_code_keep_last -p no:cacheprovider
先失败：默认字段缺少全 A 过滤字段，stock_basic 未去重；实现后 2 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_normalize.py -p no:cacheprovider
先失败：`app.data.normalize` 模块缺失；实现后 3 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_schema.py -p no:cacheprovider
先失败：`app.data.schema` 模块缺失；实现后 6 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_trading_calendar_service.py -p no:cacheprovider
先失败：`app.data.calendar` 模块缺失；实现后 3 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_market_data_store_bulk_upsert.py -p no:cacheprovider
先失败：bulk upsert 方法缺失；实现后 3 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_normalize.py tests\test_data_schema.py tests\test_trading_calendar_service.py tests\test_market_data_store_bulk_upsert.py tests\test_market_data_sync.py tests\test_market_data_store_daily_basic.py tests\test_data_coverage.py tests\test_universe_service.py -p no:cacheprovider
42 passed

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
先失败：5 failed, 209 passed，原因是旧 FakeProvider 只返回 `ts_code/trade_date/close`，不满足新的 canonical daily schema；空数据也被 schema validation 误归为 sync_failed。补齐测试假数据字段并让空数据保持 rows=0 后，214 passed, 1 warning。

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

.\.venv\Scripts\python.exe -m pytest tests\test_data_manifest.py -p no:cacheprovider
先失败：`app.data.manifest` 模块缺失；实现后 5 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_market_data_sync.py::test_tushare_provider_fetches_daily_by_trade_date -p no:cacheprovider
先失败：`TushareProvider.fetch_daily_by_trade_date` 方法缺失；实现后 1 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_sync_run_store.py -p no:cacheprovider
先失败：`app.data.sync.runs` 模块缺失；实现后 3 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_manifest.py tests\test_market_data_sync.py::test_tushare_provider_fetches_daily_by_trade_date tests\test_sync_run_store.py -p no:cacheprovider
9 passed

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
223 passed, 1 warning。

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py::test_full_market_daily_sync_fetches_by_trade_date_and_updates_manifest_and_run_store -p no:cacheprovider
先失败：`app.data.sync.full_market` 模块缺失；实现后 `tests\test_full_market_sync.py` 2 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py::test_full_market_daily_dry_run_does_not_call_provider_or_write_files -p no:cacheprovider
先失败：`FullMarketSyncService.dry_run_daily` 方法缺失；实现后 `tests\test_full_market_sync.py` 3 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_cli.py::test_cli_sync_full_market_daily_dry_run_outputs_json_without_provider_calls tests\test_data_cli.py::test_cli_sync_daily_basic_range_executes_and_writes_sync_record -p no:cacheprovider
先失败：Click 返回 exit code 2，命令尚未注册；实现后 `tests\test_data_cli.py` 5 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_full_market_sync.py tests\test_data_cli.py -p no:cacheprovider
8 passed

.\.venv\Scripts\python.exe -m ruff check --no-cache
先失败：`app\data\sync\full_market.py` 有未使用的 `pandas` 导入；移除后 All checks passed!

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
228 passed, 1 warning。

.\.venv\Scripts\python.exe -m pytest tests\test_data_coverage.py::test_stock_coverage_reports_ready_ratio_and_health -p no:cacheprovider
先失败：`StockCoverage` 没有 `daily_ready_ratio` 字段；实现后 `tests\test_data_coverage.py` 4 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_api.py::test_data_sync_runs_returns_recent_records -p no:cacheprovider
先失败：`/data/sync-runs` 返回 404；实现后 `tests\test_data_api.py` 2 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_api.py::test_data_status_includes_health_fields tests\test_data_cli.py::test_cli_data_status_outputs_health_fields -p no:cacheprovider
先失败：API 和 CLI status 缺少 ready ratio / health 字段；实现后目标集合通过。

.\.venv\Scripts\python.exe -m pytest tests\test_data_coverage.py tests\test_data_api.py tests\test_data_cli.py -p no:cacheprovider
13 passed, 1 warning。

.\.venv\Scripts\python.exe -m pytest tests\test_health.py::test_data_status_reports_local_dataset_presence -p no:cacheprovider
先发现 `/data/status` 返回注解导致 `1.0` 被序列化为 `true`；修正为 `dict[str, object]` 后 1 passed, 1 warning。

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
232 passed, 1 warning。

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!
```

## 2026-07-07 电脑A开发汇总

当前电脑：电脑A
主机名：`LAPTOP-58T6KUHO`
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：
- 继续按照数据底座开发计划推进前端数据管理页。
- 在已有 daily basic 存储、同步和覆盖率能力基础上，给网站增加可操作的数据状态查看与单日全 A daily basic 同步入口。
- 保持回测、选股和 K 线工作区不变，本次只补齐数据管理工作区的最小闭环。
- 继续完成 A 股数据底座实施顺序第 13-15 步：条件选股页新增“市值 + 涨幅 + 成交额”模板，评估 `/data/sync/full-market` Web API 小范围开放边界，并完成日志、测试、提交。

今日新增或重点修改：
- `app/api/routes/data.py`：新增 `POST /data/sync/daily-basic-date`，接收 `trade_date`，调用 Tushare provider 和本地 `MarketDataStore` 执行按交易日全市场 daily basic 同步，并返回同步数据集、写入行数和存储路径。
- `app/web/static/index.html`：数据管理工作区从静态占位改为真实控件，新增指定交易日输入、刷新数据状态按钮、单日全 A daily basic 同步按钮、覆盖率状态卡片和同步结果输出区。
- `app/web/static/app.js`：新增数据管理页状态、`/data/status` 拉取、`/data/sync/daily-basic-date` 同步、交易日格式校验、按钮禁用/运行中文案、状态卡片渲染和同步结果渲染。
- `app/web/static/styles.css`：新增数据管理页工具栏布局。
- `tests/test_data_api.py`：新增数据同步 API 测试，验证 `POST /data/sync/daily-basic-date` 会写入本地 daily basic 截面数据。
- `tests/test_static_frontend.py`：新增数据管理页 HTML 控件和 JS 流程的静态契约测试。
- `app/web/static/index.html`：条件选股页新增“市值 + 涨幅 + 成交额”模板，并补充 `total_mv`、`avg_amount5` 排序字段选项。
- `app/web/static/app.js`：新增 `mv-return-amount` 条件选股模板，组合使用 `total_mv`、近 2 日涨幅 `ret2` 和近 5 日均额 `avg_amount5`；补充结果列优先级和中文字段名。
- `docs/superpowers/specs/2026-07-06-a-share-data-foundation-design.md`：补充 2026-07-07 对 `/data/sync/full-market` 的阶段评估结论：当前暂不开放长区间全市场 Web 同步，继续保留 CLI 长任务和网页单日 daily basic 同步边界。
- `tests/test_static_frontend.py`：扩展条件选股静态契约测试，覆盖“市值 + 涨幅 + 成交额”模板、因子请求、过滤规则和字段标签。

今日验证：
```text
.\.venv\Scripts\python.exe -m pytest tests\test_data_api.py -p no:cacheprovider
先失败：POST /data/sync/daily-basic-date 返回 404；实现路由后 1 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py::test_index_contains_data_workspace_controls tests\test_static_frontend.py::test_app_js_contains_data_workspace_flow -p no:cacheprovider
先失败：前端缺少数据管理页控件和 JS 流程；实现后 2 passed, 1 warning。

.\.venv\Scripts\python.exe -m pytest tests\test_data_api.py tests\test_static_frontend.py -p no:cacheprovider
25 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
197 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py::test_index_contains_screener_regions tests\test_static_frontend.py::test_app_js_contains_screener_flow -p no:cacheprovider
先失败：前端尚未包含 `mv-return-amount` 模板；实现后 2 passed, 1 warning。
```

## 2026-07-06 电脑A开发汇总

当前电脑：电脑A
主机名：`LAPTOP-58T6KUHO`
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：
- 根据《因子选股底座设计》的审查意见，补充实现前必须固定的契约级细节。
- 明确基础行情字段、字段单位、窗口因子公式、`FactorRegistry`、`UniverseResult`、全 A 保护顺序、非交易日行为和错误分类。
- 按修订后的设计进入因子选股底座第一阶段实现，先完成后端基础抽象和 API 兼容，不做前端因子编辑器和市值数据源接入。
- 新增 `FactorRegistry`、`UniverseService`、`FactorEngine`，并让 `ScreenerEngine` 改为消费因子结果。
- 保持旧 `indicators` 请求兼容，同时新增 `factors` 请求和 `/factors/preview` 调试接口。
- 组合策略定义新增 `factor_requests` 快照；组合回测结果中的 `daily_selections` 开始区分 `selection_date` 和 `execution_date`。
- 继续把条件选股前端接入因子底座：选股页改为因子模板请求，新增因子预览按钮，并把结果表改为动态字段列。
- 补充下一阶段“A 股数据底座与市值因子接入”设计，明确 daily basic、全 A 覆盖率、显式全市场同步、市值因子和数据管理页的后续建设路径。
- 根据数据底座设计审查意见，进一步收紧 daily basic 全市场同步、upsert 写入、单位归一化、覆盖率分层、Tushare 错误分类、Web 同步边界和因子读取服务拆分。
- 按修订后的 A 股数据底座设计进入第一批实现：完成 daily basic 本地存储、upsert 写入、DuckDB 查询、Tushare provider 方法、单位归一化、单票同步和按交易日批量同步。
- 继续补齐数据底座第二批能力：新增 daily basic CLI 同步入口、轻量覆盖率服务，并扩展 CLI/API 的 `/data/status` 输出。
- 继续完成数据底座第三批能力：将 `total_mv` / `circ_mv` 市值因子改为可用，新增 `DailyBasicService`，并让 `/factors/preview` 与 `/screener/run` 在请求市值因子时读取 daily basic 截面数据。

今日新增或重点修改：
- `docs/superpowers/specs/2026-07-03-factor-screener-design.md`：补充 `FactorDefinition` / `FactorRegistry`、`UniverseResult`、`local_data_only`、`alias` 多输出命名规则、字段单位约定、`return_pct` / `avg_amount` / `avg_volume` 精确口径、`trade_date` 严格交易日策略、`/factors/preview` 返回限制、screener 与 portfolio backtest 的错误分类，以及调整后的实施顺序。
- `docs/superpowers/plans/2026-07-06-factor-screener-foundation.md`：新增因子选股底座第一阶段实施计划。
- `app/factors/`：新增因子模型、注册表和计算引擎；支持基础行情字段默认输出、Tushare 单位归一化、窗口涨跌幅、平均成交额/成交量和指标库因子。
- `app/universe/`：新增股票池模型与解析服务；支持 manual 股票池和 `all_a.local_data_only=true` 的本地数据过滤。
- `app/screener/models.py`、`app/screener/engine.py`：`ScreenerRequest` 新增 `factors` 字段；引擎改为调用 `FactorEngine`，旧 `indicators` 自动转换并保持旧错误信息。
- `app/api/routes/screener.py`、`app/main.py`：`/screener/run` 接入 `UniverseService`；新增 `/factors/preview`。
- `app/portfolio_backtest/models.py`、`app/portfolio_backtest/engine.py`：组合回测请求新增 `factor_requests`；`DailySelection` 新增 `selection_date` 和 `execution_date`。
- `app/portfolio_strategies/base.py`、`app/portfolio_strategies/examples.py`、`app/api/routes/portfolio_strategies.py`：组合策略定义和快照新增 `factor_requests`。
- `app/web/static/index.html`：条件选股模板新增“近 2 日涨幅突破”，选股表单新增“预览因子”按钮。
- `app/web/static/app.js`：条件选股请求改为发送 `factors`；新增 `/factors/preview` 调用；选股结果和因子预览共用动态字段表格渲染。
- `app/web/static/styles.css`：新增按钮行和次级按钮样式。
- `docs/superpowers/specs/2026-07-06-a-share-data-foundation-design.md`：新增并修订 A 股数据底座与市值因子接入设计，覆盖 daily basic 存储、按交易日全市场同步、upsert 批量写入、单位归一化、覆盖率服务、全 A 显式同步、数据管理 API、`DailyBasicService`、`DailyBasicFactorCalculator` 和测试策略。
- `docs/superpowers/plans/2026-07-06-a-share-data-foundation.md`：新增 A 股数据底座第一批实施计划，先聚焦后端 daily basic 存储、查询、provider 和同步助手。
- `app/data/storage/parquet_store.py`：新增 `BatchWriteResult`、`daily_basic_path()`、`write_daily_basic()`、`upsert_daily_basic_batch()` 和 `has_daily_basic()`；默认按 `trade_date` upsert，`overwrite=True` 时整文件替换。
- `app/data/storage/duckdb_market_data.py`：新增 `daily_basic()` 查询，支持字段选择、日期过滤和按 `trade_date` 排序。
- `app/data/providers/tushare_provider.py`：新增 `DEFAULT_DAILY_BASIC_FIELDS`、`fetch_stock_daily_basic()` 和 `fetch_daily_basic_by_trade_date()`。
- `app/data/sync/market_data.py`：新增 `sync_stock_daily_basic()`、`sync_daily_basic_by_trade_date()` 和 `_normalize_daily_basic()`；市值字段从万元转元，股本字段从万股转股。
- `app/cli.py`：新增 `data sync-stock-daily-basic`、`data sync-daily-basic-date`，并让 `data status` 输出 daily/daily_basic 文件数与覆盖率字段。
- `app/data/coverage.py`：新增 `DataCoverageService` 和 `StockCoverage`，默认轻量统计文件数量，传入日期参数时才检查范围或精确交易日覆盖。
- `app/api/routes/data.py`：扩展 `GET /data/status`，支持 `start_date/end_date/trade_date` 查询参数，返回 daily/daily_basic 覆盖率字段。
- `app/data/daily_basic.py`：新增 `DailyBasicService` 和 `DailyBasicSnapshot`，按资产列表和精确 `trade_date` 读取 daily basic 截面，缺失时返回 warning。
- `app/factors/registry.py`：将 `total_mv` / `circ_mv` 从 `unavailable` 调整为 `stable`，单位明确为元。
- `app/factors/engine.py`：`FactorEngine.calculate()` 新增 `daily_basic_data` 输入，支持 static daily basic 因子输出；缺失时输出 `None` 并 warning。
- `app/screener/engine.py`：新增 `daily_basic_data` 参数并透传给 `FactorEngine`。
- `app/api/routes/screener.py`：`/factors/preview` 和 `/screener/run` 在请求 daily basic 类因子时通过 `DailyBasicService` 读取本地 daily basic；缺失 warning 只返回一次。
- `app/backtest/runs.py`：修复快速连续创建回测记录时 `list()` 排序不稳定的问题，增加 `finished_at` 和文件修改时间作为同秒排序兜底。
- `tests/test_market_data_store_daily_basic.py`：新增 daily basic 存储、upsert、batch 写入和 DuckDB 查询测试。
- `tests/test_data_cli.py`：新增 daily basic CLI 同步和 data status 覆盖率输出测试。
- `tests/test_data_coverage.py`：新增覆盖率服务测试，覆盖轻量文件计数、区间覆盖和精确交易日覆盖。
- `tests/test_daily_basic_service.py`：新增 daily basic 截面读取和缺失 warning 测试。
- `tests/test_factor_registry.py`、`tests/test_factor_engine.py`：新增市值因子 stable、daily basic 因子读取和缺失输出测试。
- `tests/test_screener_engine.py`、`tests/test_screener_api.py`：新增条件选股引擎/API 使用 `total_mv` 过滤、排序和预览的测试。
- `tests/test_health.py`：更新 `/data/status` API 契约，加入 daily/daily_basic 覆盖率字段。
- `tests/test_factor_registry.py`、`tests/test_universe_service.py`、`tests/test_factor_engine.py`：新增因子注册表、股票池解析和因子计算测试。
- `tests/test_market_data_sync.py`、`tests/test_screener_engine.py`、`tests/test_screener_api.py`、`tests/test_portfolio_backtest_engine.py`、`tests/test_portfolio_strategies.py`、`tests/test_portfolio_strategies_api.py`：更新 daily basic 同步、旧接口兼容、新 factors 请求、preview 接口和组合策略快照测试。
- `tests/test_static_frontend.py`：补充条件选股前端的因子预览、动态渲染和 factors 请求静态契约。
- `docs/development-log.md`：补充今天电脑A的设计修订和实现记录。

今日验证：

```text
git fetch
git status --short --branch
当前 main 与 origin/main 同步，修订前工作区干净。

rg -n "^### 8\.|TBD|TODO|待定|placeholder|\?\?\?|FactorKind|unavailable|selection_date|returned_count|local_data_only" docs\superpowers\specs\2026-07-03-factor-screener-design.md
确认 8.x 小节编号连续，新增契约关键词均已落入文档，无未完成占位。

git diff --check
仅提示 Windows CRLF 换行转换，无空白错误。

.\.venv\Scripts\python.exe -m pytest tests\test_factor_registry.py -p no:cacheprovider
3 passed

.\.venv\Scripts\python.exe -m pytest tests\test_universe_service.py -p no:cacheprovider
3 passed

.\.venv\Scripts\python.exe -m pytest tests\test_factor_engine.py -p no:cacheprovider
3 passed

.\.venv\Scripts\python.exe -m pytest tests\test_screener_engine.py -p no:cacheprovider
4 passed

.\.venv\Scripts\python.exe -m pytest tests\test_screener_api.py -p no:cacheprovider
6 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest tests\test_portfolio_strategies.py tests\test_portfolio_backtest_engine.py tests\test_portfolio_strategies_api.py -p no:cacheprovider
13 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
168 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py::test_index_contains_screener_regions tests\test_static_frontend.py::test_app_js_contains_screener_flow -p no:cacheprovider
2 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py tests\test_screener_api.py -p no:cacheprovider
28 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
168 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

rg -n "TBD|TODO|待定|placeholder|\?\?\?|以后再说|暂定" docs\superpowers\specs\2026-07-06-a-share-data-foundation-design.md
无匹配。

rg -n "all_a_daily|按股票逐只同步|若 Tushare 返回万元，则写入或因子层|write_daily_basic\(self, data: pd.DataFrame, \*, code: str\)" docs\superpowers\specs\2026-07-06-a-share-data-foundation-design.md
无旧契约残留。

rg -n "^## |^### " docs\superpowers\specs\2026-07-06-a-share-data-foundation-design.md
确认章节编号连续。

.\.venv\Scripts\python.exe -m pytest tests\test_market_data_store_daily_basic.py -p no:cacheprovider
先失败：7 failed，原因是 `MarketDataStore` / `DuckDBMarketData` 缺少 daily basic 方法；实现后 7 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_market_data_sync.py -p no:cacheprovider
先失败：ImportError，原因是 `_normalize_daily_basic` 尚未实现；实现后 12 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_market_data_store_daily_basic.py tests\test_market_data_sync.py -p no:cacheprovider
19 passed

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
180 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

.\.venv\Scripts\python.exe -m pytest tests\test_data_cli.py -p no:cacheprovider
先失败：两个新增 CLI 命令返回 exit code 2；实现后 3 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_data_coverage.py tests\test_health.py::test_data_status_reports_local_dataset_presence -p no:cacheprovider
先失败：`app.data.coverage` 模块缺失；实现后 4 passed, 1 warning。

.\.venv\Scripts\python.exe -m pytest tests\test_data_cli.py tests\test_data_coverage.py tests\test_health.py::test_data_status_reports_local_dataset_presence -p no:cacheprovider
7 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
186 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

.\.venv\Scripts\python.exe -m pytest tests\test_factor_registry.py tests\test_factor_engine.py -p no:cacheprovider
先失败：`total_mv` 仍为 unavailable，`FactorEngine.calculate()` 不接受 `daily_basic_data`；实现后 8 passed。

.\.venv\Scripts\python.exe -m pytest tests\test_daily_basic_service.py tests\test_screener_engine.py tests\test_screener_api.py -p no:cacheprovider
先失败：`app.data.daily_basic` 模块缺失；实现后 15 passed, 1 warning。

.\.venv\Scripts\python.exe -m pytest tests\test_screener_api.py::test_factors_preview_reports_missing_daily_basic_once -p no:cacheprovider
先失败：缺失 daily basic warning 重复；修复后通过。

.\.venv\Scripts\python.exe -m pytest tests\test_backtest_runs.py::test_list_returns_recent_records_with_limit_and_offset tests\test_backtest_run_cli.py::test_backtest_list_cli_accepts_limit_and_offset -p no:cacheprovider
2 passed

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
194 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!
```

## 2026-07-03 电脑A开发汇总

当前电脑：电脑A
主机名：`LAPTOP-58T6KUHO`
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：
- 根据后续真实选股策略需求，补充“因子选股底座”设计文档。
- 明确选股模块后续需要支持市值、板块、指定时间段涨跌幅、成交量、成交额和自定义指标等因子。
- 设计统一的 `UniverseService`、`FactorEngine` 和 `FactorRequest` 模型，让条件选股页、组合回测策略和后续真实策略共享同一套选股能力。
- 明确第一阶段全 A 股票池保护策略：基于本地已有数据运行，不在一次网页请求里隐式同步几千只股票历史行情。

今日新增或重点修改：
- `docs/superpowers/specs/2026-07-03-factor-screener-design.md`：新增因子选股底座设计，覆盖股票池模型、因子模型、FactorEngine、选股 API、组合策略接入、数据准备、错误处理、测试策略和实施顺序。
- `docs/development-log.md`：补充今天电脑A的设计工作记录。

今日验证：

```text
rg -n "TBD|TODO|待定|placeholder|xxx|\?\?\?" docs\superpowers\specs\2026-07-03-factor-screener-design.md
仅命中文档中的股票代码格式示例 xxxxxx.SZ，无未完成占位。
```

## 2026-07-02 电脑A开发汇总

当前电脑：电脑A
主机名：`LAPTOP-58T6KUHO`
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：
- 修复策略驱动组合回测在结束日为非交易日时误报缺行情的问题。根因是本地交易日历未覆盖请求区间，导致数据可用性检查把 `20260131` 这种非交易日当成必须有日线数据的日期；现已在数据准备阶段优先尝试补齐 SSE 交易日历，补齐失败时回退到原有自然日判断。
- 本轮补充实现策略驱动组合回测：前端只选择后端 Python 策略和回测起止日期，不再暴露股票池、单股仓位上限、最大持仓和现金保留等策略参数。
- 新增 `app/portfolio_strategies/` 策略模块，包含组合策略基类、注册表、示例策略 `ma-volume-breakout` 和个股收益归因计算。
- 新增 `GET /portfolio-strategies` 与 `POST /portfolio-strategies/run`，运行时按策略定义自动构造组合回测请求、扩展 `warmup_days` 数据准备范围、保存策略快照并持久化回测记录。
- 组合回测结果新增 `asset_contributions`、`best_asset`、`worst_asset`，前端新增个股贡献卡片和贡献明细表。
- 回测净值 SVG 曲线新增 X/Y 坐标轴、刻度与日期标签，继续保持无前端构建链。
- 继续按组合回测与条件选股开发框架进入阶段 F：图表工作台前端。
- 在现有 `/app` 静态网站中新增行情图表工作台，作为个股走势和指标查看入口。
- 图表工作台支持股票代码自然输入、日期区间、展示周期/复权控件预留、主图指标多选和 1-4 个副图选择。
- 当前第一版采用原生 SVG 渲染，避免在无本地 vendor 文件和无 npm 构建链的情况下临时引入新依赖。
- 主图固定渲染 K 线，并支持 MA、BOLL 等 overlay 指标；副图支持成交量、成交额、MACD、KDJ 等 pane 指标。
- 修复 `/chart/data` 在本地缺数据时直接进入指标计算导致错误不清晰的问题，阶段 F 曾先通过数据准备返回明确错误。
- 按前端工作区设计进入阶段 G：将 `/app` 重构为侧边栏 + 多工作区布局。
- 新增大盘总览、策略回测、条件选股、个股 K 线、数据管理、系统配置六个工作区。
- 新增 hash router：`/app` 默认改写为 `#/market`，未知工作区回到大盘总览，选股点击股票跳转 `#/chart?code=...`。
- 继续进入阶段 H：引入本地 Lightweight Charts v5.2.0 vendor 文件，个股 K 线工作区升级为可拖动、可缩放的专业 K 线查看器。
- `/chart/data` 阶段 H 改为本地只读：`start_date/end_date` 可省略或为 `null`，按本地 parquet 自动推断全量日线范围；缺本地数据时返回 404，不在图表查询里自动同步。
- 启动本地网站供验收：`http://127.0.0.1:8002/app`。

今日新增或重点修改：
- `app/data/preparation.py`：`DataPreparationService.prepare()` 在资产覆盖检查前尝试同步交易日历，避免非交易日结束日期造成误判。
- `tests/test_data_preparation.py`：新增结束日为非交易日、本地行情只覆盖到最后开市日时仍应判定 ready 的回归测试。
- `app/portfolio_strategies/base.py`：新增 `PortfolioStrategyDefinition` 和 `PortfolioStrategy`，明确策略元信息、选股规则、仓位限制、调仓/卖出/现金规则和 `warmup_days`。
- `app/portfolio_strategies/examples.py`：新增示例组合策略 `ma-volume-breakout`，使用完整 A 股代码、均线过滤、成交额排序和固定仓位约束。
- `app/portfolio_strategies/registry.py`：新增组合策略注册表和未知策略错误。
- `app/portfolio_strategies/attribution.py`：新增个股收益归因，支持多次买卖、期末仍持仓和缺失期末市值 warning。
- `app/api/routes/portfolio_strategies.py`：新增组合策略列表和策略驱动组合回测运行接口。
- `app/portfolio_backtest/models.py`：组合回测结果新增个股归因字段，旧结果缺字段时保持兼容。
- `app/main.py`：挂载 `portfolio-strategies` 路由。
- `app/web/static/index.html`：组合回测表单改为策略选择 + 起止日期；新增个股贡献面板。
- `app/web/static/app.js`：新增组合策略列表加载、`/portfolio-strategies/run` 调用、个股贡献渲染和带坐标净值曲线。
- `app/web/static/styles.css`：新增个股贡献卡片、贡献表和净值图坐标网格样式。
- `tests/test_portfolio_strategies.py`、`tests/test_portfolio_strategies_api.py`：新增策略注册、策略定义、归因和新 API 测试。
- `tests/test_static_frontend.py`：更新组合回测前端契约，确认不再暴露策略内部参数。
- `app/web/static/index.html`：新增 `chart-form`、股票代码/日期/周期/复权控件、主图指标区域、副图数量和副图指标选择区域；新增行情图表展示区、图例和 warnings 区域。
- `app/web/static/app.js`：新增指标库加载、图表请求构造、默认行情自动加载、K 线渲染、overlay 指标线渲染、副图柱线渲染和图表 warnings 展示。
- `app/web/static/styles.css`：新增图表工作台、指标选项、K 线主图、副图、图例、warning、A 股红涨绿跌蜡烛图样式。
- `app/api/routes/chart.py`：阶段 F 曾接入数据准备；阶段 H 已调整为只读本地行情并支持省略日期后的全量范围推断。
- `tests/test_static_frontend.py`：补充阶段 F 静态前端区域、JS 流程和 CSS 规则测试。
- `tests/test_chart_api.py`：补充图表接口数据准备失败时返回清晰错误的测试。
- `docs/superpowers/specs/2026-07-02-frontend-workspaces-and-professional-kline-design.md`：新增前端工作区与专业 K 线查看设计。
- `docs/superpowers/plans/2026-07-02-phase-g-frontend-workspaces.md`：新增阶段 G 实施计划。
- `app/web/static/index.html`：重构为 `app-layout`、`workspace-nav` 和六个 `workspace-*` 页面区域，现有功能按工作区迁移且保持 ID 唯一。
- `app/web/static/app.js`：新增 `ROUTES`、hash route/query 解析、工作区切换、未知 route 处理、图表工作区 resize 和选股跳转图表页逻辑。
- `app/web/static/styles.css`：新增侧边栏、active 工作区、market/status 卡片、移动端横向导航样式。
- `tests/test_static_frontend.py`：补充阶段 G 侧边栏、workspace、router JS 和 CSS 契约测试。
- `app/web/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js`：新增 Lightweight Charts v5.2.0 本地 vendor 文件。
- `app/web/static/vendor/lightweight-charts/VENDOR.md`：记录 vendor 版本、来源、Apache-2.0 许可和 TradingView attribution 要求。
- `app/indicators/models.py`：`ChartDataRequest.start_date/end_date` 改为可选，保留有值时的日期区间校验。
- `app/web/static/index.html`：图表日期输入默认留空，新增“回到最新”按钮，价格图容器改为专业图表挂载点。
- `app/web/static/app.js`：新增 Lightweight Charts 渲染适配器、主图/副图时间轴同步、最新窗口重置、完整参数 request key 和 SVG 降级渲染。
- `app/web/static/styles.css`：补充专业图表容器、按钮行和空状态样式。
- `tests/test_chart_api.py`：补充省略日期推断本地日期范围、缺本地数据 404、空字符串日期 422 等测试。
- `tests/test_static_frontend.py`：补充 vendor 静态服务、脚本加载、回到最新按钮和专业图表适配器静态契约测试。

今日验证：

```text
.\.venv\Scripts\python.exe -m pytest tests\test_data_preparation.py -p no:cacheprovider
5 passed

真实请求复现：
POST /portfolio-strategies/run
strategy_name=ma-volume-breakout
start_date=20260102
end_date=20260131
返回 200，生成 backtest_id=c644ca2f77a749eaa40102769b9594c5，asset_contributions=3，warnings=[]

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
156 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

git diff --check
仅提示 Windows CRLF 换行转换，无空白错误

.\.venv\Scripts\python.exe -m pytest tests\test_portfolio_strategies.py tests\test_portfolio_strategies_api.py -p no:cacheprovider
11 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
22 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m pytest tests\test_portfolio_strategies.py tests\test_portfolio_strategies_api.py tests\test_portfolio_backtest_api.py tests\test_portfolio_backtest_engine.py tests\test_backtest_runs.py -p no:cacheprovider
24 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
155 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

git diff --check
仅提示 Windows CRLF 换行转换，无空白错误

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
16 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest tests\test_chart_api.py -p no:cacheprovider
8 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
135 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

git diff --check
仅提示 Windows CRLF 换行转换，无空白错误

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
19 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
138 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

git diff --check
仅提示 Windows CRLF 换行转换，无空白错误

.\.venv\Scripts\python.exe -m pytest tests\test_chart_api.py -p no:cacheprovider
11 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
21 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
143 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

git diff --check
仅提示 Windows CRLF 换行转换，无空白错误

http://127.0.0.1:8002/health
200 OK

http://127.0.0.1:8002/chart/data
省略 start_date/end_date 请求返回 200，样例 000001.SZ 返回 22 根 K 线，范围 20240102-20240131

.\.venv\Scripts\python.exe -m pytest tests\test_static_frontend.py -p no:cacheprovider
21 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider
143 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache
All checks passed!

git diff --check
仅提示 Windows CRLF 换行转换，无空白错误
```

当前结果：
- 用户反馈的 `Market data preparation failed: stock:600000.SH ... stock:601799.SH ...` 已复现并修复；同样参数本地真实请求已成功运行。
- 策略驱动组合回测第一版已完成：以后新增组合策略时优先在后端 Python 策略类中定义股票池、指标、筛选、排序和仓位规则，前端只负责选择策略和日期。
- 新接口会保存策略快照和个股贡献归因，历史记录可直接回看本次回测使用的策略定义。
- 回测页已新增最大收益个股、最大亏损个股和个股贡献明细表。
- 阶段 F 图表工作台前端第一版已完成，可在 `/app` 页面查看个股 K 线、主图叠加指标和 1-4 个副图指标；阶段 H 后图表页默认留空日期并加载本地全量日线。
- 本机实测 `/chart/data` 省略日期时，`000001.SZ` 返回 22 根 K 线、1 个主图指标和 2 个副图。
- 阶段 G 前端工作区重构已完成，`/app` 默认进入大盘总览，回测、选股、个股 K 线、数据管理和系统配置已拆为独立工作区。
- 阶段 H 专业 K 线第一版已完成：主图 K 线、overlay 指标、副图指标使用 Lightweight Charts 渲染；成交量颜色跟随当日 K 线，MACD 柱按正负红绿显示，主图拖拽/缩放同步到副图。
- 修复个股 K 线页只显示 2024 年 1 月样例数据的问题：图表页加载前会显式调用 `/data/ensure-scope`，按当前股票从 `19900101` 同步到上海时区当天，再读取 `/chart/data` 的本地全量数据。
- 优化图表页加载时机：只有进入 `#/chart` 工作区才加载/同步行情，避免打开默认大盘首页时后台同步默认股票。
- 当前服务已启动在 `http://127.0.0.1:8002/app`，可直接验收。
- 后续可继续做图表增强：周线/月线/复权真实计算、回测买卖点叠加、浏览器级自动化截图验证。

## 2026-07-01 电脑A开发汇总

当前电脑：电脑A
主机名：`LAPTOP-58T6KUHO`
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：
- 按 2026-06-30 组合回测与条件选股设计文档进入阶段 B：条件选股后端模块。
- 新增条件选股请求/响应模型、筛选规则评估、排序规则和同步筛选引擎。
- 新增 `POST /screener/run`，当前支持手工股票池，复用本地行情和指标库计算指定日期候选股。
- `all_a` 股票池已在模型中预留，阶段 B 先返回明确的 400 错误，等待后续接入股票基础信息和全 A 批量数据准备。
- 按开发阶段顺序继续进入阶段 C：条件选股页面最小闭环。
- 在现有静态前端中新增条件选股表单、候选股表格、warnings 展示和股票点击钩子。
- 按开发阶段顺序继续进入阶段 D：组合回测后端引擎。
- 新增多股票组合账户、目标权重调仓、持仓快照、组合净值、交易记录和组合回测 API。
- 按开发阶段顺序继续进入阶段 E：组合回测页面最小闭环。
- 在现有静态前端中新增组合回测表单，并展示组合净值、交易、每日持仓和每日选股。

今日新增或重点修改：
- `docs/superpowers/plans/2026-07-01-phase-b-screener-module.md`：新增阶段 B 条件选股模块实施计划。
- `app/screener/models.py`：新增 `ScreenerRequest`、`ScreenerFilter`、`ScreenerSort`、`ScreenerResponse` 等模型。
- `app/screener/rules.py`：新增 AND 条件过滤、字段引用比较和多字段排序。
- `app/screener/engine.py`：新增 `ScreenerEngine`，支持手工股票池、指标摊平、过滤、排序、limit 和缺数据 warning。
- `app/api/routes/screener.py`：新增 `POST /screener/run`。
- `app/main.py`：挂载 screener 路由。
- `tests/test_screener_rules.py`、`tests/test_screener_engine.py`、`tests/test_screener_api.py`：补充阶段 B 单元测试和 API 测试。
- `docs/superpowers/plans/2026-07-01-phase-c-screener-page.md`：新增阶段 C 条件选股页面实施计划。
- `app/web/static/index.html`：新增 `screener-form`、手工股票池输入、条件模板、排序字段、结果数量和候选股结果表。
- `app/web/static/app.js`：新增 `runScreener()`、`buildScreenerRequest()`、`renderScreenerResult()` 和 `renderScreenerWarnings()`。
- `app/web/static/styles.css`：新增选股表单、候选股表、warning 列表和股票代码点击按钮样式。
- `tests/test_static_frontend.py`：补充阶段 C 静态前端区域、JS 契约和 CSS 规则测试。
- `docs/superpowers/plans/2026-07-01-phase-d-portfolio-backtest-engine.md`：新增阶段 D 组合回测引擎实施计划。
- `app/portfolio_backtest/`：新增组合回测模型、组合账户和回测引擎。
- `app/api/routes/portfolio_backtest.py`：新增 `POST /portfolio-backtest/run`，并接入 `BacktestRunStore` 持久化。
- `app/main.py`：挂载 portfolio backtest 路由。
- `tests/test_portfolio_backtest_account.py`、`tests/test_portfolio_backtest_engine.py`、`tests/test_portfolio_backtest_api.py`：补充阶段 D 账户、引擎和 API 测试。
- `docs/superpowers/plans/2026-07-01-phase-e-portfolio-backtest-page.md`：新增阶段 E 组合回测页面实施计划。
- `app/web/static/index.html`：新增 `portfolio-form`、组合股票池输入、仓位限制输入、持仓表和每日选股表。
- `app/web/static/app.js`：新增 `runPortfolioBacktest()`、`buildPortfolioBacktestRequest()`、`renderPortfolioDetails()`、`renderPositions()` 和 `renderDailySelections()`。
- `app/web/static/styles.css`：新增组合回测表单、持仓表、每日选股表和组合明细样式钩子。
- `tests/test_static_frontend.py`：补充阶段 E 静态前端区域、JS 契约和 CSS 规则测试。

今日验证：
```text
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_screener_rules.py tests\test_screener_engine.py tests\test_screener_api.py -q
14 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
118 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache .
All checks passed!

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py -q
10 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
121 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache .
All checks passed!

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_portfolio_backtest_account.py tests\test_portfolio_backtest_engine.py tests\test_portfolio_backtest_api.py -q
7 passed, 1 warning

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
128 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache .
All checks passed!

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests\test_static_frontend.py -q
13 passed, 1 warning

C:\Users\developer\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe --check app\web\static\app.js
exit code 0

.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
131 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache .
All checks passed!
```

当前结果：
- 条件选股后端最小闭环已完成，可用手工股票池在指定交易日运行指标条件筛选。
- 条件选股页面最小闭环已完成，可在 `/app` 直接运行手工股票池选股并查看候选股。
- 组合回测后端最小闭环已完成，可通过 `POST /portfolio-backtest/run` 运行手工股票池组合回测并持久化历史记录。
- 组合回测页面最小闭环已完成，可在 `/app` 运行手工股票池组合回测，并查看组合结果、持仓和每日选股。
- 下一步建议进入阶段 F：图表工作台前端，或先补充 `all_a` 股票池与批量数据准备能力。

## 2026-06-30 电脑A开发汇总

当前电脑：电脑A
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：

- 完成图表数据与指标库第一阶段：后端已有指标库和 `/chart` 数据接口。
- 根据后续真实需求，补充组合回测与条件选股设计，明确后续主线不再围绕单资产引擎硬扩展。
- 完成阶段 A：股票代码自然输入和回测前自动数据准备。
- 已将今日代码和文档推送到 GitHub。

今日新增或重点修改：

- `app/indicators/`：新增指标模型、注册表和计算器，第一批指标包括 MA、BOLL、volume、amount、MACD、KDJ。
- `app/api/routes/chart.py`：新增 `GET /chart/indicators` 和 `POST /chart/data`。
- `docs/superpowers/specs/2026-06-30-chart-indicator-workbench-design.md`：明确图表与指标工作台设计，并细化 `/chart/data` 契约。
- `docs/superpowers/specs/2026-06-30-portfolio-backtest-screener-design.md`：新增组合回测与条件选股设计。
- `docs/superpowers/plans/2026-06-30-phase-a-input-normalization-data-preparation.md`：新增阶段 A 实施计划。
- `app/assets/normalization.py`：新增股票代码规范化，支持 `002074`、`002074.SZ`、`600000`、`600000.SH`。
- `app/data/preparation.py`：新增数据准备服务，封装本地数据可用性检查和缺失数据同步。
- `app/api/routes/strategy.py`：`POST /strategy/run` 在运行前自动准备行情数据，同步失败会持久化为 failed 记录并返回明确错误。
- `app/web/static/index.html`、`app/web/static/app.js`：前端默认股票输入改为 `000001`，不再要求用户输入 `stock:000001.SZ`。

今日验证：

```text
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
104 passed, 1 warning

.\.venv\Scripts\python.exe -m ruff check --no-cache .
All checks passed!
```

当前结果：

- `main` 已推送到 GitHub，最新提交为 `3e7d0e1 实现阶段A输入规范化与数据准备`。
- 下一步开发主线应从 `docs/superpowers/specs/2026-06-30-portfolio-backtest-screener-design.md` 继续，优先进入条件选股模块。

## 2026-06-29 当日开发汇总

当前电脑：电脑A
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

今日主线：

- 完成回测结果持久化设计、边界修订和实现。
- 完成回测历史 API 与 CLI 查询闭环。
- 完成静态前端最小闭环设计、边界修订和实现。
- 当前本地 `main` 已包含上述所有开发内容，准备同步到 GitHub。

已完成能力：

- 每次策略运行生成 `backtest_id`。
- 回测记录保存为本地 JSON，支持 `running`、`success`、`failed`。
- 持久化写入使用 `.tmp` 文件加 `os.replace()` 原子替换。
- `POST /strategy/run` 成功响应新增 `backtest_id`。
- `GET /backtests` 返回历史摘要列表。
- `GET /backtests/{backtest_id}` 返回完整详情。
- CLI 新增 `backtest list` 和 `backtest show <backtest_id>`。
- FastAPI 新增 `/app` 静态页面入口和 `/static` 静态资源挂载。
- 静态前端支持策略运行、结果展示、历史列表、详情加载、净值曲线、交易记录和错误状态。
- 前端实现防重复提交、30 秒超时、历史 50 条截断、净值曲线 500 点降采样和移动端基础适配。

今日主要提交：

```text
b257fed 新增回测结果持久化设计
613b473 完善回测持久化设计边界
e1ef110 补充回测持久化实现约束
4e778fe 实现回测结果持久化
5ce1f7a 新增回测历史查询CLI
a8fc747 新增静态前端最小闭环设计
6377ef8 完善静态前端设计边界
d476e55 细化静态前端设计交互边界
a45968f 实现静态前端最小闭环
```

最终验证：

```text
python -m pytest
69 passed, 2 warnings

python -m ruff check . --no-cache
All checks passed!

git diff --check
无空白错误

HTTP/HTML 冒烟
/app 200，包含 strategy-form
/static/app.js 200，包含 /strategy/run
/health 200
```

## 2026-06-29 静态前端最小闭环实现

当前电脑：电脑A
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 按静态前端最小闭环设计，实现 FastAPI 托管的本地工作台页面。
- 通过浏览器页面完成策略运行、结果展示、历史列表和详情查看。
- 保持无 React/Vite/Node 构建链，继续复用现有后端 API。

新增文件：

```text
app/web/static/index.html
app/web/static/styles.css
app/web/static/app.js
tests/test_static_frontend.py
docs/superpowers/plans/2026-06-29-static-frontend-minimum-loop-implementation.md
```

代码变更：

- `app/main.py` 新增 `/app` 页面入口和 `/static` 静态资源挂载。
- 页面新增策略运行表单、历史回测列表、结果总览、净值曲线、交易记录和诊断信息区域。
- 前端 JS 调用 `POST /strategy/run`、`GET /backtests`、`GET /backtests/{backtest_id}`。
- 实现 `running` 防重复提交、30 秒超时、HTTP 422 解析、失败记录提示和数据不完整兜底。
- 历史列表前端显示最近 50 条，净值曲线超过 500 点时降采样。
- 移动端使用单列布局、历史折叠和交易表横向滚动。

验证进度：

```text
python -m pytest tests/test_static_frontend.py -q
7 passed, 2 warnings

python -m pytest
69 passed, 2 warnings

python -m ruff check . --no-cache
All checks passed!

git diff --check
无空白错误

HTTP/HTML 冒烟
/app 200，包含 strategy-form
/static/app.js 200，包含 /strategy/run
/health 200
```

## 2026-06-29 静态前端最小闭环设计

当前电脑：电脑A
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 为前端最小闭环编写设计文档。
- 确定第一期采用 FastAPI 静态页面，不引入 React/Vite/Node 构建链。
- 明确 `/app` 页面结构、视觉方向、数据流、错误处理和测试策略。

新增文档：

```text
docs/superpowers/specs/2026-06-29-static-frontend-minimum-loop-design.md
```

核心约定：

- 页面入口为 `/app`。
- 静态资源目录为 `app/web/static/`。
- 第一阶段复用现有 `POST /strategy/run`、`GET /backtests`、`GET /backtests/{backtest_id}`。
- 页面支持策略运行、结果展示、历史列表和历史详情。
- 净值曲线第一期使用内置 SVG 渲染，不引入图表库。
- 页面视觉方向为本地量化研究工作台，强调密集、可扫描和数据对齐。
- 补充 API 响应字段契约，前端按真实字段名渲染。
- 策略运行增加 `running` 状态、防重复提交和 30 秒超时。
- 历史列表第一期前端只显示最近 50 条。
- 净值曲线超过 500 个点时前端降采样显示。
- 移动端使用单列布局、历史折叠和交易表横向滚动。
- 补充 `renderResult()` 对运行成功响应和历史详情 `record.result` 的归一化规则。
- 补充 HTTP 422 `detail` 数组解析、`AbortError` 超时处理和 `running/loading` 状态职责。
- 明确点击“刷新历史”会清空当前详情且不自动加载最新记录。
- 说明 Playwright 仅作为本地验证工具，不进入第一期前端构建链。

## 2026-06-29 回测历史 CLI 查询

当前电脑：电脑A
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 在后端持久化能力完成后，补齐最小 CLI 查询闭环。
- 允许本地查看历史回测摘要和单条回测详情。

新增命令：

```powershell
python -m app.cli backtest list
python -m app.cli backtest list --limit 20 --offset 0
python -m app.cli backtest show <backtest_id>
```

代码变更：

- `app/cli.py` 新增 `backtest` 命令组。
- 新增 `backtest list`，读取 `BacktestRunStore.list(limit, offset)` 并输出 JSON 摘要列表。
- 新增 `backtest show <backtest_id>`，读取完整 `BacktestRunRecord` 并输出 JSON。
- 缺失回测 ID 时返回非零退出，并输出 `Backtest run not found: <backtest_id>`。
- `tests/test_backtest_run_cli.py` 补充 CLI 查询测试。

验证进度：

```text
python -m pytest tests/test_backtest_run_cli.py -q
6 passed, 1 warning

python -m pytest
62 passed, 2 warnings

python -m ruff check . --no-cache
All checks passed!

git diff --check
无空白错误
```

## 2026-06-29 回测结果持久化实现

当前电脑：电脑A
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 实现回测任务与结果的第一期本地 JSON 持久化。
- 让 API/CLI 策略运行返回 `backtest_id`。
- 新增历史回测列表和详情查询接口。

新增模块：

```text
app/backtest/runs.py
app/api/routes/backtests.py
tests/test_backtest_runs.py
tests/test_backtest_run_api.py
tests/test_backtest_run_cli.py
docs/superpowers/plans/2026-06-29-backtest-run-persistence-implementation.md
```

代码变更：

- 新增 `BacktestRunStore`，支持 `running`、`success`、`failed` 记录生命周期。
- 结果写入 `settings.paths.result_dir / "backtests"`。
- 写入采用 `.tmp` 文件加 `os.replace()` 原子替换。
- 时间戳统一保存为 UTC ISO 8601，并以 `+00:00` 结尾。
- `list(limit=100, offset=0)` 返回倒序摘要，并安全提取 `total_return`、`max_drawdown`。
- `POST /strategy/run` 成功响应新增 `backtest_id`。
- `POST /strategy/run` 业务失败返回字符串 `detail` 和顶层 `backtest_id`，同时保存 failed 记录。
- 非预期异常保存 `type`、`message`、`traceback`，API 返回 HTTP 500。
- 新增 `GET /backtests` 和 `GET /backtests/{backtest_id}`。
- CLI `strategy run` 成功输出新增 `backtest_id`，失败时写入 failed 记录后保持非零退出。

验证进度：

```text
python -m pytest tests/test_backtest_runs.py tests/test_backtest_run_api.py tests/test_backtest_run_cli.py tests/test_strategy_entrypoints.py -q
17 passed, 2 warnings

python -m pytest
58 passed, 2 warnings

python -m ruff check . --no-cache
All checks passed!

git diff --check
无空白错误
```

## 2026-06-29 回测结果持久化设计

当前电脑：电脑A
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 为回测历史记录、结果详情和后续前端展示设计第一期本地持久化方案。
- 保持同步执行和本地 JSON 文件存储，不引入数据库、异步队列或用户系统。
- 明确失败记录、原子写入、时间戳、摘要字段和 API/CLI 兼容性边界。
- 补充跨平台原子替换、异常兜底、结果序列化验证和列表扩展边界。

新增文档：

```text
docs/superpowers/specs/2026-06-29-backtest-run-persistence-design.md
```

核心约定：

- 每次策略运行生成唯一 `backtest_id`。
- 结果文件保存到 `settings.paths.result_dir / "backtests"`。
- 写入采用 `.tmp` 文件加 `os.replace()` 原子替换。
- 持久层统一保存 UTC ISO 8601 时间，并以 `+00:00` 结尾。
- `GET /backtests` 第一阶段不暴露分页参数，默认返回最近 100 条摘要；Store 预留 `offset=0`。
- 摘要指标从 `result["metrics"]["total_return"]` 和 `result["metrics"]["max_drawdown"]` 提取，缺失时为 `null`。
- 业务失败响应保持字符串 `detail`，并通过 `JSONResponse` 在顶层新增 `backtest_id`。
- 非预期异常和结果 JSON 序列化失败也会保存 `failed` 记录，记录 `traceback`，API 返回 HTTP 500。
- `GET /backtests/{backtest_id}` 在本地单用户模式下返回完整 `error.traceback`。
- 进程异常终止导致的 `running` 残留第一期只展示，不自动清理。

验证结果：

```text
git diff --check
无空白错误

文档检索
未发现 TBD、TODO、待定、Asia/Shanghai、+08:00 或嵌套 detail 旧格式残留
```

## 2026-06-29 回测引擎第一期

当前电脑：电脑A  
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 按设计文档第一阶段实施顺序，新增轻量日线回测引擎。
- 将账户、成交、净值和指标计算从信号型策略中剥离。
- 让 `ma5-cross` 从自算回测结果迁移为信号策略，由引擎统一执行。

新增模块：

```text
app/backtest/__init__.py
app/backtest/models.py
app/backtest/portfolio.py
app/backtest/engine.py
tests/test_backtest_portfolio.py
tests/test_backtest_engine.py
docs/superpowers/plans/2026-06-29-backtest-engine-implementation.md
```

核心约定：

- 第一阶段只支持日线、单资产、全仓买入、全仓卖出。
- 初始资金按 `1.0` 归一化。
- 信号策略只能看到当前交易日前的历史行情。
- 当前交易日使用 `open` 成交，使用 `close` 估值。
- 被忽略信号写入 `payload.ignored_signals`。
- 历史不足诊断写入 `payload.warnings`。

代码变更：

- 新增 `Signal`、`BacktestContext`、`IgnoredSignal`、`BacktestWarning`。
- 新增 `Portfolio`，统一维护现金、持仓、全仓买卖和被忽略信号。
- 新增 `BacktestEngine`，统一生成 `StrategyResult` 的 `trades`、`equity_curve`、`metrics` 和诊断 payload。
- 新增 `StrategyType`、`StrategySpec` 和 `SignalStrategy`。
- `get_strategy()` 改为返回策略元信息。
- `run_strategy()` 根据 `strategy_type` 分发到自定义策略或回测引擎。
- `ma5-cross` 改为信号型策略，只负责生成 `buy`、`sell`、`hold`。
- `.gitignore` 新增 `.obsidian/`，避免提交本地 Markdown 查看器配置。

验证重点：

- Portfolio 全仓买入、全仓卖出、重复信号忽略。
- 引擎不向策略暴露当日完整 bar，避免未来信息泄露。
- 引擎使用 `open` 成交、`close` 估值。
- 引擎输出 `payload.ignored_signals` 和 `payload.warnings`。
- `ma5-cross` 通过引擎完成上穿买入、下穿卖出。
- CLI/API 返回结构保持兼容。

验证结果：

```text
python -m pytest
44 passed, 1 warning

python -m ruff check .
All checks passed!
```

## 2026-06-29 MA5 上下穿策略

当前电脑：电脑A  
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 新增一个最小可用的均线策略：股价上穿 MA5 买入，下穿 MA5 卖出。
- 继续复用上一阶段已经标准化的 `equity_curve`、`trades`、`metrics` 回测结果结构。

策略名称：

```text
ma5-cross
```

交易规则：

- 使用收盘价计算 5 日简单移动平均线。
- 当上一交易日收盘价小于等于上一交易日 MA5，且当前交易日收盘价大于当前 MA5 时，全仓买入。
- 当上一交易日收盘价大于等于上一交易日 MA5，且当前交易日收盘价小于当前 MA5 时，全仓卖出。
- 初始资金按 1.0 归一化处理，方便净值曲线计算。

示例 CLI：

```powershell
python -m app.cli strategy run ma5-cross --asset stock:000001.SZ --start-date 20260101 --end-date 20260131
```

代码变更：

- `app/strategy/examples.py` 新增 `Ma5CrossStrategy`。
- `app/strategy/registry.py` 新增 `ma5-cross` 策略分发。
- `tests/test_moving_average_strategy.py` 新增策略行为测试，覆盖上穿买入、下穿卖出、交易记录、净值和指标。

验证结果：

```text
python -m pytest
35 passed, 1 warning

python -m ruff check .
All checks passed!
```

## 2026-06-25 回测结果标准化与电脑A Python 环境修复

当前电脑：电脑A  
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

环境处理：

- 发现旧 `.venv` 的 `pyvenv.cfg` 指向归档目录：

```text
D:\Desktop\quant-backtest-web-bootstrap-20260623\python310-link
```

- 直接用 `C:\Users\developer\AppData\Local\Programs\Python\Python310` 重建 `.venv` 时，Windows venv 启动器会把中文用户名路径解析为问号，导致启动失败。
- 在 `D:\Python310` 放置 Python 3.10.10，并用该路径重建项目虚拟环境：

```powershell
D:\Python310\python.exe -m venv --clear .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

本轮目标：

- 将策略运行结果从临时 `payload` 升级为统一回测结果结构。
- 保持 CLI 与 API 返回同一套 JSON 协议。

新增/调整结果字段：

- `payload`：保留策略自定义轻量元信息。
- `equity_curve`：标准净值曲线，包含 `trade_date`、`value`、`return_rate`。
- `trades`：标准交易记录，包含交易日期、标的、方向、价格、数量、金额。
- `metrics`：基础绩效指标，包含 `start_value`、`end_value`、`total_return`、`max_drawdown`。

代码变更：

- `app/strategy/base.py` 新增 `EquityPoint`、`TradeRecord`、`PerformanceMetrics`，并为 `StrategyResult` 增加 `to_dict()`。
- `app/strategy/examples.py` 改造 `BuyAndHoldStrategy`，输出标准净值曲线、买入记录和基础绩效指标。
- `app/cli.py` 改为通过 `StrategyResult.to_dict()` 输出策略运行结果。
- `app/api/routes/strategy.py` 改为通过 `StrategyResult.to_dict()` 返回结果，并将未知策略转换为 HTTP 400。
- `tests/test_strategy_entrypoints.py` 增加 CLI/API 标准回测结果断言，以及未知策略 API 400 测试。

验证结果：

```text
python -m pytest
34 passed, 1 warning

python -m ruff check .
All checks passed!
```

## 2026-06-23 策略 CLI/API 入口与示例策略

当前电脑：电脑A  
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 在策略运行壳之上，提供外部可调用的最小入口。
- 第一版只支持 `buy-and-hold` 示例策略，用于验证数据流，不做真实收益计算。

新增模块：

```text
app/strategy/examples.py
app/strategy/registry.py
app/api/routes/strategy.py
tests/test_strategy_entrypoints.py
```

新增能力：

- 新增 `BuyAndHoldStrategy` 示例策略。
- 新增 `get_strategy(name)` 策略名称分发。
- 新增 CLI：

```powershell
python -m app.cli strategy run buy-and-hold --asset stock:000001.SZ --start-date 20260101 --end-date 20260131
```

- 新增 API：

```text
POST /strategy/run
```

请求结构：

```json
{
  "strategy_name": "buy-and-hold",
  "scope": {
    "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
    "start_date": "20260101",
    "end_date": "20260131",
    "frequency": "daily",
    "adjust": "none"
  }
}
```

当前返回：

- `strategy_name`
- `scope`
- `payload.asset_count`
- `payload.first_close`
- `payload.last_close`

测试覆盖：

- CLI 可以运行 `buy-and-hold` 并返回 JSON。
- API 可以运行 `buy-and-hold` 并返回 JSON。
- CLI 测试会清理 `get_settings()` 缓存，避免测试进程复用默认 app 初始化时的本地配置。

验证结果：

```text
python -m pytest
33 passed, 1 warning

python -m ruff check .
All checks passed!
```

## 2026-06-23 策略运行壳 MVP

当前电脑：电脑A  
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮目标：

- 搭建未来策略系统的最小统一入口。
- 不实现真实回测、不做撮合、不计算收益，只验证策略运行必须绑定 `MarketScope`。

新增模块：

```text
app/strategy/__init__.py
app/strategy/base.py
app/strategy/runner.py
```

新增核心对象：

- `StrategyContext`：策略运行上下文，包含 `MarketScope` 和按资产 key 索引的历史行情。
- `StrategyResult`：策略运行结果，包含策略名、原始 scope 和通用 payload。
- `BaseStrategy`：策略抽象基类，约定策略必须实现 `run(context)`。
- `run_strategy(strategy, scope, history_service)`：统一策略运行入口。

当前约束：

- 策略运行必须显式提供 `start_date` 和 `end_date`。
- 当前 runner 只负责调用 `MarketHistoryService` 查询行情并把数据传给策略。
- 暂不做收益曲线、持仓、交易、调仓、手续费、滑点和风控。

新增测试：

```text
tests/test_strategy_runner.py
```

测试覆盖：

- `run_strategy` 会把 `MarketScope` 和多资产历史行情传入测试策略。
- `run_strategy` 会拒绝缺少显式时间范围的 scope。

验证结果：

```text
python -m pytest
31 passed, 1 warning

python -m ruff check .
All checks passed!
```

## 2026-06-23 电脑A同步记录

当前电脑：电脑A  
主机名：`LAPTOP-58T6KUHO`  
当前开发目录：

```text
D:\Desktop\quant-backtest-web
```

本轮操作：

- 将 GitHub 私有仓库 `JeffZ0930wtf/quant-backtest-web` 克隆到电脑A的新开发目录。
- 将原先占用 `D:\Desktop\quant-backtest-web` 的参考项目与环境联接归档到：

```text
D:\Desktop\quant-backtest-web-bootstrap-20260623
```

- 在新开发目录创建 `.venv` 并安装 `requirements-dev.txt`。
- 阅读并同步 `docs/development-log.md` 中电脑B的开发记录。
- 浏览后端项目结构，确认当前核心边界为 FastAPI API、CLI、Tushare Provider、Parquet Store、DuckDB 查询、MarketScope、多资产历史查询、数据可用性检查与 scope 自动补齐。
- 修复 `tests/test_config.py` 中写死电脑B绝对路径的问题，使配置测试使用临时项目根和临时 TOML，避免依赖某一台电脑的本地目录。
- 更新 `docs/development-setup.md`，明确后续电脑A开发目录为 `D:\Desktop\quant-backtest-web`。

验证结果：

```text
python -m pytest
29 passed, 1 warning

python -m ruff check .
All checks passed!
```

## 2026-06-22 21:35:03 +08:00 进展：数据可用性检查与 Scope 自动补齐

本轮新增了策略执行前需要的“数据范围可靠性”能力。

新增模块：

```text
app/data/availability.py
app/data/sync/scope_sync.py
```

新增能力：

- 输入 `MarketScope`，检查每个资产本地是否已有历史行情。
- 返回每个资产的：
  - 是否存在数据。
  - 本地最早日期。
  - 本地最晚日期。
  - 行数。
  - 是否覆盖请求区间。
- 可按 `MarketScope` 自动同步缺失数据。
- 自动同步支持：
  - `stock`
  - `index`
  - `sector`
- 可用性检查会参考交易日历，避免把非交易日起点误判为缺数据。

新增 API：

```text
POST /data/availability
POST /data/ensure-scope
```

新增 CLI：

```powershell
python -m app.cli data availability --asset stock:000001.SZ --asset index:000001.SH --start-date 20240101 --end-date 20240131
python -m app.cli data ensure-scope --asset stock:000001.SZ --asset index:000001.SH --start-date 20240101 --end-date 20240131
```

真实验证：

```text
stock:000001.SZ 20240101-20240131 covers_requested_range = true
index:000001.SH 20240101-20240131 covers_requested_range = true
ensure-scope 对已覆盖数据 synced = false
```

注意：`20240101` 是非交易日，数据从 `20240102` 开始。系统现在会借助交易日历判断这属于有效覆盖，而不是缺数据。

测试状态：

```text
python -m pytest
29 passed

python -m ruff check .
All checks passed
```

下一步建议：开始搭建策略运行壳 `StrategyContext / StrategyResult / run_strategy(strategy, scope)`，但仍先用测试策略验证端到端流程，不急着做复杂策略。

更新时间：2026-06-22 21:10:09 +08:00  
当前分支：`main`  
当前远端：`origin/main`  
当前最新提交：`cd2651c 支持统一历史行情查询`

## 项目目标

本项目是个人使用的 A 股量化回测网站，目标是支持真实市场数据本地化、个股/大盘/板块历史数据查询，以及未来对单个个股、板块、大盘、任意股票组合应用策略。所有策略都必须绑定可选择的时间范围，后续要支持从开市以来到当日、任意历史区间、不同数据频率与复权方式。

当前阶段先搭后端、数据底座和未来策略系统的统一输入协议，暂不做前端，也暂不做完整策略系统。

## 开发环境

开发目录：

```text
E:\quant-backtest-web
```

Python 环境：

```text
C:\Users\developer\miniconda3\envs\quant-backtest-web
Python 3.10.20
```

常用启动命令：

```powershell
conda activate C:\Users\developer\miniconda3\envs\quant-backtest-web
cd E:\quant-backtest-web
python -m uvicorn app.main:app --reload
```

常用检查命令：

```powershell
python -m pytest
python -m ruff check .
```

本地配置文件：

```text
.env
config/settings.toml
```

这两个文件只在本机存在，不提交到 Git。仓库只提交 `.env.example` 和 `config/settings.example.toml`。

## 已完成进度

### 1. 仓库同步与环境搭建

已从 GitHub 同步仓库到 `E:\quant-backtest-web`，并创建专用 conda 环境。依赖已安装并通过 `pip check`。

主要依赖包括：FastAPI、Uvicorn、Pydantic、Pandas、NumPy、DuckDB、PyArrow、Tushare、SQLAlchemy、Alembic、APScheduler、Loguru、HTTPX、Click、Pytest、Ruff、Mypy。

### 2. 后端项目骨架

已建立 FastAPI 后端基础结构：

```text
app/
  main.py
  cli.py
  core/
    config.py
    logging.py
  api/
    routes/
      data.py
```

已实现：

- `.env` + `config/settings.toml` 配置读取。
- Windows UTF-8 BOM 兼容。
- Loguru 日志初始化。
- `GET /health` 健康检查接口。
- `GET /data/status` 本地数据状态接口。

### 3. 本地数据底座 MVP

已建立数据层结构：

```text
app/data/
  providers/
    tushare_provider.py
  storage/
    parquet_store.py
    duckdb_market_data.py
  sync/
    market_data.py
```

当前数据流：

```text
Tushare -> Provider -> Sync Function -> Parquet -> DuckDB Query
```

已支持基础表：

- `trade_cal`：交易日历。
- `stock_basic`：股票基础信息。

真实同步结果：

```text
trade_cal: 2557 rows
stock_basic: 5528 rows
```

本地数据位置：

```text
data/stock/trade_cal/exchange=SSE/data.parquet
data/stock/basic/data.parquet
```

这些真实数据不提交到 Git。

### 4. 统一历史行情查询

已实现统一历史行情查询模型：

```text
asset_type + code + start_date + end_date
```

当前支持的 `asset_type`：

```text
stock   个股
index   大盘/指数
sector  板块/行业指数
```

已支持命令行：

```powershell
python -m app.cli data sync-stock-daily 000001.SZ --start-date 20240101 --end-date 20240131
python -m app.cli data sync-index-daily 000001.SH --start-date 20240101 --end-date 20240131
python -m app.cli data sync-sector-daily 801010.SI --start-date 20240101 --end-date 20240131

python -m app.cli data history stock 000001.SZ --start-date 20240101 --end-date 20240110
python -m app.cli data history index 000001.SH --start-date 20240101 --end-date 20240110
python -m app.cli data history sector 801010.SI --start-date 20240101 --end-date 20240110
```

已支持 API：

```text
GET /data/history/{asset_type}/{code}?start_date=YYYYMMDD&end_date=YYYYMMDD
```

真实验证结果：

```text
stock 000001.SZ: 2024-01 样本 22 rows，同步成功
index 000001.SH: 2024-01 样本 22 rows，同步成功
sector 801010.SI: 代码已接入 sw_daily，但当前 Tushare token 没有 sw_daily 权限
```

板块行情当前状态：代码层已支持申万行业日线接口 `sw_daily`，但当前 token 缺少该接口权限。命令行会给出简洁错误提示。

## 当前测试状态

截至本日志时间：

```text
python -m pytest
11 passed

python -m ruff check .
All checks passed
```

测试覆盖：

- 配置读取。
- 健康检查接口。
- 数据状态接口。
- 个股/指数/板块统一历史行情查询。
- Parquet 写入。
- DuckDB 查询。
- 字段白名单校验。
- Tushare token 未配置时的错误行为。

## Git 提交记录

```text
cd2651c 支持统一历史行情查询
724f1f2 补齐本地开发目录占位模板
5a5b545 搭建后端骨架和数据层 MVP
06ee3c1 初始化开发环境
```

## 仓库提交原则

提交到 Git：

- 应用源码。
- 测试。
- 文档。
- `.env.example`。
- `config/settings.example.toml`。
- 空目录占位 `.gitkeep`。

不提交到 Git：

- `.env`
- `config/settings.toml`
- Tushare token
- 本地 Parquet 数据
- DuckDB/SQLite 本地数据库
- 测试缓存
- Python `__pycache__`

当前 `.gitignore` 已保证根目录真实数据 `/data/*` 被忽略，但 `data/.gitkeep` 会保留目录结构；源码目录 `app/data/` 不会被误忽略。

## 当前开发流程

每一轮功能开发建议遵循：

1. 先明确数据模型或接口边界。
2. 先写后端能力，不急着做前端。
3. 每个功能都要有测试。
4. 本地真实数据只用于验证，不提交。
5. 验证通过后提交 Git。
6. 重要阶段更新开发日志。

标准检查流程：

```powershell
python -m pytest
python -m ruff check .
git status --short --ignored
```

## 下一步计划

用户提出的新要求：所有策略都需要在特定时间段内应用；从开市到当日，所有数据、所有日期时间段都要能任意选择。

因此下一步不要直接写具体策略，而是先搭建策略输入基础设施。

### 1. 市场范围与时间范围模型

建议新增：

```text
app/market/
  scope.py
```

核心模型：

```text
AssetRef
MarketScope
Frequency
AdjustMode
```

第一版建议支持：

```text
frequency = daily
adjust = none
start_date 可选
end_date 可选
```

约定：

- `start_date` 不填：使用本地已有最早日期。
- `end_date` 不填：使用本地已有最新日期。
- 后续再扩展 `weekly`、`monthly`、`minute`、前复权、后复权。

### 2. 多资产历史数据查询

当前接口是单资产：

```text
GET /data/history/{asset_type}/{code}
```

下一步建议新增多资产查询：

```text
POST /data/history/query
```

请求示例：

```json
{
  "assets": [
    {"asset_type": "stock", "code": "000001.SZ"},
    {"asset_type": "index", "code": "000001.SH"}
  ],
  "start_date": "20240101",
  "end_date": "20240131",
  "frequency": "daily",
  "adjust": "none"
}
```

这会成为未来策略系统的数据入口。

### 3. 策略暂时只放测试/示例

按照当前要求，下一步只搭建策略运行所需的输入结构，不做完整策略系统。

可以先在测试中放一个极简策略示例，例如 `Buy and Hold`。目的不是做收益分析，而是验证：

- 策略必须接收 `MarketScope`。
- 策略必须绑定时间范围。
- 策略可以接收单资产、多资产、指数、板块或组合。

## 重要限制与注意事项

1. 当前历史行情只支持日线。
2. 当前数据未做复权。
3. 板块行情依赖 Tushare `sw_daily` 权限，当前 token 暂无权限。
4. 还没有做批量全市场日线同步。
5. 还没有做复权因子、每日指标、停牌、涨跌停等回测必需数据。
6. 策略系统尚未开始正式实现。
7. 前端尚未开始。

## 推荐下一次开发任务

下一次开发从这里开始：

```text
实现 MarketScope / AssetRef / Frequency / AdjustMode
实现 POST /data/history/query
实现 CLI 多资产查询
增加测试中的最小策略输入示例
```

目标是让未来任何策略都统一写成：

```text
run_strategy(strategy, scope)
```

而不是为个股、大盘、板块、组合分别写不同入口。

