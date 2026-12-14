# AMV 数据归并与 B1 性能优化实施计划

本文保留实施前计划与检查清单，不作为实时完成状态。实测结果与验收证据见 [B1 性能验证](../operations/b1-performance-20261210.md)、[AMV 迁移说明](../operations/amv-data-layout.md)；最终生产状态见发布目录中的验证记录。

> **For agentic workers:** 按已授权的 Astra–Luna 分工逐项执行；执行阶段使用 subagent-driven-development 或 executing-plans 的适用检查项，不重新选择协作方式，不递归分派。步骤以复选框跟踪。

**Goal:** 归档 `amv_bt` 遗留产物，将活动 AMV 输入纳入统一数据目录，并以实测改善 B1 读取和内存开销，保持前端和回测数值结果不变。

**Architecture:** 保持 Parquet＋DuckDB 查询和 `DataRequirements → InputProviderRegistry → EngineData` 边界。活动 AMV 数组及其配对日期表原字节迁移，参考 CSV 保留独立兼容来源。先在冻结输入上记录各阶段基线，再只优化已识别的开销。

**Tech Stack:** Python、pandas、NumPy、DuckDB、Parquet、pytest；不增加数据库服务或必需运行时依赖。

## 全局约束

- 分支 `codex/amv-data-b1-performance-20261210`，基线 `2ddff7efcc9759255cd94a4d152267bfa5925b4e`。它在 `4aa6d5c` / `release20261209h` 上仅原字节同步用户在线修改的 B1 `LABEL`（从“B1 闸门 v5”改为“B1”），不含业务变化；前后基准均使用该标签版本。
- 不改变 `strategies/0AMV_multidx.py`、`strategies/b1-gate-v5.py` 的决策、参数、默认来源、指标、时序、随机种子、账户或成交语义。
- 不改前端、API 响应形状、历史结果、源码快照和现有重跑权限规则；不引入数据库迁移。
- root 管理生产、分支、冻结数据、部署、回滚和集成。worker 只能在 root 指定的新 staging 测量，不在生产或旧 candidate 跑基准。
- 新 staging 为 `/home/qbw-user/private/qbw-staging/amv-b1-20261210/{before,candidate}/qbw`，各自的 `runtime` 位于对应 `qbw` 的同级目录；各自使用独立数据和结果目录，不能经环境变量或相对路径误读生产。
- worker 共享代码库，不回退他人编辑；修改范围交叉时先交给 root 协调。
- 本计划只给实施边界和验收条件，不预先声称瓶颈占比或加速倍数。

## 已核实的行为与设计决定

### AMV 输入和历史语义

两活动策略已经声明 `price_source="warehouse"`。本次不再替换它们的价格来源。`amv_partial.npy` 和 `calendar.json` 是共同使用的 AMV 序列及其一一配对的观测日期；日期表不是通用交易日历，不可换成 SSE 日历，序列不可借迁移重算。

目标布局以有效 `settings.paths.data_dir` 为根：

| 内容 | 目标 | 用途 |
| --- | --- | --- |
| `amv_partial.npy`、`calendar.json` | `series/amv/` | 活动维护、回测准备和 `/amv/series` 共用 |
| 显式 AMV provider 和 `build_warehouse.py` fallback 所需原始参考 CSV | `reference/amv/` | 保留原值的兼容输入；不是当前策略默认价格来源 |
| 研究中间态、输出及旧备份 | 项目外 `/home/qbw-user/private/backups/qbw/historical/amv-data-20261210/` | 只读归档，按类别保留原相对路径；运行时不依赖它 |

有效 data root 的相对路径按 `settings.project_root` 解析。两个 data 子目录受现有源码发布保护，不随源码回滚覆盖。迁移先复制、验哈希、记录清单，再由 root 在切换与回滚演练后处理旧源；不在首步直接移动唯一副本。

`amv_reference` 必须继续读原 CSV。不得映射为 warehouse，不得在缺文件时偷偷用 warehouse 补齐。活动 AMV 序列不再隐式寻找嵌套/同级 `amv_bt`；新目录缺失时给出可诊断错误。显式 legacy 路径支持可以保留，但不得覆盖活动序列的有效 data root。

现有 `ReplayService` 使用当前源码生成 derived 重跑，`exact_available=False`，并要求 `allow_data_change`（`app/backtest/replay.py:123-158,407-440`）。本次保持这个边界，不把历史快照迁改为新路径，不伪造旧输入身份，也不新增“精确重放”承诺。新记录如实记录新路径；路径、mtime、含路径的总输入哈希可能变化，但文件内容哈希和计算值必须相同。

### 性能语义

当前准备过程共享一个 DuckDB 连接，但逐股执行 SQL；日线和 daily_basic 只传结束日期，开始区间及 warmup 在 pandas 裁剪。还有 provider 上下文复制、归一化、哈希、筛选面板合并和引擎 Python 行字典构造。它们是待测候选开销，不是已证实的耗时排序。

引擎计算阶段使用内存数据。优化不得把数据库访问塞进逐日循环，也不得靠减少资产、年份、特征、warmup 或校验掩盖开销。开始日期下推必须保持每资产 warmup、复权因子填充和截至结束日的复权锚点、ST 起止区间、特征与选股点时语义；无法证明一致时本轮保留原读取范围。

`docs/architecture/execution-policy.md:137-140` 保证 provider 输入隔离、`register(kind,name,provider)` 接口和连接复用。`MappingProxyType` 不能防止 DataFrame 内部修改。可以减少内置 provider 不需要的复制或使用私有实现优化，但自定义 provider 的隔离、返回对象的隔离和现有 SDK 不得弱化。

## 分工与共享接口

| 责任人 | 独占文件/责任 |
| --- | --- |
| AMV/归档 Luna | `app/core/paths.py`、`app/market/amv_data.py`、`app/api/routes/amv.py`、`app/data/maintenance_adapters.py`、`scripts/ingestion/`、新 `scripts/operations/archive_amv_data.py`；AMV、维护、归档相关测试；`docs/architecture/layout.md`、`docs/operations/deployment.md` 的本轮说明 |
| 性能 Luna | `app/market/strategy_inputs.py`、`app/market/input_providers/registry.py`、`app/market/input_providers/builtin.py`、`app/data/storage/duckdb_market_data.py`、新 `scripts/operations/profile_backtest.py`；`tests/test_strategy_inputs.py`、`tests/test_input_provider_registry.py`、新增性能/一致性测试；`app/backtest/engine.py` 仅在基线证明值得时修改 |
| root | 冻结输入、基线与 candidate 运行、其他集成测试适配、发布及回滚；核实凭据来源与归档后可用性；结果报告与合并 |
| Astra | 本计划、关键语义判断和必要验收；不承担大段实施 |

AMV 工提供纯路径 helper `amv_series_dir(data_dir: str | Path) -> Path` 和 `amv_reference_data_dir(data_dir: str | Path) -> Path`，分别返回 `series/amv`、`reference/amv`。传入 data root 必须已按有效 settings 解析，helper 不导入 Settings 形成循环依赖。现有 `amv_bt_root()` 若仍被凭据兼容消费可保留，不再承担活动行情目录选择。

性能工独自修改 `_prepare_series`、`_prepare_amv_reference` 及 builtin 调用，使其使用上述 helper 和 `context.settings` 的有效 data root。AMV 工通过 root 传达接口，不直接编辑 `strategy_inputs.py`。图表路由使用 `request.app.state.settings` 选择同一活动路径；缓存身份至少区分实际文件路径和两文件版本，避免多 app/自定义 data root 串用数据。

## Task 1：冻结输入与可比较的基准

**Owner:** root＋性能 Luna。**Files:** `scripts/operations/profile_backtest.py`、`tests/test_b1_performance_harness.py`。

- [ ] root 固定 before/candidate 输入文件、策略源码、参数、有效 universe、日期、复权及执行环境；记录文件数量/大小/哈希清单和软件版本，禁止同期更新输入。
- [ ] harness 接收 `--request <json>`、`--output <json>`；复用现有 `prepare_run_settings`、`prepare_engine_data` 和 `BacktestEngine.run`，仅向指定输出位置写基准工件，不创建生产任务或历史。
- [ ] 分别记录解析设置、行情读取、标准化与裁剪、series/features/selection、筛选面板、引擎初始化、逐日循环、结果构建/序列化时间及总时间；嵌套计时标明 inclusive/exclusive，不把嵌套时间重复相加。可在 harness 内包装现有函数，无需增加公开 API 或响应字段。
- [ ] 记录最大 RSS、输入行数/资产数/日期区间，以及稳定的 EngineData 和结果比较摘要；Python tracemalloc 若使用只能作为补充，不当作 NumPy/DuckDB 的进程总内存。
- [ ] 使用相同 harness、同机器、独立新进程串行运行。至少一个短区间验证运行链，再测一个有实际成交的代表性全市场 B1 区间；默认参数与必要的 ST/市值筛选参数均覆盖。正式前后重复测量至少 3 次，列出各次和中位数，不将第一次运行宣称为已清空系统缓存的冷读。
- [ ] 基准日志和数值工件写 staging 自己的 runtime。harness 测试验证计时结构、非负时长、请求保持一致和产物不写生产；不写机器速度阈值断言。

建议调用（在 root 确认的数据隔离环境中）：

```text
python scripts/operations/profile_backtest.py --request <runtime/request-b1.json> --output <runtime/b1-before-1.json>
python -m pytest -q tests/test_b1_performance_harness.py
```

## Task 2：AMV 数据归并与可恢复归档

**Owner:** AMV/归档 Luna；共享 provider 接线由性能 Luna 完成。

- [ ] 先补路径行为测试：有效自定义 data root 优先；活动两个文件缺失/长度不匹配时报错；旧参考 CSV 与 warehouse 故意使用不同价格时，两个来源仍各读各值。
- [ ] 路径 helper、序列 reader、维护写入及 outputs 清单统一新路径。读取日期排序、正值过滤、均线/百分比等既有计算保持原样；不更改 AMV 递推或拼接算法。
- [ ] `/amv/series` 读取有效 app settings；保持响应和日期校验。用两份不同 data root、相同 mtime 的 fixture 验证缓存不串数据，并验证 calendar 更新也会使配对缓存失效。
- [ ] 归档工具采用显式源/数据根/项目外归档根，默认 dry-run，显式 `--apply` 才写入。清单列相对路径、类别、目标、大小和 SHA256；核心两文件只做按字节复制，参考 CSV 依据 provider/ingestion 的实际文件集合分类，其余归档。源/目标冲突时同哈希幂等、不同哈希拒绝覆盖。
- [ ] 工具不得自动删除唯一源文件，不跟随越界符号链接；确认实际绝对路径位于指定根后才执行文件操作。凭据 `.ts_token`、含真实凭据的 `ts_probe.py` 不进入普通归档、日志或 Git；root 只核实凭据可用性及来源，不输出值。
- [ ] ingestion 统一读取 `reference/amv`；仍是原 CSV 语义。移除自动探测活动 `amv_bt/data` 的依赖，保留必要的显式 legacy 入口，不在本轮重建或覆盖 warehouse 行情。
- [ ] 在 staging 执行 dry-run 和 copy，校验所有输入文件 SHA256、数组/日期序列及 `/amv/series` 响应相同；用既有活动 0AMV 请求比较订单、成交、净值和指标。

验证至少包括：

```text
python -m pytest -q tests/test_amv_latest_data.py tests/test_amv_api.py tests/test_data_maintenance.py tests/test_data_maintenance_review.py tests/test_scheduler_task_handoff.py tests/test_asset_metadata_scripts.py tests/test_archive_amv_data.py
```

数据依赖测试在 root 配好的隔离 fixture/staging 中执行，不把缺少本地运行数据混作功能失败，也不跳过真实迁移验收。

## Task 3：根据基线减少 B1 读取与内存成本

**Owner:** 性能 Luna。**Dependencies:** Task 1 基线；AMV helper 的接口可先按约定接线。

- [ ] 给出本机/线上 staging 实测占比，只选择可解释的主要开销，向 root 报告候选修改和预期作用阶段。
- [ ] 读取优化优先避免读取随后丢弃的列、重复 schema/SQL 开销及重复归一化；批量读取必须保持逐资产日期顺序、缺失/可选字段、复权、来源身份、排除记录和失败语义。daily_basic 暴露字段不因当前 B1 未使用而任意缩减。
- [ ] 内存优化优先去掉内置 provider 未用输入的复制、重复转换或重复面板构建；不能全局禁用隔离，也不能通过修改 source DataFrame 影响后续 provider。若延迟构造 screener，首次查询值与后续查询的 detached 返回行为必须相同。
- [ ] 加入真实语义回归：跨开始日 warmup、不同上市起点、缺失日期、缺失复权因子和锚点、异构可选列、ST 区间边界、B1 预存与现场计算两条路径、自定义 provider 修改入参而不污染后续输入。
- [ ] 引擎仅在初始化/历史窗口访问被证实是主要成本时做局部优化；不得改回调顺序、可见时点、深拷贝隔离、订单生命周期、撮合或账户算法。策略源码不动。
- [ ] 每个候选优化后比较完整准备数据和结果，保留可重复收益的改动。不得为获得更好数字修改基准请求或吞掉校验异常；收益不确定的改动不合入。

验证至少包括：

```text
python -m pytest -q tests/test_strategy_inputs.py tests/test_input_provider_registry.py tests/test_migrated_b1_gate.py tests/test_migrated_amv_portfolio.py
python -m pytest -q tests/test_single_engine_contract.py tests/test_single_engine_time.py tests/test_single_engine_integration.py tests/test_backtest_async_replay.py
```

若改 `engine.py`，运行全部 `tests/test_single_engine_*.py` 对应文件及订单/成本相关回归；由 root 批量展开文件列表，避免 shell 通配符差异。

## Task 4：集成验收与发布门槛

**Owner:** root；Astra 按证据复核。

- [ ] 数据：核心两个文件字节哈希完全相同；参考 CSV 原值不变；新读写端实际落在同一有效 data root；项目外归档不被 runtime 导入或读取。
- [ ] 输入：相同资产和日期范围上逐 DataFrame/Series 比较值、日期索引、列顺序及 dtype；相同内容身份哈希和排除集合。存储位置/mtime 及包含它们的 provenance 总 hash 单独列为允许差异，不能整块忽略 provenance。
- [ ] 结果：订单、成交、持仓、账户快照、净值、收益/风险指标、交易分析及警告保持一致；只剔除运行 ID、时间戳、计时及已说明的路径身份差异。默认要求精确一致，不以宽松浮点容差掩盖算法变化。
- [ ] 性能：提供同请求至少 3 次前后时间、各阶段中位数与最大 RSS，候选在目标瓶颈有可重复改进且总时间/内存无未解释回退。基线占比不同则调整修改选择，不设未经测量的倍数承诺。
- [ ] 历史：老结果仍能展示；现有 derived 重跑仍要求数据/源码漂移权限；显式 reference 继续读原 CSV；无 warehouse 静默替换；现有 API 和前端冒烟通过。
- [ ] 发布前运行适用全套测试并保存命令和退出码；root 检查 `git diff` 范围、策略及前端无业务改动、数据库未动。
- [ ] 切换前验证新目录完整、停住维护/运行任务、保存旧目录映射和发布恢复点。先确保旧源码回滚仍可读旧 AMV 路径，再归档或清理旧运行副本；若回滚后发生过 AMV 追加，按清单恢复当前配对两文件，不能让旧代码读过期副本。部署记录分别说明代码回滚与数据路径恢复。
- [ ] 最终报告给出实际归档位置、统一输入位置、结果一致性证据和真实测得收益；无测量支撑的优化不列作已达成。
