# B1 数据准备性能验证（2026-12-10）

本次保持策略、前端、执行引擎、费用和数据内容不变，只调整输入准备。存储方式仍为 Parquet 文件加 DuckDB 查询，没有数据库迁移。

## 修改范围

- 内置 warehouse / AMV reference provider 已完成规范化和日期窗口整理，不再对它们的结果重复执行同一处理。
- 只有真实内置回调的对象身份才能使用上述分支；自定义 provider 的校验、规范化、返回对象隔离和上下文深拷贝保持不变。
- 内置行情读取按每份 Parquet 的实际 schema 选择最终需要的列，不生成原本缺失的可选列。保留 volume 优先于 vol、raw_close、复权因子填充及末日锚点语义。
- daily_basic 不缩列，不下推开始日期，不改 warmup、筛选计算、指标、订单或成交规则。

## 输入和测量方法

源码基线为 `2ddff7efcc9759255cd94a4d152267bfa5925b4e`，其中已单独保留用户在线改成 `B1` 的显示名称。冻结输入共 11959 个文件、2336958377 字节。before 和 candidate 是独立普通文件副本，不通过链接引用生产数据；结果写各自 runtime，调度关闭。

测量目录：`/home/qbw-user/private/qbw-staging/amv-b1-20261210/`。

`scripts/operations/profile_backtest.py` 调用统一执行服务，计时从 `service.run` 开始到返回，包含输入准备、引擎运行和结果落库，不含解释器启动及模块导入。每次用独立新进程，同一服务器串行运行，不声称清空操作系统文件缓存或测得“冷启动”时间。正式时间和内存取 unprofiled 运行；profiled 运行仅解释阶段开销及验证最终 EngineData。

完整输入诊断覆盖 bars、series、features、selections 的值、索引、列顺序和 dtype，诊断哈希在正式耗时与峰值 RSS 读数之后计算。正式 unprofiled 运行不捕获或计算这些诊断对象。结果比较只排除 data_provenance 内因迁移改变的文件路径和 mtime；其余结果字段仍比较。

## 短区间基线

请求：B1 默认策略参数，全市场股票，2026-11-02 至 2026-12-01，不复权，初始资金 100 万；执行环境为既有 T+1、100 股整手、每笔固定 5 元加万 0.8。

| 测量 | 耗时（秒） | 进程峰值 RSS（MiB） |
| --- | ---: | ---: |
| before #1 | 243.221593 | 3317.5547 |
| before #2 | 243.590610 | 3309.5547 |
| before #3 | 242.114826 | 3281.6602 |
| before 中位数 | 243.221593 | 3309.5547 |
| candidate #1 | 213.091384 | 3136.3906 |
| candidate #2 | 213.890123 | 3119.0273 |
| candidate #3 | 215.737797 | 3128.8008 |
| candidate 中位数 | 213.890123 | 3128.8008 |

第一次来自 `before/runtime/b1-short-before.json`，后两次来自 `before/runtime/b1-smoke-none-before-repeats-2-3.json`。第一次样本的运行时代码、请求和计时区间不变，因此保留为正式样本。它的旧 `result_sha256` 等于新报告的 `raw_result_sha256`，三次均为 `5c77aca080d1cd30d6062c519fb9c7834b4857cb58b41372b1c984610537f37d`；输入哈希也一致。新格式的 canonical result 哈希为 `bf7bc3a42f13beb9b95a5a613fab2ecb8139796ad0e3450a6cb91b3b5d0ccb3f`。

候选报告为 `candidate/runtime/b1-smoke-none-candidate-repeats-1-3.json`。请求、input、facets 和 canonical result 哈希均与基线相等；每次都是 22 个净值点、8 笔成交。耗时中位数减少 **29.33 秒（12.1%）**，进程峰值 RSS 中位数减少 **180.75 MiB（5.5%）**。这是上述固定请求的实测结果，不外推为所有日期跨度的固定加速比例。

三组跨版本对照均已完成；正式部署状态以发布目录中的 `deployed.json` 和 `production-verification.json` 为准。

## 短区间阶段诊断

以下是各版本单次 profiled 运行的排他耗时，已扣除被单独计时的子阶段，不能将包含子阶段的原始 span 再加进来。正式加速结论仍使用上方三次 unprofiled 中位数。

| 阶段 | before（秒） | candidate（秒） |
| --- | ---: | ---: |
| DuckDB 行情及特征查询 | 68.99 | 64.28 |
| 行情规范化 | 39.33 | 25.09 |
| 日期规范化 | 29.02 | 28.28 |
| 日期窗口裁剪 | 13.47 | 9.00 |
| 日期窗口排序 | 13.95 | 14.28 |
| daily_basic 整理 | 18.93 | 19.48 |
| 特征与选股面板规范化 | 9.22 | 9.46 |
| screener 构建 | 9.73 | 10.08 |
| 仓库输入准备的其他开销 | 8.80 | 8.69 |
| 引擎初始化 | 7.89 | 8.49 |
| 逐日执行 | 2.47 | 2.26 |
| provider 上下文复制 | 1.11 | 1.03 |
| 执行流程其他开销 | 12.27 | 12.00 |
| 结果记录写入 | 1.58 | 1.58 |

行情规范化与窗口裁剪调用次数从 11126 次降到 5564 次。SQL 查询次数仍为 11126，本次没有批量改写查询；未修改的阶段仍可能有运行波动。完整阶段列表在两 lane 的 `runtime/b1-smoke-none-{before,candidate}-profile.json`。

短区间完整 EngineData 哈希一致：`a9b7212f095608a424ccdeded78732bd19daf87f437a19d52a701565697f8236`，覆盖 5562 份股票行情表及相应 series/features/selections。

## 全年前复权对照

`year-default-qfq` 覆盖 2025 年全年、默认策略参数、全市场股票、前复权，243 个净值点和 75 笔成交。before/candidate 请求、输入身份、策略与引擎设置、完整 EngineData 及结果哈希全部相等。

| 单次诊断运行 | 耗时（秒） | 峰值 RSS（MiB） |
| --- | ---: | ---: |
| before | 281.645471 | 4515.3867 |
| candidate | 253.421537 | 4165.0977 |

这两次是带阶段计时和完整输入诊断的单次运行，不代替短区间的三次正式测量。

- EngineData：`07718df138637f1c6693ff8b2a65f53136fd7c96463b5114f721f71bfa6a0e35`
- canonical result：`2655d640968ebb9e9793af4cdcd39a4c4c0e253a5a6016b5aba2179638b9f582`
- 原始报告：两 lane 的 `runtime/b1-year-default-qfq-{before,candidate}-profile.json`。

## 全年市值筛选对照

`year-mv-min-100-none` 覆盖 2025 年全年、不复权、`mv_min=100`、全市场股票，243 个净值点、56 笔成交。请求、输入身份、配置、完整 EngineData 和结果哈希全部相等。

| 单次诊断运行 | 耗时（秒） | 峰值 RSS（MiB） |
| --- | ---: | ---: |
| before | 265.853080 | 4445.0078 |
| candidate | 242.594876 | 4171.0117 |

- EngineData：`77af628975ae6b28fecd99f3ec4e524a5e401309aab75222079dd086c73adb01`
- canonical result：`03976af644038831d7440c6c0c9bef9a6561f0858b05977d2f6af2aea8bfb150`
- 原始报告：两 lane 的 `runtime/b1-year-mv-min-100-none-{before,candidate}-profile.json`。

三组 B1 案例合计 139 笔成交，此外四组 0AMV 案例的 173 笔成交及三组 AMV 图表亦精确对齐。AMV 新路径已在删除旧数据目录后复验，允许差异只限路径和修改时间。

## 独立的策略规则核对

用户补充的 B1 规则与现实现有差异见 [B1 规则核对记录](../architecture/b1-rule-audit-20261210.md)。这些业务差异、候选面板覆盖截止日和费用口径未混入性能修改，否则无法保持原回测结果不变。

## 集成验收与恢复材料

- 完整 Python 回归：**792 passed**；保留一项既有 Starlette/httpx 弃用提示。
- 接口与前端流程冒烟：**47 PASS，0 FAIL / BLOCKED / SKIP**。
- 前端 Node 检查：7 项通过；策略源码、前端文件、执行引擎均与基线一致。
- before/candidate 的 11959 份冻结输入全部按字节校验通过；candidate 的 19 份新路径输入也匹配原文件，旧路径 67 份文件已移除。
- AMV 归档完整演练：prepare / verify / finalize / restore / verify / finalize；67 份归档全部通过校验。
- 数据回滚演练：追加一个模拟 AMV 日期并更新参考 CSV 后，连续两次恢复旧布局，19 份最新输入保留，67 份历史文件可恢复，凭据占位文件未改动。

证据保存在 staging 的 `candidate/runtime/final-*.log`、`frozen-input-verification.json`、`amv-validation.verification.json`、`data-rollback-drill.json`，及 staging 根的 `benchmark-comparison.json`。源码包、源码切换与中断恢复演练、生产验证记录放在 `/home/qbw-user/private/backups/qbw/amv-b1-20261210/`。回滚入口见 [源码基线说明](source-baseline.md)。
