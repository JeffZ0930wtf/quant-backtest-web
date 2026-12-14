# qbw 文件分类、命名与源码基线实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. 沿用 Astra 负责关键判断、Luna 负责实施与验证的分工。

**Goal:** 整理服务器 qbw 的文件归属和命名，形成经过恢复演练的源码基线，保持现有功能与运行数据完整。

**Architecture:** 保留单体应用与当前对外接口。先保全原样恢复点，在隔离副本中完成归档清单、内部重命名和引用修正，再切换已验证的源码。运行目录与用户策略独立保护，不随应用源码回滚。

**Tech Stack:** Python 3.12、FastAPI、原生 JavaScript、Parquet、DuckDB；Windows 本地 Git，Linux 服务器 tar/SHA-256 发布快照。

**状态：** 用户已于 2026-12-07 批准实施。当前执行进度与验证证据记录在独立的迁移记录中；本文保留原定步骤和验收要求。

## Global Constraints

- 服务器为 `qbw-user@qbw.example.com`，应用根为 `/home/qbw-user/private/qbw`，`/home/qbw-user/qbw` 为兼容软链接。
- 本地源码管理位置为 `D:\Desktop\qbw`。本机有 Git，服务器未安装 Git，当前项目和已检查的历史归档均未发现 Git 历史。
- 当前解释器环境为 `/home/qbw-user/quant-venv`，服务监听 `8777`；本轮不更换依赖版本或 Python 环境。
- 工作日 18:30 的应用内调度会写行情、AMV 参考数据与信号结果。线上文件迁移只在相关任务与服务确认停止后进行。
- 本轮涉及文件分类、内部命名、路径引用、版本管理和相关说明，不改变数据换算、交易策略、撮合逻辑或 HTTP 契约。
- 不永久删除历史备份或用途未核实的文件；不凭文件名相近合并实现。
- `data/`、`results/`、`logs/`、`strategies/`、生产参考数据及真实配置不随应用源码恢复被覆盖。
- 本计划单独提交；导入原始源码的首次提交只能包含服务器原始源码白名单，不混入本地新增计划文件。

## 设计选择

采用“归档杂项 + 明确源码职责 + 保护现有运行路径”的方案。仅挪走备份不能解决内部命名混淆；一次性外置所有运行数据又需要修改多套硬编码路径。此次先完成有明确边界的整理，并用清单解释保留的兼容路径。

```text
/home/qbw-user/private/
├── qbw/
│   ├── app/                          应用源码
│   ├── scripts/
│   │   ├── operations/               启动、冒烟、日常维护入口
│   │   ├── ingestion/                同步、补数、仓库与索引维护
│   │   └── research/                 独立研究命令入口
│   ├── research/amv/                 已核实的研究代码和报告
│   ├── tests/
│   ├── docs/
│   │   ├── architecture/             当前结构与有效契约
│   │   ├── operations/               当前部署、维护与恢复说明
│   │   ├── plans/                    当前实施计划
│   │   └── history/                  历史日志、旧设计和研究记录
│   ├── config/                       模板可纳管，真实配置独立保护
│   ├── strategies/                   用户编辑的策略，独立快照
│   ├── amv_bt/data/                   本轮保留的生产参考数据路径
│   ├── data/                         行情运行数据
│   ├── results/                      运行结果
│   └── logs/                         运行日志
├── backups/qbw/
│   ├── historical/                   原有备份与确认可归档的历史产物
│   └── layout-20261207/               本次 before/after 快照与恢复清单
└── qbw-staging/layout-20261207/        验证与恢复演练工作区
```

`amv_bt` 中的旧凭据位置在本轮保持受保护；研究代码迁移前逐项检查其数据相对路径及脚本间调用。不能因应用代码没有导入研究模块，就认定研究脚本没有独立使用价值。

## 命名与归属规则

- 一个文件描述一个明确职责；Python 使用 `snake_case`，不用 `new`、`final`、`copy` 或数字尾缀代替用途。
- 不要求所有目录内的文件名全局唯一：保留 Python 的 `__init__.py`、测试配置等约定；通过模块路径与职责避免歧义。
- 重命名移动原实现，并更新导入、测试补丁路径、命令引用和文档；不复制第二份实现。
- 只有确认存在外部调用者时保留薄兼容入口，并记录调用者及退场条件。
- 同内容文件用 SHA-256 识别；业务职责不同的同名文件分别澄清命名。回滚快照属于必要版本副本，移出活动源码树保存。
- 历史实验的版本名可以保留在归档区，归档索引注明用途、原路径、日期和对应版本。

首批确定的内部重命名：

| 原路径（相对 qbw） | 目标路径 | 稳定接口/职责 |
|---|---|---|
| `app/api/routes/backtest.py` | `app/api/routes/backtest_execution.py` | 保留 `/backtest/run` |
| 同文件中的策略 CRUD | `app/api/routes/strategy_library.py` | 保留 `/strategies`；只移动处理代码 |
| `app/api/routes/backtests.py` | `app/api/routes/run_history.py` | 保留 `/backtests` |
| `app/api/routes/screen.py` | `app/api/routes/expression_screening.py` | 保留 `/screen/*` |
| `app/api/routes/screener.py` | `app/api/routes/factor_screening.py` | 保留 `/screener/*`、`/factors/*` |
| `app/api/routes/strategy.py` | `app/api/routes/legacy_strategy_api.py` | 保留 `/strategy/*`，明确兼容职责 |
| `app/portfolio_strategies/` | `app/portfolio_rules/` | 声明式组合规则 |
| `app/portfolio_backtest/` | `app/portfolio_engine/` | 组合执行与账户 |
| `app/api/routes/portfolio_strategies.py` | `app/api/routes/portfolio_rule_api.py` | 原组合规则 HTTP 路径不变 |
| `app/api/routes/portfolio_backtest.py` | `app/api/routes/portfolio_execution_api.py` | 原组合执行 HTTP 路径不变 |

## Task 1：生成逐文件清单并建立原样恢复点

**Files:** 服务器源文件、脚本、文档、测试、配置模板；新增服务器备份目录下的 `before/`、`file-inventory.json`、`protected-paths.json`、`runtime-context.json`、`SHA256SUMS`。

- [ ] 分类每个文件为应用源码、用户策略、研究源码、运行数据、运行配置、历史快照或临时产物；记录原路径、大小、权限、软链接目标和必要校验值。
- [ ] 检查当前启动入口、解释器、工作目录、监听参数、配置加载方式，以及 `restart.sh`、`repair_and_rerun.sh` 的调用关系。只记录环境变量名和非秘密参数，不输出凭据。
- [ ] 源码按白名单制作原样快照；真实配置和用户策略各自做受限的独立备份。数据保持原位，不为整理无条件再复制整个行情仓库。
- [ ] 检查前后文件清单，避免采集期间源码被其他操作改变；若发生变化，重新采集受影响文件后才标记恢复点。
- [ ] 检查压缩包可列出、能在隔离目录解包、源码校验值一致。已有 `qbw_20261201.tgz` 仅作为历史版本，不能替代本次原样恢复点。

**Acceptance:** 每个待移动文件都有分类；原样源码和运行依赖的恢复边界可解释；没有将历史包标成当前版本。

## Task 2：导入本地 Git，建立两个不同的基线概念

**Files:** `D:\Desktop\qbw` 内的源码白名单、`.gitignore`，本次备份目录的 `source-origin.json`。

- [ ] 将原样源码白名单复制到本地，核对服务端与本地 SHA-256；本地文件与服务器不一致时停止后续整理。
- [ ] 初始提交只纳入服务器原始源码；标记 `baseline/pre-layout-2026-12-07`，含义为原样恢复点，不代表测试已通过。
- [ ] 纳管应用、有效脚本、测试、研究源码、配置模板和文档；排除行情、结果、日志、缓存、虚拟环境、备份包、实际配置和用户可变策略。
- [ ] 显式排除 `config/secrets.json`、`.env`、`amv_bt/.ts_token`，检查待提交文件中是否存在硬编码凭据；不将发现的秘密输出到日志。
- [ ] 在后续整理提交中加入本文档和新的忽略规则。全部验收后再创建 `baseline/organized-2026-12-07`。

**Acceptance:** 原样来源、整理差异和验证结果可追溯；Git 不连接外部远程；用户策略不会被应用版本切换覆盖。

## Task 3：整理归档材料、研究文件与文档

**Files:** 根目录 `_bak*`、`_upload_tmp*`、四个 `etf_*.json`、异常命名文件，`amv_bt/` 中研究文件，`README.md`、`CONTRACT.md`、`docs/`。

- [ ] 对备份逐项登记原用途和恢复引用，再移入 `backups/qbw/historical/`；保存原版本身份，不混合不同时间的内容。
- [ ] 临时材料与根目录结果文件检查应用、研究脚本及外部调用引用；确认用途后命名归档。无法确认的文件登记为未完成项，不自动删除或宣称已整理完成。
- [ ] 核对研究脚本的输入文件、输出位置及互相调用。确认独立后迁入 `research/amv/`，同步调整相对路径并保留研究可运行性。
- [ ] 将现行接口/数据约定集中到 `docs/architecture/contracts.md`，有效部署与恢复说明集中到 `docs/operations/`；旧 Windows 环境及历史研究记录迁入 `docs/history/`，标明历史性质。
- [ ] README 保留项目入口、当前目录索引和有效文档链接；原 `CONTRACT.md` 如仍被工具或人员依赖，仅保留指向现行契约的短说明，不再复制契约全文。
- [ ] 生成 `migration-map.json`：每项包含旧路径、新路径、动作、用途、调用方、校验值及逆向恢复动作。服务器文件迁移延后到维护窗口执行。

**Acceptance:** 根目录不再散落备份和上传产物；活动说明只有一份权威内容；每个归档文件和生产参考文件都能查到归属。

## Task 4：内部重命名与脚本分组

**Files:** 上述命名表各项、`app/main.py`、相关导入和测试、`scripts/`、`app/signals/scheduler.py`、已核实的外部启动脚本。

- [ ] 按命名表移动实现并更新 Python 导入、测试 monkeypatch 字符串和文档；保留 HTTP 路径和 JSON 契约。
- [ ] 将启动和检查脚本放入 `scripts/operations/`，同步/补数/仓库索引脚本放入 `scripts/ingestion/`，研究执行命令放入 `scripts/research/`。
- [ ] 修正脚本从 `parents[1]` 推导项目根的逻辑，使用一致的项目根定位方法；脚本从项目根和其他工作目录启动都应指向同一应用与数据目录。
- [ ] 同步修改调度器内 `scripts/daily_update.py` 引用与受控启动脚本。确有外部旧调用时只保留委托新入口的薄包装，并列入兼容清单，不保留双份业务代码。
- [ ] 原生前端、数据层与执行器仅更新必要引用；本轮不混入服务去重、前端模块化或数据格式变更。

**Acceptance:** 内部名字能区分执行、历史、表达式筛选、因子筛选和组合规则；旧 HTTP 消费者正常；不存在新旧两份完整实现。

## Task 5：隔离验证与恢复演练

**Files:** `/home/qbw-user/private/qbw-staging/layout-20261207/` 的 before/after 验证副本及 `verification.json`。

- [ ] 在原样副本先运行现有测试，记录基线失败与跳过项。验证配置使用隔离结果、临时和用户策略目录，禁用调度，不携带线上凭据，不写生产数据。
- [ ] 在整理版运行同样检查，并补充必要的脚本路径定位、路由保持和恢复保护范围测试；已有测试只因导入名变化而做相应调整。
- [ ] 验证命令使用现有 `/home/qbw-user/quant-venv/bin/python -m pytest -q tests -p no:cacheprovider`；先检查测试配置确实指向隔离目录，再运行。测试环境与生产环境相同，不重新安装依赖。
- [ ] 在独立端口启动整理版，禁用调度并隔离写目录；检查 health、六个工作区、策略列表、历史记录、行情读取和新旧接口。
- [ ] 从 after 快照恢复 before，按清单校验源码；放置代表“迁移后新增”的结果和用户策略，确认回滚不覆盖它们。
- [ ] 复核 Git diff 和文件迁移映射，记录哪些检查通过、失败或跳过；不把既有失败隐藏成整理成功。

**Acceptance:** 无新增回归；路径与接口检查通过；隔离恢复演练通过；每个保留兼容项都有明确原因。

## Task 6：维护窗口切换与整理后基线

**Files:** 服务器受管理源码、归档目标、`backups/qbw/layout-20261207/after/`、`restore.md`、`release.json`、`SHA256SUMS`。

- [ ] 选择避开 18:30 日更的窗口；确认当前没有回测、筛选或更新任务；暂停调度、停止服务及其更新子进程，并确认退出。
- [ ] 重新核对线上源码与 T0 清单，若其他操作已修改源码，先重新建立恢复点和评估差异。
- [ ] 按迁移映射归档历史材料、替换受管理源码、更新明确登记的启动入口；保持受保护运行路径和权限。
- [ ] 使用原解释器和配置以 `8777` 启动，检查 health、关键页面和数据读取，确认只有一个服务与调度实例。
- [ ] 失败时停止新进程，按逆向映射恢复原样源码与外部入口，核对后按原方式启动；不回退行情、结果和用户策略。
- [ ] 成功后恢复调度，记录整理后 Git 提交与标签，制作对应源码包和恢复说明。发布包只包含应用受管理文件。

**Acceptance:** 服务器部署与 `baseline/organized-2026-12-07` 一致；备份与恢复步骤可定位、可校验；运行数据和用户策略未丢失。

## 最终交付

1. 清晰的活动目录与文件命名。
2. 完整的旧路径到新路径迁移清单、保护清单和兼容入口清单。
3. 本地私有 Git 原样恢复点与整理后基线。
4. 服务器 before/after 源码快照、校验值和逐步恢复说明。
5. 验证与恢复演练结果，以及明确列出的既有问题或例外。

## 计划自检

- 文件移动、命名、历史归档和基线均有对应任务与验收项。
- 没有将线上可变数据或用户策略混入源码回滚。
- 没有要求删除旧接口、合并不同筛选语义或改交易策略。
- 原样备份早于首次文件变更；整理后标签晚于验证与恢复演练。
- 每一项实际执行结果必须附校验或验证证据，不以计划文字代替完成记录。
