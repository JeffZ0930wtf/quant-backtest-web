# B1 入场规则与候选池更新 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans 的适用检查项，按本次已批准的 Astra–Luna 分工实施；不重新选择模型、不递归分派、不重复请求需求审批。步骤用复选框跟踪。

**Goal:** B1 入场统一要求日涨跌幅在闭区间 `[-2%, +2%]`、上涨日均量至少为下跌日均量的 `1.5` 倍，候选跟随本地最新行情；实际减仓当天不补回，之后补仓重新通过全部入场条件。

**Architecture:** 将 B1 行情条件集中为 screener 域的纯规则模块，预计算、只读回测 fallback 和具名 B1 preset 复用。B1 selection provider 校验缓存的规则、复权、输入身份及覆盖范围；失效时只读重算所需股票，不把缓存缺尾当成无信号。策略负责闸门、动态过滤与补仓资格，执行引擎继续只负责执行。

**Tech Stack:** Python、pandas、NumPy、DuckDB、Parquet、pytest；不增加服务、数据库迁移或必需运行时依赖。

## 执行状态与验收证据（2026-12-10）

实现及隔离验收已经完成，Astra 最终只读复核未发现待修阻断项。下面的 Task 复选框保留实施前步骤，不作为逐步操作日志；本节记录已核对的完成状态。生产提交、打包、源码与候选缓存成对切换及发布后验证仍由 root 执行，本文件不将这些动作记作已发布。

- [x] 共享 B1 规则、预计算/完整前缀 fallback、缓存覆盖与输入身份、具名 preset 和 CLI 已接通；两种候选路径没有在回测读过程中写缓存。
- [x] 策略已统一入场/补仓过滤；所有实际卖出（包括全清）的同资产当天禁止再买，后续交易日重新满足全部入场条件才可进入。满仓且无可补仓对象时保留候选计算短路。
- [x] 股票日线维护路径已按需刷新面板，刷新错误或发布前进度回调异常保留旧文件并报告阶段失败；本轮没有新增通用任务取消 API。
- [x] root 在隔离 candidate 的 Python 3.12 环境运行最终 pytest：`819 passed, 4 warnings in 20.06s`，退出0。之后仅增加历史长度前置断言，单独复验 `tests/test_single_engine_integration.py::test_real_b1_root_source_runs_through_http_prepare_and_single_engine_with_local_fixtures`：`1 passed, 2 warnings in 2.02s`，退出0；运行时代码保持冻结。
- [x] 最终冒烟结果：`PASS 47 · FAIL 0 · BLOCKED 0 · SKIP 0`，退出0。原六股案例的旧24笔成交黄金断言已改为实际非空买卖、当日候选/pct/量比、同日禁回买及统计/持久化语义断言；保留了首次全套的旧断言失败日志。
- [x] 合成集成测试明确产生非空候选，覆盖有效 cache、无 cache 的完整前缀计算、混合 cache/derived provenance、零命中缓存复用，以及追加未来极端价格/复权因子后重建 qfq cache 的历史结果不变。
- [x] 全市场默认 qfq 面板构建退出0，用时100.162秒；`version=4`、`rules_version=1`、5927只股票、17832行候选，行情覆盖 `19901219..20261209`，`b1_panel_is_current=True`。最后命中日为 `20261126`，12月零命中属于新规则结果，不能据此判定面板过期。
- [x] 真实 B1 验证：最近全市场区间净值推进到 `20261209`，开闸与候选没有交集，因此0成交；另用2025年30股默认参数样本验证37笔成交、12次买入全部符合新技术条件，无同日卖出后回买。验证 JSON 的策略 SHA256 `5708eed3604f3814836d3d65092861278b05742a108049e92e2fdcf97dc5388a` 与最终本地策略一致；同步清单中8个运行时文件的哈希亦一致。
- [x] 0AMV四组真实回归共173笔成交；结果、图表及源码哈希比较全部一致，允许差异仅为 provenance 文件路径和 mtime_ns。
- [ ] root 提交、打包、执行最终发布/恢复演练、成对发布源码与B1缓存，并记录生产版本及发布后检查。

证据由 root 运行并下载至 `.work/b1-rules-20261210/`，Astra 已读取 `final-pytest.log`、`final-golden.log`、`final-smoke.log`、`b1-build.step.json`、`b1-runtime-verification.json`、`cache-ready.json`、`amv-results.verification.json`，并核对 `working.json` 运行时文件哈希。对应服务器证据目录为 `/home/qbw-user/private/qbw-staging/b1-rules-20261210/candidate/runtime/`；最终归档/发布位置由 root 的发布记录补充。

## Global Constraints

- 基线 `4fc22f7fead13f05410158637ae3e834c0a56eb9` / `qbw-release-20261210a`；实施分支 `codex/b1-rules-and-pool-20261210`。保留上轮 AMV 路径统一、去重复标准化、字段投影优化。
- 本轮需求已经用户批准，依据 [B1 规则核对记录](../architecture/b1-rule-audit-20261210.md) 中的差异实施；该记录的“未授权修改”描述是上轮审计状态，不能覆盖本次授权。
- 两日累计继续采用两日百分比相加；其他出场条件、阈值、先后顺序、仓位分母与成交时点保持。`strategies/0AMV_multidx.py` 不改。
- 每笔费用保持固定 `5 + 成交金额 × 0.8 / 10000`，不改费用环境、撮合、整手、T+1、随机种子、每日最大槽位及历史重跑权限。
- 活动策略键 `b1-gate-v5`、显示名 `B1` 不改。新增选择规则默认值不是新增 UI 策略参数；本轮不扩展 `DataRequirements` 或执行引擎的 B1 决策能力。
- root 管理隔离 staging、集成、真实数据重建、提交、发布及回滚。两个 Luna 共享代码库，不能回退他人修改；跨所有权修改由 root 协调。
- 本轮业务结果允许按新规则改变，不要求旧成交与新成交完全相同。复用 [上轮性能日志](../operations/b1-performance-20261210.md)，不重做数小时性能基准；有效缓存快路径不得恢复逐日全市场计算或重复标准化。

## 已核实的事实与设计决定

### 规则、复权与时间边界

现有 `app/screener/b1_panel.py` 是技术条件实现，策略 `select_candidates` 负责当日有效 bar、ST 和市值过滤。将技术条件搬入 `app/screener/b1_rules.py`，`b1_panel.py` 兼容导出原有名字，减少调用方迁移。不得在 `engine.py`、账户或订单模块加入策略规则。

共享默认值固定为：

```python
B1_DEFAULTS = {
    "window": 20, "ratio": 1.5, "min_days": 3,
    "j_max": 13.0, "pct_min": -2.0, "pct_max": 2.0,
}
```

保留量≤MA5量、双 EMA10 白线>黄线、收盘>黄线、J<13、正量、上涨/下跌样本各至少3日，平盘日不计两组；20日窗口包含当日。比较未舍入的量比，输出 score 仍四舍五入到6位、按 score 降序/code 升序排序。

日涨跌幅继续用当前价格视图的 `close.pct_change() * 100`；默认预计算为 qfq，回测按 `scope.adjust`。不改成原始 `pct_chg`，也不强行覆盖用户选择的复权方式。`adjust` 必须进入缓存身份：qfq 缓存不得用于 NONE/HFQ 请求，不匹配时按该请求复权方式重算。复权统一复用现有 `DuckDBMarketData.history(..., adjust=...)`，不再让 build 自有 qfq 与 fallback 产生第二种调整算法；已经调整的 frame 不再二次调整。网页 `PanelScreener` 保持其现有价格视图，本轮只统一具名 B1 的规则和默认值，不改整个网页筛选器的数据源。

闭区间端点需容纳计算 `100→102` 所产生的机器浮点误差：仅对 pct 边界使用绝对 `1e-10` 个百分点容差，`2.000001` 与 `-2.000001` 必须排除；NaN/Inf/缺前收不可入场。量比仍按未舍入值 `>= 1.5` 判断，不按展示 score 放宽。

现有 fallback 只吃准备后裁剪的120根 warmup，而预计算从上市历史起算 EMA/KDJ；这不能保证一致。缓存 miss 的股票必须用本地完整历史前缀算 selection，最后裁剪到本次实际资产/日期集合。只在 B1 provider 的 miss 路径额外读取投影列，不扩大引擎 bars、不修改通用 warmup 语义、不恢复已移除的重复 normalization。

另有现存的前缀问题：整帧长度达到70才计算，却可回填第60～69根的信号。把“至少70根观测”落实为逐行门槛（第70根起才可命中），使追加未来行情不能改变此前不足70根时的结果。滚动均线/EMA/KDJ、涨跌分组均只依赖当日及以前；读取 fallback 先限制 `end_date`，再复权和计算。qfq 后续锚点带来的共同缩放不得改变历史候选，须有前缀不变性测试证明。

### 共享接口与文件所有权

| 所有者 | 文件 | 职责 |
| --- | --- | --- |
| 策略 Luna | `strategies/b1-gate-v5.py` | 当日 pct 复核、同日禁补、补仓复用完整入场过滤、相关说明 |
| 策略 Luna | `tests/test_migrated_b1_gate.py` | 策略及真实引擎事件回调回归 |
| 策略 Luna | `app/data/maintenance_adapters.py`、`tests/test_data_maintenance.py`、`tests/test_data_maintenance_review.py` | 股票数据维护后的 B1 刷新与失败/取消边界；从 panel 工转交 |
| panel Luna | 新建 `app/screener/b1_rules.py` | 共享默认值、纯计算、pct 闭区间 helper |
| panel Luna | `app/screener/b1_panel.py`、`app/screener/presets.py` | 缓存构建/读取/元数据、具名 B1 规则适配 |
| panel Luna | `app/market/strategy_inputs.py`、`app/market/input_providers/builtin.py` | B1 provider 校验与只读 fallback；限相关函数 |
| panel Luna | `scripts/ingestion/build_b1_panel.py` | CLI 参数、构建状态与覆盖说明 |
| panel Luna | 新建 `tests/test_b1_rules.py`、`tests/test_b1_panel.py`；修改 `tests/test_strategy_inputs.py`、`tests/test_screen_presets.py` | 规则、缓存、构建异常/取消、输入边界测试 |
| root | 本计划、集成/发布记录、实际数据文件及其他确需调整的测试文件 | 集成、部署与最终验收；协调所有权外必要修改 |

两个 Luna 可并行，策略工依赖以下固定接口，不等待缓存内部实现：

```python
# app.screener.b1_rules
B1_DEFAULTS: dict[str, Any]

def pct_in_closed_interval(
    pct: float | None, lower: float = -2.0, upper: float = 2.0,
) -> bool: ...

def compute_b1_rows(
    frame: pd.DataFrame, *, window: int = 20, ratio: float = 1.5,
    min_days: int = 3, j_max: float = 13.0,
    pct_min: float = -2.0, pct_max: float = 2.0,
) -> pd.DataFrame: ...
```

`compute_b1_rows` 输入为单只股票、按日期升序且无重复的既定复权视图，接受 `volume` 或 `vol`；不读文件、不读当前时间、不改变入参，输出列继续为 `trade_date, score`。`b1_panel` 继续导出 `B1_DEFAULTS`、`compute_b1_rows` 兼容已有调用/测试；新增 helper 由策略直接从 rules 导入。纯函数内向量化 pct mask 与 scalar helper 使用相同端点定义，不对每行构造 Python 指标对象。

`build_b1_panel` 现有参数和返回 DataFrame 保持，默认 ratio 改1.5并增加 `pct_min/pct_max`。B1 provider 对外仍返回 `trade_date/code/score` selection；可给 `_prepare_b1_selection` 增加 keyword-only `connection=None`，由 builtin 传入已有 `context.read_context`。缓存验证、完整前缀读取等内部 helper 由 panel 工按现有模式命名，无需新增跨层抽象。

维护接口固定为 `b1_panel_is_current(data_dir, *, adjust='qfq', params=None) -> bool` 与 `build_b1_panel(..., progress=callback)`，callback 接受 `(done, total)`。构建发布正式文件前必须再调用一次进度/终止检查；callback 抛出异常时尚未替换正式文件。双文件发布的中断恢复覆盖普通异常及 `KeyboardInterrupt`；本轮不新增通用取消服务或改变 task API。

### 缓存有效性与刷新

选择“版本化预计算＋只读 miss fallback”。只靠每日任务不能覆盖遗漏刷新；每次运行全量重建又浪费已有缓存并产生回测读过程写盘。下列最小元数据足以把这两种情况分开：

- `PANEL_VERSION` 从3升级，元数据包含实际 params（含 pct 范围）、adjust、面板文件身份，以及每个成功计算 code 的源文件 `size/mtime_ns`、已计算日期范围。保存零命中股票的覆盖记录。
- 顶层 `coverage_start/coverage_end` 来源于已计算行情范围，**不使用 signal 的 first_date/last_date**；后两者可保留作展示。缓存从指定 start/end 构建时仅宣称该范围，`max_codes` 调试构建仅宣称实际 code 集合。
- panel 与 sidecar 成对校验：先写同目录临时文件，完成后替换；sidecar 最后发布并记录 panel SHA256，读取时不匹配视为 miss，不能把新数据配旧 metadata 当成有效。已有进程缓存的 key 也要覆盖 sidecar/面板版本，不能只看秒级 mtime。
- 文件不存在、旧版/无 sidecar、参数/adjust 不匹配、损坏或不成对时，忽略该缓存，按请求只读重算。有效版本中某个 code 新增、源文件变动、覆盖不足，则该 code 重算完整历史前缀并替换其 selection；其他仍有效股票可复用缓存。不要只拿信号尾部日期推断缺口，也不要只拼接最后一天而丢失 EMA/KDJ 初始状态。
- 源文件身份未变且所需 code/date 均在计算覆盖内时，即使某日/整个区间零行，也是有效的“无信号”。请求 end 之后的源数据和 signal 不返回，任何日期都不沿用最后一次名单。
- 缓存坏了可以 fallback；实际必需行情不可读、schema 缺失或日期无效应清楚报错，不把失败登记为该 code 已完整计算。构建失败不发布不完整的全市场成功缓存，保留上一有效文件；可读但尚未70根的新股是已计算且零命中。
- provenance 记录实际采用的 cache/derived selection 身份、规则版本/参数/adjust，派生输入身份包含完整前缀依赖，而非只记录裁剪后 bars；不能把 fallback 冒充命中过旧文件。复用现有 identity 结构，不增加 API 响应层。

维护仍写默认 qfq 的 `data/screen/b1_daily.parquet` 与 sidecar。主 `daily_update` 完成股票写入后增加一次 B1 刷新阶段，行情本来已最新但缓存旧时也能修复。`stock_history`、`full_market(dataset=daily)`、含股票日线的 `ensure_scope` 成功后也接同一刷新 helper；仅 daily_basic、指数或ETF维护不触发全市场 B1 重建。刷新可以检查 manifest 无变化后跳过；有变化时先采用全历史向量化重建，不引入 EMA 状态增量算法。失败通过现有 stages/errors 显示，不伪报完整成功，不覆盖有效旧缓存；下一次回测仍会校验并 fallback。

CLI 的所有默认值来自共享声明，提供实际支持的 `--adjust/--j-max/--pct-min/--pct-max` 并更新 ratio 帮助文字。构建成功但无任何信号是合法结果，应退出0并展示覆盖范围和0信号，不能将它当命令失败。

### 补仓状态与事件边界

`on_fill` 只根据实际 fill 更新规则状态；移除卖出回调即时调用 `_maybe_readd_after_trim` 的买单路径。对任何实际卖出的 fill 记录该资产最近卖出日期，包括全清；white 卖出仍按已有成交转换设置 `rearm`、重置白线计数，拒单/过期不推进状态。全清后保留当天卖出日期，防止改走 `b1_entry` 绕过同日禁买；不阻止其他资产填新槽，也不改变退出条件。

在 `on_bar` 先更新 gate、生成原有退出计划，再决定所有买入。gate 关闭时不提交新入场/补仓，并撤销已有 pending entry/readd。gate 打开但既无空槽、又无可能补仓的持仓时提前返回，避免每个持仓日扫描全部候选；需要买入时一次取得 `select_candidates` 的完整过滤结果，供新入场与 readd 共用，并排除当天已实际卖出的资产。即使没有空槽，已有仓位也能独立评估合格补仓。

readd 同时要求：开关开启、`rearm`、仍有持仓、`trade_date > last_sell_date`、在当天完整候选集合中、无同资产 pending sale/full exit/readd，且与原 slot 的差额归一化后>0。同一天 next_open/next_close 实际减仓后也不补，不能仅依赖“删除回调”来实现。后续再次减仓会更新禁补日期；不擅自改成必须先有一次不命中再重新出现信号。补仓量、same_close/DAY、成交后的原 slot 达成条件保持原样；未补足仍 rearm。

完整候选包括当日技术 selection、当前有效 bar/正量/正价、pct 闭区间、配置的 ST 和市值条件；gate 是额外统一买入前置。不逐日重新扫描全市场技术指标，不让 readd 直接读取未经筛选的 `ctx.selection('b1')` codes。保留其他退出条件与原有优先关系。

## Task 1：共享规则、面板与输入刷新链路

**Owner:** panel Luna。**Files:** 上述 panel 所有权文件。**Produces:** 共享接口、有效候选面板和只读 selection fallback。**Dependency:** 与策略工按固定 rules 接口并行。

- [ ] **Step 1 — 写规则红测试。** 用同一组合格 OHLCV 历史固定其余条件，覆盖 pct -2/+2及两侧 `0.000001`、缺前收/NaN/Inf，量比1.5、略低和略高、未舍入1.4999999不得因 score 显示1.5入选；上/下各3天、平盘不计、70根逐日门槛和 volume/vol。
- [ ] **Step 2 — 运行红测试。** `python -m pytest -q tests/test_b1_rules.py`；确认失败指向新阈值/共享接口，而不是 fixture 缺列。不要用恒定上涨、无下跌样本或J不合格的 fixture 误测量比。
- [ ] **Step 3 — 实施纯计算与 preset 适配。** 保留公式和输出排序；修正过时“不复权/四条件”注释。`PRESETS['b1'].defaults` 取共享默认值，条件文字写明1.5倍和闭区间；B1 专用 post-filter 从 `frame[date<=day]` 调用共享计算获取当日 score，避免再复制完整公式。保留通用 `volume_trend_score` 的显式参数能力及其他调用语义，不改其他 preset 或通用 DSL。
- [ ] **Step 4 — 加缓存与来源红测试。** 覆盖旧v3/缺meta/错params/错adjust、过期尾部、输入修订、新增code、调试子集、损坏配对，以及“最新行情日没有命中但覆盖有效”的缓存快路径；spy 确认有效缓存不调用完整前缀计算、回测不写文件。
- [ ] **Step 5 — 实施构建/校验/fallback。** 统一 build 与 fallback 的数据读取和复权口径，miss 股票从完整前缀计算，实际返回限于 scope 与已准备资产/日期。沿用共享 DuckDB connection 与字段 projection，保留旧 public helper 的兼容入口。
- [ ] **Step 6 — 做真实公式一致性测试。** 在超过120根且窗口起点不同的带复权 fixture 上，对比预计算、删除缓存后的 fallback、失效后的 fallback；同范围候选和 score 一致。再追加极端未来价格/量/复权因子，历史 end 前结果不变；第69根与第70根分别核对。NONE/QFQ/HFQ 按各自口径匹配，不能靠 monkeypatch `compute_b1_rows` 代替此验收。
- [ ] **Step 7 — 接 CLI 并交付维护接口。** 完成 `b1_panel_is_current`、build 最终进度/终止检查与异常不发布测试；CLI 零命中也成功。维护适配器的接线及其测试由策略工按 Task 2 Step 7 完成。
- [ ] **Step 8 — 运行并提交给 root。** 下列测试全部通过后交付文件清单、命令/退出码与已知限制；由 root 统一提交，勿打包他人文件。

```text
python -m pytest -q tests/test_b1_rules.py tests/test_b1_panel.py tests/test_strategy_inputs.py tests/test_input_provider_registry.py tests/test_screen_presets.py tests/test_screen.py tests/test_screen_plans.py tests/test_data_maintenance.py tests/test_data_maintenance_review.py
```

预期：全部 PASS。旧测试中无 meta 的伪造 cache 不再表示可信 cache；需要换成真实构建或符合新版身份的 fixture，不得放松产品校验来保留旧断言。

## Task 2：策略入场与跨日补仓

**Owner:** 策略 Luna。**Files:** `strategies/b1-gate-v5.py`、`tests/test_migrated_b1_gate.py`。**Consumes:** `B1_DEFAULTS`、`pct_in_closed_interval`；provider 输出当日技术条件已成立的 selection。**Produces:** 只通过统一入场条件的新入场/跨日 readd。

- [ ] **Step 1 — 改写同日补回红测试。** 现有 white trim 同日 readd 用例改为只成交卖单、当日无补单。另覆盖旧 next_open/next_close 部分卖在 on_bar 前成交，当日仍不得补；只删除 fill 回调不能通过后一用例。再覆盖 next_close 全清先于 on_bar 成交、当日重新开闸且完整候选合格，仍不能通过 b1_entry 重进；次日保持合格才可重进。
- [ ] **Step 2 — 加后续补仓条件矩阵。** 下一有效交易日满足全部条件时允许按原 slot 差额补；分别因 gate关闭、ST、pct越界、当日缺bar/零量、市值缺失/越界、当天不在 selection、pending sale/full exit 拒绝补仓。通过调整各参数/fixture 保证每个测试只改变目标条件，且 gate关闭、ST、市值拒绝时先有真实 white rearm 状态。
- [ ] **Step 3 — 运行红测试。** `python -m pytest -q tests/test_migrated_b1_gate.py`，确认新增案例在旧实现失败。原有普通入场 fixture 若涨幅超2%需调整为新规则合格价格路径，而不是删除 ST/退出断言。
- [ ] **Step 4 — 实施状态/入口复用。** 记录实际卖出日、删除 fill 内直接买单、统一 gate/pending 与完整候选检查；on_bar 按同一候选结果处理 readd 和新槽位，避免双算及无买入需求时全候选扫描。完整卖出清理持仓规则，但当天卖出日期保留给所有买入路径检查。补充文件头行为说明。
- [ ] **Step 5 — 加不变项回归。** 保留两日相加与复合会分歧的 AMV 例子，证明仍相加；保留其他卖出时点/优先级、slot分母、T+1、费用环境参数拒绝、拒单不推进、部分补仓未达slot仍rearm等既有断言。确认同一资产同日只有卖出，不因新入场路径绕过禁补。
- [ ] **Step 6 — 运行策略测试。** 上述策略套件全部 PASS，报告新行为用例和原规则回归命令/退出码。
- [ ] **Step 7 — 接股票维护后的刷新。** 使用已固定的 freshness/build 接口完成本计划“缓存有效性与刷新”要求；先写成功刷新、无新行情但缓存旧、零命中成功、刷新失败保留旧缓存和报阶段错误的测试，再实现一次刷新调用。通过进度回调传递可用的终止检查；至少验证最终发布前回调抛异常时旧panel/meta字节不变。其他维护阶段、AMV写入与既有计数不变，不创建新的通用取消API。
- [ ] **Step 8 — 运行维护回归并提交给 root。** `python -m pytest -q tests/test_data_maintenance.py tests/test_data_maintenance_review.py tests/test_scheduler_task_handoff.py` 全部 PASS，交付文件清单与命令/退出码；由 root 统一提交。

## Task 3：集成、真实数据验收与发布

**Owner:** root；Astra 按证据复核。**Dependencies:** Task 1、2均交付；新的独立 staging 就绪。

- [ ] 核对 diff 仅涵盖授权业务/缓存变更，`engine.py`、费用、0AMV与 AMV 路径无回退；无测试缺陷被隐藏成数据为空或笼统跳过。
- [ ] 在 staging 使用固定输入重建默认 qfq 面板，保存旧面板/sidecar恢复副本；记录新规则版本、完整参数、读取股票数、实际行情覆盖末日、候选末日和行数。仓库有 `20261209` 行情时，覆盖记录必须到实际可用末日；候选末日可以更早，不能为了证明“最新”伪造命中。
- [ ] 对至少一只最新日期应命中的合成股票验证 stale `20261201` 面板不能遮蔽新信号；在真实样本对比 cache 与无缓存 fallback 的完整候选集合/score。真实最近日期无信号时也要有覆盖证据，不能只展示最后一条候选。
- [ ] 跑一个有实际持仓减仓的短区间 B1 冒烟，检查无卖出当日 readd，之后每个 readd 能追溯到当日 gate/technical selection/动态过滤合格；记录新旧业务差异，不要求净值相同。验证固定5＋万0.8的成交费未变。
- [ ] 运行下列集成回归；保留必要测试输出。有效缓存路径只做正常冒烟计时/观察进度，引用上轮性能日志；只有出现实测回退才另做定向诊断。

```text
python -m pytest -q tests/test_migrated_b1_gate.py tests/test_migrated_amv_portfolio.py tests/test_strategy_inputs.py tests/test_input_provider_registry.py tests/test_single_engine_contract.py tests/test_single_engine_time.py tests/test_single_engine_integration.py tests/test_single_engine_orders.py tests/test_single_engine_costs.py tests/test_backtest_async_replay.py tests/test_scheduler_task_handoff.py tests/test_data_maintenance_api.py
```

- [ ] 检查完整刷新成功与失败的任务状态、stage/outputs，并确认回测 fallback 的 data目录和面板字节未改变。初次重建可能耗时，应作为数据维护阶段显示进度，不在每个交易日重复执行。
- [ ] 发布时停止并发维护/运行，按 root 既有发布流程切换代码与经验证的默认面板；回滚需同时恢复旧代码和旧规则面板/sidecar，不能让旧代码无校验读取新规则面板。保留本轮新增行情、上轮 AMV 路径与环境，不用旧数据目录整包回退覆盖最新行情。
- [ ] 最终交付包含通过的测试命令/退出码、真实面板覆盖与规则口径、补仓事件证据、发布版本及恢复点；不将计划中的待验收项写作已完成。

## 计划自检

- 已覆盖用户批准的 pct闭区间、1.5倍、两日相加不变、最新数据、禁同日补/之后全条件复核、费用及其他策略不变。
- 共享接口只位于 B1 规则域与既有 provider 边界；两个实施者文件所有权不重叠，preset 同步归 panel 工。
- 缓存新鲜度使用输入覆盖与身份，零信号不等于缺数据；完整前缀与逐日70根门槛通过无前视测试验收。
- 实施步骤与执行状态分开记录；已完成测试和重建仅按本文件“执行状态与验收证据”引用实证，生产发布仍待 root。Astra 在本轮仅编辑本计划，未修改任何运行时代码。
