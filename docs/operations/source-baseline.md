# 源码基线与恢复

## 分阶段检查点

本地私有 Git 仓库位于 `D:\Desktop\qbw`，不配置外部远程。

- `baseline/pre-layout-2026-12-07`：服务器源码安全导出的原样恢复点，导入提交为 `fcf89ae`。354 个导出文件已逐项核对 SHA-256；原样副本的有效验证结果为 413 项测试通过、47 项 HTTP 冒烟检查通过。
- `baseline/organized-2026-12-07`：只在整理、集成验证和恢复演练完成后创建，表示实际部署的整理版本。
- `baseline/pre-consolidation-2026-12-07`：2026-12-07 系统整合之前已部署的目录整理基线，提交 `0a581f3`；仅供该历史版本恢复。
- `baseline/pre-single-engine-2026-12-08`：单引擎迁移指定的源码回滚点，指向提交 `4f173b4`。
- `release/system-consolidation-2026-12-07`：2026-12-07 系统整合历史发布记录。具体提交、文件清单和验证结果以该轮 `release.json` 为准。

原始导出排除了包含真实凭据的 `amv_bt/ts_probe.py`。该文件原件保存在服务器受限快照中，未复制进本地 Git；其他导出文件与服务端采集清单一致。真实配置、用户策略和外部启动脚本另有独立备份。

## 服务器材料

历史目录整理材料保存于 `/home/qbw-user/private/backups/qbw/layout-20261207/`。`before/` 保存原样源码和采集清单；`after/` 保存经验证的整理源码；运行配置与用户策略使用独立受限快照。每个包附校验值、来源版本与验证记录。

源码包、文件迁移映射和恢复说明必须配套保留。历史归档位于 `../historical/`，不与当前源码混放。

## 恢复原则

1. 确认需要恢复的版本及包校验值，先查看对应迁移映射和验证记录。
2. 在维护窗口停止应用与相关更新任务，确认进程退出。
3. 只处理清单内的应用源码与受控脚本：撤回新路径、恢复旧路径；需要时恢复对应的外部启动入口。
4. 不覆盖 `data/`、`results/`、生产参考数据、真实配置和用户策略。2026-12-08 单引擎迁移只管理下文列出的四条精确策略源码路径；`strategies/.qbw/`、未知策略、快照及其他策略文件始终保持受保护。
5. 校验源码后按原解释器、配置和端口启动，检查 `/health`、关键页面及调度状态。

每次发布的可执行恢复工具、路径映射和实际演练结果都随该版本材料保存。必须先在 staging 演练，验证发布期间新增的结果和用户策略不会被源码恢复覆盖，再认定版本可回滚。

## 2026-12-08 单引擎发布材料与恢复

本节规定单引擎版本的发布材料、源码边界和恢复流程。

- 备份目录：`/home/qbw-user/private/backups/qbw/single-engine-20261208/`。
- 发布时使用的外置工具：`/home/qbw-user/private/backups/qbw/single-engine-20261208/tools/source_release.py`。工具随发布材料保存在应用目录之外。
- before 清单与包：`before/managed-manifest.json`、`before/managed-source.tgz`，共 424 个文件（原 421 个应用源码文件和 3 个原始用户策略）。该包与清单已按捕获时生产字节和模式核对；清单 SHA-256 为 `eeb6abd7facf8573a320e3ff055253cb0a4dbb6f70abbad5587821246de7f63a`，包 SHA-256 为 `1c1e67d92f969cda315745c95d7ade3428986d9cd15efecffca4af7e739a28e4`。保持这两个文件不变。
- after 发布清单与包使用 `after/manifest.json`、`after/source.tgz`。实际部署版本与验收证据以该发布目录的 `release.json` 和 `verification.json` 为准；清单、包校验及所需验收材料不齐备时不得执行 `switch`。

单引擎源码切换允许的策略路径仅是以下四条的并集：`strategies/amv_v5_portfolio_a27767.py`、`strategies/b1_hold.py`、`strategies/my_strategy.py`、`strategies/b1-gate-v5.py`。before 清单包含原有三个，after 清单包含 AMV 与 gate 两个；清单之外的未知策略、嵌套文件、`strategies/.qbw/`、配置、数据、结果及快照不进入源码发布包。工具先校验当前受管源码哈希；人工改动的源码会拒绝切换，不能被发布包静默覆盖。

源码恢复只切换清单内源码，不撤销此前发生的数据更新，也不删除新版本运行后生成的结果、行情、用户快照或配置。工作日北京时间 18:30 的目标作业仅更新数据；信号计算暂停。

发布完成后，正常 **after → before 回滚**使用外置 helper、before managed 包和一个全新的 journal。先运行 dry-run 检查，再以相同参数加 `--apply` 执行：

```bash
ROOT=/home/qbw-user/private/qbw
RELEASE=/home/qbw-user/private/backups/qbw/single-engine-20261208
TOOLS="$RELEASE/tools"
PY=/home/qbw-user/quant-venv/bin/python
JOURNAL="$RELEASE/journals/rollback-$(date +%Y%m%d-%H%M%S)"

"$PY" "$TOOLS/source_release.py" switch \
  --root "$ROOT" \
  --current-manifest "$RELEASE/after/manifest.json" \
  --target-manifest "$RELEASE/before/managed-manifest.json" \
  --package "$RELEASE/before/managed-source.tgz" \
  --journal "$JOURNAL"

# 检查 dry-run 输出后，重复上面的 switch 命令并附加 --apply。
"$PY" "$TOOLS/source_release.py" verify \
  --root "$ROOT" \
  --manifest "$RELEASE/before/managed-manifest.json"
```

`recover` 只用于该次切换仍处于中断状态的 journal；已完成并标记为 `APPLIED` 的 journal 会被拒绝。若 before → after 正向发布中断，recover 恢复该次开始前的 before，然后校验 before；若 after → before 回滚中断，recover 恢复该次开始前的 after，然后校验 after。保持服务停止，先 dry-run，再对同一个中断 journal 执行 `recover --apply`：

```bash
"$PY" "$TOOLS/source_release.py" recover --root "$ROOT" --journal "$JOURNAL"
"$PY" "$TOOLS/source_release.py" recover --root "$ROOT" --journal "$JOURNAL" --apply
```

一次 `switch` 成功完成后，要切换到另一版本时使用新的 `switch` 和新的 journal，不要对已完成的 journal 调用 recover。发布前应使用实际 before/after 包在隔离 staging 完成正向、反向和中断恢复演练，并将源码、测试、演练和部署证据登记在 `release.json` 与 `verification.json`。

## 2026-12-08 执行政策整改

本轮以已部署的 `9a3376a29bece19d89378e07541bac000825a798` 为源码基线，Git 标记为 `baseline/pre-execution-policy-2026-12-08`。整改前已确认生产目录的 476 个受管源码文件与该提交逐字节一致。

发布材料目录为 `/home/qbw-user/private/backups/qbw/execution-policy-20261208/`，不覆盖此前单引擎发布或 AMV 历史参数热修复的材料。实际部署状态、提交、源码包校验值和验收结果，以此目录的 `release.json`、`SHA256SUMS` 和验证记录为准。

- `before/managed-manifest.json`：整改前 476 文件的哈希与权限清单，SHA-256 为 `2b9b54b85360752fed1ebcfbd7bd6cb3944d89e1b421b9346da0ab6e534e93b7`。
- `before/managed-source.tgz`：生产字节与权限的源码恢复包，SHA-256 为 `26dcb4bb6ca7166e83fa2f4ef19f6fb202e0a3d2ca6fcf77e824b7f2e108a7e3`。
- `before/git-source.tar`：对应提交的 Git 导出，用于来源比对。
- `tools/source_release.py`：应用目录外的恢复工具，SHA-256 为 `36cebfc5d2efd3e4bffec3b376ffa9a1ac95ac5d155d766e754dd2e70f795774`。
- `verification/baseline-source.json`：476 文件基线校验的命令、退出码和原始输出。

本轮只管理两份现行策略源码 `strategies/amv_v5_portfolio_a27767.py`、`strategies/b1-gate-v5.py`，以及发布清单列出的应用源码和文档。行情、配置、结果、历史快照、`strategies/.qbw/` 和其他用户策略受保护。

正式发布前，必须将同一已验收提交生成的 `after/manifest.json`、`after/source.tgz` 与测试、源码切换和回滚演练证据写入材料目录。恢复使用本轮外置工具，按上节同样的 `switch` 流程从本轮 after 清单切换到本轮 before 清单和恢复包，每次使用新的 journal。`recover` 仅恢复对应中断操作开始前的源码，不用于已完成发布的正常回滚。

## 2026-12-09 策略与环境边界发布材料

本节记录策略执行环境拆分的候选源码发布边界和恢复材料位置。它是发布准备说明，不代表版本已经部署；实际部署提交和演练结果以本节列出的运行记录为准。

- 材料目录：`/home/qbw-user/private/backups/qbw/strategy-boundary-20261209/`。
- 外置恢复工具：`/home/qbw-user/private/backups/qbw/strategy-boundary-20261209/tools/source_release.py`。该工具保存在应用目录外，供正向切换、回滚和中断恢复使用。
- 候选基线为提交 `13c41cd`，其真实源码清单为 492 个文件。捕获用户提供的现行 `strategies/0AMV_multidx.py` 后，before 受管清单应精确包含 493 个文件。发布后的 commit、after 清单文件数及 SHA-256 尚待实际生成，不在此预填。
- `before/managed-manifest.json` 与 `before/managed-source.tgz` 保存 before 清单及恢复包；`after/managed-manifest.json` 与 `after/managed-source.tgz` 保存候选 after 清单及发布包。切换前须由外置工具核验清单、包内容和当前受管源码。
- 本轮的权威执行记录为 `metadata.json`、`deployed.json`、`release-drill.json`、`verification.json`。这些文件应记录实际提交、清单和包校验、部署状态、切换/回滚/中断恢复演练以及验证结果；以生成后的记录为准，不以本文推断执行状态。
- 运行环境配置位于应用根目录的 `config/engine_environment.json`。文件在 Git 中忽略，也不进入 before/after 清单和源码包。发布前应记录环境文件原先存在或缺失；若存在，单独保存原始字节到受限备份，并在切换及恢复期间保持运行环境配置不受源码包影响。

当前活动策略源码为 `strategies/0AMV_multidx.py` 和 `strategies/b1-gate-v5.py`。`strategies/amv_v5_portfolio_a27767.py` 已归档，不再作为活动源码；恢复工具仍接受这一旧精确路径，是为了兼容 2026-12-08 等历史 before 清单和回滚包，不表示它属于本轮活动策略。`strategies/.qbw/`、其他未知策略路径、运行配置、行情、结果和数据库均不受源码发布管理。

常规 after → before 回滚使用本轮 before 清单和包，并为每次 `switch` 指定一个新的 journal。只有仍处于中断状态的操作才使用同一 journal 执行 `recover`；完成切换后改用新 `switch` 回到另一版本。实际执行命令、演练方向和环境恢复结果由上述发布记录保存。

## 2026-12-10 AMV 数据归并与 B1 性能优化

本轮在 `2ddff7efcc9759255cd94a4d152267bfa5925b4e` 上开发；该检查点只同步了用户在线将 B1 显示名称改为 `B1` 的编辑，其余源码对应已部署的 `4aa6d5c`。生产与隔离副本的源码、输入清单分别保存，不能用上次发布的旧策略标签覆盖用户编辑。

- 隔离验证根：`/home/qbw-user/private/qbw-staging/amv-b1-20261210/`，包含独立的 `before/qbw`、`candidate/qbw` 与各自 runtime。
- 源码发布和验证材料：`/home/qbw-user/private/backups/qbw/amv-b1-20261210/`；实际部署状态以该目录生成的发布及验证记录为准。
- AMV 原始文件归档：`/home/qbw-user/private/backups/qbw/historical/amv-data-20261210/`；迁移清单记录原相对路径、类别、目标和字节哈希，不作为源码包的一部分。
- 活动序列位于有效数据根的 `series/amv/`，保留原始 `amv_partial.npy` 和配对的 `calendar.json`；历史参考行情位于 `reference/amv/`。这两类仍是运行数据，受源码发布工具保护。

本轮回滚需同时处理源码和旧版本读取路径。停止服务及维护任务后，先根据归档清单恢复旧 `amv_bt/data` 布局，再把**当前** `data/series/amv/` 的两份配对文件和 `data/reference/amv/` 的 17 份参考文件按原字节同步到旧路径，核实两边哈希和序列长度一致，然后切回 before 源码并启动检查。若部署后已经追加 AMV，不能仅恢复归档时的旧数组和日期表，否则会丢失旧版本能够读取的新日期。行情主仓库、历史结果、策略快照和引擎配置不回退。

`archive_amv_data.py restore` 只表示原样恢复归档内容，不单独代表完成上述保留后续更新的源码回滚流程。正式发布须演练新路径运行、旧源清理、原布局恢复，以及保留后续 AMV 追加后的源码回滚。

本次发布目录内的 `rollback_release.py` 将上述步骤串联：确认受管理源码未变、没有排队或运行任务，停止 8777 服务，调用 `restore_current_amv.py` 携带当前输入恢复旧布局，切回 before 源码，按原进程参数和环境启动并检查健康。它不修改引擎配置，也不回退数据库或历史。执行入口为：

```bash
/home/qbw-user/quant-venv/bin/python /home/qbw-user/private/backups/qbw/amv-b1-20261210/rollback_release.py
```

如源码被用户再次编辑，工具会拒绝覆盖，应先保存和核对新修改。单独执行 `source_release.py` 只恢复源码，不会自动完成 AMV 数据路径回滚。

携带当前数据回滚后，旧路径的 19 份活动输入可能与迁移日快照不同；以发布目录中的 `operator-rollback.json` 和当前数据哈希核对恢复结果。原归档清单继续描述迁移日快照，不能再用“旧路径应为空”的 finalized 检查判定当前回滚布局。辅助脚本可继续完成中断的数据恢复，但拒绝覆盖既不等于归档版本、也不等于当前活动版本的未知文件。

## 2026-12-10 B1 入场规则与最新候选池

本轮从 `4fc22f7`（`qbw-release-20261210a`）建立恢复点，发布材料单独保存于 `/home/qbw-user/private/backups/qbw/b1-rules-20261210/`。最终提交、标签、测试及生产核验以该目录 `release.json`、`verification.json` 和 `production-verification.json` 为准。

B1 默认候选条件增加日涨跌幅闭区间 `[-2%, +2%]`，上涨日均量至少为下跌日均量的 `1.5` 倍。任何实际卖出后，同一资产当天不能买回；后续入场或补仓仍需闸门开启并通过当日完整候选过滤。AMV 两日涨跌幅继续相加，退出规则、执行引擎、费用配置和 0AMV 策略保持原样。

规则统一放在 `app/screener/b1_rules.py`，面板构建及回测只读重算共用。面板按规则版本、参数、复权方式、各股票行情身份及计算覆盖日期检查；信号为空也可以是有效的已计算日期。过期、缺失或不匹配的缓存按请求截止日之前的完整行情前缀重算。日线维护后刷新 qfq 面板，回测读取不写候选缓存。

源码回滚必须同时恢复该版本的 B1 派生缓存，避免旧策略误用新过滤条件。`before/`、`after/` 各保存源码包和 `b1-cache/`；`cache-manifest.json` 记录这两份缓存与构建输入身份。此处数据恢复仅限 `data/screen/b1_daily.parquet` 和 `data/screen/b1_daily.json`，不覆盖原始行情、AMV 活动数据、历史回测、费用环境或其他用户策略。

在服务无运行任务时，通过该版本的组合工具恢复源码和 B1 缓存，并按原启动环境重启：

```bash
/home/qbw-user/quant-venv/bin/python /home/qbw-user/private/backups/qbw/b1-rules-20261210/rollback_release.py
```

不要单独回滚源码而保留新 B1 缓存，也不要使用上一轮 AMV 路径迁移的回滚工具处理本轮发布。若部署后源码有新的人工编辑，工具会拒绝覆盖，需先保存和核对改动。

## 历史版本：2026-12-07 系统功能整合

功能整合使用 `/home/qbw-user/private/backups/qbw/system-20261207/`，与目录整理的 `layout-20261207/` 分开保存。现有 `before/source.tgz` 是原始采集包，`before/manifest.json` 对应整理基线 `0a581f3`。发布前必须生成并核验只含清单文件的 `before/managed-source.tgz`，保留两个包各自的校验值，不覆盖原 `source.tgz`；同时生成 `after/` 中的候选发布包及清单。全部验收和发布成功后，在 `release.json`、`SHA256SUMS`、`verification.json` 登记实际部署版本与证据。材料未齐备时不能执行下面的切换。

该历史版本回滚保留已经整理好的目录，不退回更早的 `fcf89ae`。用户策略及其不可变版本、任务、配置绑定、筛选结果、信号、回测记录、行情和真实配置属于运行数据。源码回滚不会撤销已经发生的数据维护写入，也不会删除新版本生成的运行记录。

先按 [部署说明](deployment.md) 确认没有运行中的维护作业，停止并核对应用进程。使用外置工具检查该历史系统整合版本的源码回滚：

```bash
ROOT=/home/qbw-user/private/qbw
RELEASE=/home/qbw-user/private/backups/qbw/system-20261207
TOOLS=/home/qbw-user/private/backups/qbw/layout-20261207/tools
PY=/home/qbw-user/quant-venv/bin/python
JOURNAL="$RELEASE/journals/restore-$(date +%Y%m%d-%H%M%S)"

"$PY" "$TOOLS/source_release.py" switch \
  --root "$ROOT" \
  --current-manifest "$RELEASE/after/manifest.json" \
  --target-manifest "$RELEASE/before/manifest.json" \
  --package "$RELEASE/before/managed-source.tgz" \
  --journal "$JOURNAL"

# 检查通过后，在同一命令末尾追加 --apply 执行。
```

正常完成上述回滚后，校验恢复到的 before 版本：

```bash
"$PY" "$TOOLS/source_release.py" verify --root "$ROOT" --manifest "$RELEASE/before/manifest.json"
```

若上述 **after → before 回滚**被中断，保持服务停止，对该次 journal 恢复到切换前的 after 版本，随后校验 after：

```bash
"$PY" "$TOOLS/source_release.py" recover --root "$ROOT" --journal "$JOURNAL"
"$PY" "$TOOLS/source_release.py" recover --root "$ROOT" --journal "$JOURNAL" --apply
"$PY" "$TOOLS/source_release.py" verify --root "$ROOT" --manifest "$RELEASE/after/manifest.json"
```

`recover` 始终恢复该次操作开始前的源码。如果中断的是正向发布，其开始前是 before，应校验 before；不能把两种方向混用。源码校验通过后，按原解释器、环境和端口启动，并检查健康、页面、旧结果读取和调度状态。不要把上一次已完成切换的 journal 当作新切换的 journal。

## 历史目录整理的恢复命令

以下仅用于恢复目录整理前的历史版本；2026-12-07 系统整合恢复使用 `system-20261207` 材料，2026-12-08 单引擎发布使用上方 `single-engine-20261208` 材料。

下列命令使用备份目录内的工具，避免工具随应用版本切换而消失。`switch` 默认只检查清单、源码与包的校验值，不写入；加 `--apply` 才执行。journal 必须是应用目录外尚不存在的新目录。

```bash
ROOT=/home/qbw-user/private/qbw
RELEASE=/home/qbw-user/private/backups/qbw/layout-20261207
PY=/home/qbw-user/quant-venv/bin/python
JOURNAL="$RELEASE/journals/restore-$(date +%Y%m%d-%H%M%S)"

# 先完成维护停机，再检查并恢复原样源码。
"$PY" "$RELEASE/tools/source_release.py" switch \
  --root "$ROOT" \
  --current-manifest "$RELEASE/after/manifest.json" \
  --target-manifest "$RELEASE/before/managed-manifest.json" \
  --package "$RELEASE/before/managed-source.tgz" \
  --journal "$JOURNAL"

# 检查成功后，在同一命令末尾追加 --apply 执行。
```

恢复工具拒绝覆盖被另外修改的受管理源码、未知同名目标和软链接；出现拒绝时应先保存并核对差异。正常恢复不需要把历史备份、缓存、研究图表重新堆回根目录。若需要完整恢复旧目录布局，另参照同目录的 `archive-moves.json`、`archive-journal.json` 与 `restore-archives.md`；遇到新内容不得覆盖。

如果切换进程被强制终止而处于混合状态，保持服务停止，对该次**中断操作的 journal**运行：

```bash
"$PY" "$RELEASE/tools/source_release.py" recover --root "$ROOT" --journal "$JOURNAL"
"$PY" "$RELEASE/tools/source_release.py" recover --root "$ROOT" --journal "$JOURNAL" --apply
```

`recover` 恢复的是该次切换前的源码；它会核对 journal、备份、当前内容和路径。恢复本身再次中断时可使用同一 journal 重试。完成一次切换后要改回另一版本，应使用 `switch` 和新的 journal。

最终部署对应的提交、源码包校验值、逐文件模式与哈希、测试和演练结果，以备份目录的 `release.json`、`SHA256SUMS`、`verification.json` 为准；[文件迁移清单](migration-map.json) 记录分类和兼容关系。
