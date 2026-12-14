# 策略与执行环境边界 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 本会话已经分工：协调者负责发布与最终验收，已分派的 Luna 执行者仅实现自己的文件，不重新启动角色路由、不另派代理。

**Goal:** 策略只提供交易决策与组合结构；所有新回测从统一、可持久化的引擎环境取得成交规则，并完成统一模板和线上两份策略的迁移。

**Architecture:** 增加不含 books 的 EngineEnvironment；prepare 组合“默认环境或显式历史环境、当次覆盖、策略 books()”成为完整 ExecutionPolicy。保留一个事件循环、一套账本和既有 schema-v2 运行快照；低层引擎只接收显式完整 policy。模板只有一份源码，通过 API 交给前端。

**Tech Stack:** Python、FastAPI/Pydantic、dataclasses、pandas、pytest；原生 JavaScript/HTML/CSS、Node 内置测试。

## Global Constraints

- 分支：`codex/strategy-environment-20261209`；可写工作目录 `D:/Desktop/qbw`。不在不可写的 C 盘 worktree 开发。多人共享工作树，不回滚其他人的变更。
- 策略拥有：何时对谁做什么、目标仓位/分账、选股/入退场条件、timing/tif、冲突优先级、收到订单/成交反馈后的业务状态。
- 引擎环境拥有：费用/日期费用表、T0/T1、整手/碎股、缺少行情/成交量、资金不足、期末处理。禁止调用策略 execution_policy；禁止按策略 key 暗中选择环境。
- 用户已确认统一默认：T1；lot_size=100；allow_fractional=false；每次实际成交 `5 元 + 成交额 × 0.8 / 10000`，双向收取；零成交不收费。它不是最低佣金 5 元。
- 默认其他字段：min_commission=0、stamp_duty_bps=0、fee_schedule=[]、slippage_bps=0、insufficient_cash=resize、missing_bar=wait、zero_volume=block、missing_volume=allow、terminal=mark。后六项沿用当前引擎既有默认，不新增策略特例。
- `daily_ohlc_exact` / model_version=1、日线 OHLC、零价格滑点保持不变；保留现有时间/阶段接口，不实现真实日内撮合。
- 原始请求幂等查重、提交前冻结源码/完整设置、持久 task 完成后才 execute、源码漂移 409、进度与停止能力不得退化。
- 旧历史与源码 artifact 按原字节保留；不重算原记录 hash，不把 derived 重跑标为 exact。
- 不新增固定配置版本产品、策略专属环境注册表、第二条执行管线或通用防御框架。
- 两份生产策略的原 key、label、业务 defaults、阈值、择时、峰值收盘止损、候选排序/抽样与状态变迁不变；费用参数迁出不算保留在策略中的业务参数。
- 本机 Python 不可用；执行者可跑 Node。Python 验证由协调者上传隔离候选目录后执行，禁止子代理操作生产或自行报告 Python 测试通过。

## 已核实的基线与风险

| 位置 | 当前行为 / 本次处理 |
| --- | --- |
| `app/backtest/run_settings.py:147` | 未传完整 policy 时调用 strategy.execution_policy，然后合并覆盖。改为统一环境解析。 |
| `app/backtest/engine.py:155` | 直接运行存在第二个策略 policy fallback。删除；未给显式 policy 明确报错。 |
| `app/backtest/orders.py` | ExecutionPolicy 同时包含环境与 books；保留它作为单次完整运行承载，不再作为策略接口。 |
| `app/backtest/costs.py` | minimum 当前是 max(amount×rate, minimum)，尚无独立固定费用。新增 fixed_fee，不能复用 minimum。 |
| `app/strategy_runtime/loader.py` | 校验/元数据公开 execution_param_keys；加载对未知 params 严格报错。前者移除，后者保留。 |
| `app/backtest/replay.py:_current_plan` | 在恢复 policy 之前尝试用旧 params 加载现行源码；迁出费用参数后会失败。必须接入明确迁移边界并给出准确原因。 |
| `app/web/static/app.js` | 模板内嵌；环境草稿按 strategy key 保存；历史恢复只投影环境字段，旧费用仍作为隐藏参数往返。改为 API 模板和单份当次环境草稿。 |
| `scripts/operations/source_release.py` / `.gitignore` | 仍放行旧 AMV 源码，未放行 0AMV；发布边界由协调者更新。 |
| `docs/architecture/contracts.md` | “收盘最早次开盘”“期末只估值”已与当前能力不符；同步更正为 timing/tif 与 terminal 环境规则。 |

线上源码只读基线在 `.work/strategy-boundary-20261209/before/`：

- `0AMV_multidx.py`：SHA-256 `ef161ce335ab443c9a469269ebcd2cc860782ae9b605b70d9948520163ea3a00`，key=`0AMV_multidx`，label=`活跃市值多指数组合`，peak_stop=0.03。
- `b1-gate-v5.py`：SHA-256 `2d4a3e48a342ae07054edb24a84641bdd19b29d4015176f05eb83755c2e41dc4`，key=`b1-gate-v5`，label=`B1 闸门 v5`。
- Git 原 `strategies/amv_v5_portfolio_a27767.py` 已被用户从线上删除；将本地文件按字节迁入 `archive/strategies/`，不再发现、不恢复、不增加活动副本。旧 key 不映射到 0AMV；历史仍可读，旧 key 缺失明确退役。

## 接口约定

### 1. 环境、books 与运行 policy

新增 `app/backtest/environment.py`，提供以下边界；实现可共享当前 policy 校验，不复制第二套撮合规则：

```python
class EngineEnvironment:  # frozen dataclass；不含 books、策略 key、业务 params
    cost: TradeCost
    fee_schedule: tuple[tuple[str, float, float], ...]
    model_id: str
    model_version: int
    insufficient_cash: str
    settlement: str
    missing_bar: str
    zero_volume: str
    missing_volume: str
    terminal: str

def load_default_environment(settings: Settings) -> EngineEnvironment: ...
def save_default_environment(settings: Settings, environment: EngineEnvironment) -> EngineEnvironment: ...
def serialize_environment(environment: EngineEnvironment) -> dict[str, Any]: ...
def deserialize_environment(value: Mapping[str, Any]) -> EngineEnvironment: ...
def environment_from_policy(policy: ExecutionPolicy) -> EngineEnvironment: ...
def compose_execution_policy(environment: EngineEnvironment, books: tuple[BookSpec, ...]) -> ExecutionPolicy: ...

class DecisionStrategy:
    def books(self) -> tuple[BookSpec, ...]:  # 默认 (BookSpec("main", 1.0),)
        ...
    def select_candidates(self, ctx: StrategyContext) -> list[dict[str, Any]] | None:
        ...  # 默认 None；引擎从不自动调用
```

- `serialize_environment` 的字段为上面全部环境字段；cost 包含 commission_bps、fixed_fee、min_commission、stamp_duty_bps、slippage_bps、lot_size、allow_fractional。books、sdk_defaults、策略元信息不得混入持久环境。
- 当前 `ExecutionPolicy` 的 books 校验继续适用：非空、BookSpec、唯一 book_id、正权重、总权重不超过 1。不在引擎中重新推导或覆盖策略的 books。
- `BacktestEngine.run` 保留现有参数名和单一路径，但必须给出完整 `execution_policy`；缺省或 None 清晰报错，绝不读全局配置或 get_settings。
- 传入完整 policy 时，当前策略 `books()` 必须与 policy.books 一致；不一致报明确 `strategy_books_changed` 错误，不静默改任一方。顺序也作为声明的一部分保留。
- loader、源码保存/校验与直接 engine 入口均拒绝仍声明 execution_policy 的策略，返回迁移提示，不能“接受但忽略”。SDK 不再提供 execution_policy / execution_param_keys 作为策略接口。
- 默认 `on_bar` 兼容可以继续；不强制每份策略写空回调，也不强制所有 helper 同名。None 表示未启用选股，空列表表示本次无候选，二者均不产生自动清仓。

### 2. 固定费用与旧 policy

`TradeCost.fixed_fee: float = 0.0`，单位为账户货币/每次实际成交。库层字段默认 0 保护旧构造者；统一新环境显式设为 5。

对非零成交金额：`fixed_fee + max(abs(amount) * applicable_rate / 10000, min_commission)`；零成交返回 0。

- 无日期表时，买费率=commission_bps，卖费率=commission_bps+stamp_duty_bps。
- 有日期表时，沿用当前按日期选 buy_bps/sell_bps 的规则，只替换比例费率；fixed_fee 与 minimum 仍叠加。日期表之前的行为沿用现有实现。
- 固定费和 minimum 均非负有限数；不得把 NaN/Infinity 写进配置。lot_size 必须为正整数且排除 bool；allow_fractional 必须真 bool。
- 现金可买量同步扣除 fixed_fee：金额上限 `min((cash-fixed_fee)/(1+rate/10000), cash-fixed_fee-min_commission)`，非正返回 0，再应用现有整手/碎股及浮点最终校验。实际撮合仍调用统一费用函数。
- 一笔逻辑订单发生两次实际 fill，则收两次固定费；target 父订单本身不扣费，各实际子成交扣费；拒绝/等待/过期/撤单不扣费。
- 继续接受旧 canonical schema-v2 cost 的六个字段；仅允许缺失新增 fixed_fee，并解释为 0。其他未知/缺失字段仍严格拒绝。新序列化始终写 fixed_fee；不升级一套新的历史系统。
- 原历史 policy/hash 不变；新派生记录可以规范化写入 fixed_fee=0。完整显式历史 policy 不受当前默认 fixed_fee=5 影响。

### 3. 默认配置与 API

- 运行配置路径 `config/engine_environment.json`，以项目根解析，不取决于 cwd；不放进 Git 或源码发布包。可跟踪 `config/engine_environment.example.json` 说明格式。
- 未创建该文件时使用本计划的单一 factory 默认；GET/prepare 不为此写文件。无效已有配置明确报错，不用静默 fallback 掩盖损坏。
- PUT 对完整环境校验成功后原子写入，再返回生效值；失败时原文件保持不变。测试通过临时路径/路径函数替身隔离真实配置。
- 原 settings.toml/secrets.json、token 和 scheduler 路径不改。
- `GET /settings/engine-environment` 返回 `{"environment": <完整环境>, "source": "stored" | "factory"}`。
- `PUT /settings/engine-environment` 接收 `{"environment": <完整环境>}`，返回同样形状且 source=stored。禁止写 books/策略字段；model_id/model_version/零滑点仍只能为现行受支持值。
- `/backtest/prepare` 和 `/backtest/run` 共用 `prepare_run_settings`；CLI/兼容 HTTP/同步/排队提交均经过该解析器。
- 没有 execution_policy 时：读取统一默认环境，应用 engine_overrides，取得 strategy.books，再组合完整 policy。覆盖只接受原白名单与新增 cost.fixed_fee，不接受 books。
- 有 execution_policy 时：严格解析它，取得完整保存环境；不读取全局默认、不调用旧策略方法；校验 books 与当前声明一致。它与 engine_overrides 继续互斥。
- prepare 仍输出当前 request、strategy source_hash、requirements 和完整 execution_policy；去掉 execution_param_keys。如确有迁移，另返回 `notices: [{"code":"legacy_execution_params_removed","fields":[...],"message":"..."}]`。
- 实际 run 冻结的是已解析完整 policy；队列执行期间修改全局默认不得影响已排队任务。全局配置不需要再造版本实体或与 submission_id 耦合。

### 4. 旧参数与旧源码的迁移边界

- 新策略参数必须是决策参数；两份现行策略移除 cost_bps / cost_model 及 execution_param_keys / execution_policy。
- 对已知迁移的 `0AMV_multidx`、`b1-gate-v5`，旧 params 中这些已退役费用字段仅在请求同时拥有完整有效 execution_policy 时允许移除，并返回明确 notice；保存环境是唯一依据，不能由字段值推导环境。
- 缺少完整 policy 时，带这些字段的请求明确报错并提示使用引擎设置；不猜测 cost_model=real/flat 的默认、不按 key 补环境。
- 迁移只处理上述两份策略已经删除且本来就是环境的字段。其他业务未知参数照常报错，不能用“只保留当前 defaults 的交集”静默丢弃。
- 将参数迁移抽成单一纯函数供 prepare 和 replay 使用；函数输入包含 params、当前策略已声明参数、明确的迁移身份与完整 policy 是否有效，返回 clean params 与 notices。不要在 JS 和后端各写一份费用转换表。
- replay 在用旧 params 验证新源码之前应用同一迁移。保存的 policy 仍参与解析与 books 检查；inspect 必须区分“源码已退役”“费用字段可迁移”“books 已变化”“policy 不受支持”，不把所有失败都标为 legacy engine。
- 重放现行源码仍按原规则报告 source/data drift，要求原有相应权限；旧归档源码声明 execution_policy 的路径明确不支持继续执行。原源码 artifact 不改写；不能偷偷运行其旧环境方法。

### 5. B1 数量归一化接口

由后端提供只读 `StrategyContext` 方法，其实现使用本次 engine 的 cost，不额外引入配置或订单协议：

```python
def normalize_quantity(
    self,
    quantity: float,
    *,
    available_quantity: float | None = None,
    below_minimum: Literal["skip", "all"] = "skip",
    allow_full_exit: bool = True,
) -> float: ...
```

- 输入为非负有限数；available_quantity 是可选上限；`below_minimum="all"` 必须提供上限。
- 使用引擎现有 round_lots；取整后为 0 时 skip 返回 0，all 返回 available_quantity。正数量达到上限时，允许全清则返回上限（全清可包含尾股），不允许全清则返回 0。
- 不检查现金、行情、T1 可卖量，不提交订单，不改账本；这只是环境对业务目标数量的归一化。最终成交仍由既有撮合器决定。
- B1 `_fractional_lot(ctx,q,f)` 用 `normalize_quantity(q*f, available_quantity=q, below_minimum="all")`。
- B1 `_amv_half_trim(ctx,q)` 用 `normalize_quantity(q*0.5, available_quantity=q, allow_full_exit=False)`。
- B1 `_slot_trim_quantity(ctx,slot,q)` 用 `normalize_quantity(slot/3, available_quantity=q, below_minimum="all")`。
- B1 `_queue_readd` 的 needed 用 `normalize_quantity(max(0, slot-current))`，结果 <=0 不下单。
- 策略保留比例、“可清空/只减不清”的决定；100 股常量及环境取整从策略消失。相同显式 100 股环境下的意图和成交必须保持；其他 lot/fractional 环境应自然采用其规则。

### 6. 模板与候选

- 唯一模板：`app/strategy_runtime/templates/decision_strategy.py.txt`；服务函数置 `app/strategy_runtime/template.py`，校验 key 后生成源码，不存成活动策略。
- `GET /strategies/template/source?key=<合法key>` 返回 `{"key": "...", "source": "..."}`，路由须在 `/strategies/{key}` 前注册。
- 保留当前“新建为未保存、不主动交易的草稿”行为。模板头用中文完整说明：这是待用户填写的决策骨架；默认无选股、无入退场、main 分账，不生成订单；示例如何填写思路、范围与数据、候选、入场、退出止损、仓位分账、timing/tif、冲突与未成交反馈、参数单位。
- 源码主体统一展示元信息/决策参数、requirements、可选 select_candidates、on_open/on_close、on_order/on_fill 与 helper 区；示例命令注明 timing/tif，默认保持无交易；不引入策略费用或环境定义。
- 文档引用这份模板路径和 API，不再复制整份模板源码到 JS 或另一份 Markdown。
- B1 的候选函数可抽取现有读取/筛选/排序阶段，但不能下单、随机改变排序或重置业务状态；随机抽样仍在决策阶段按原 `Random(f"{seed}:{trade_date}")` 与 free slots 执行。原 readd 使用的原始候选 codes 语义保留，不把过滤后的入场候选误用于 readd。原有正成交量、当日有效收盘等候选资格条件作为业务筛选保留；环境的 missing/zero-volume 设置控制已提交订单撮合，不会强迫策略选择不满足自身条件的股票。
- 0AMV 的固定组合不必虚构候选函数；数据、峰值、退出优先级及当日卖出后次开盘再进的原规则保留。

## 文件 ownership 与依赖

| Owner | 独占范围 | 对外依赖 |
| --- | --- | --- |
| Luna backend | `app/backtest/` 必要修改及新 environment.py；`app/strategy_runtime/loader.py`、新 template.py/templates 文件；`app/api/routes/settings.py`、strategy_library.py、backtest_execution.py；环境 example JSON；除下列两组例外外所有相关 Python 测试 | 先交付上述接口；不编辑活动策略、JS/HTML/CSS、发布脚本或 .gitignore。 |
| Luna frontend | `app/web/static/app.js`、index.html、styles.css；`tests/*.cjs` 相关文件；`tests/test_static_frontend.py` | 使用已锁定 GET/PUT 环境与模板 API；不得硬编码环境种子或复制模板。 |
| Luna strategies | `strategies/0AMV_multidx.py`、b1-gate-v5.py；旧 AMV 按字节移入 archive；`tests/test_migrated_amv_portfolio.py`、test_migrated_b1_gate.py、test_amv_latest_data.py、新 test_strategy_environment_parity.py、测试专用 before 基线；`docs/architecture/strategy-authoring.md`、contracts.md、execution-policy.md、single-backtest-engine.md 相关部分 | 等 books/normalize_quantity 接口明确后改源码；测试显式 policy；不编辑后端 SDK/loader 或 UI。 |
| 协调者 root | `.gitignore`、`scripts/operations/source_release.py`、`tests/test_source_release.py`、smoke_ui/发布版本/manifest/部署运维文档；最终集成和环境种子部署 | 按线上实际文件构建候选及发布；只有 root 可上传、跑远端 Python/生产 smoke、部署。 |

后端负责 `tests/test_single_engine_integration.py` 与 `tests/test_strategy_runtime.py` 中活动策略身份和 SDK 变化；前端负责 `.cjs` 里的旧文件路径；策略执行者不并发修改这些文件。其他测试因显式 policy 要求失败时，由既定 owner 修复，不通过修改测试期待掩盖业务变化。

## 实施任务

### Task A — 后端基础、明确兼容与模板 API

- [ ] 为 fixed_fee、旧 schema-v2 缺字段、现金边界、新环境持久化/解析、books 归属与拒绝旧策略方法写针对性测试。
- [ ] 修改 costs.py/orders.py 与必要 execution_model.py 调用，确保固定费只随实际成交记账；旧 fixed_fee=0 测试继续成立。
- [ ] 添加 environment.py 和配置接口；prepare 改为环境装配；engine 禁止缺省/策略 fallback，验证 books；移除旧 SDK/元数据接口。
- [ ] 添加 normalize_quantity 只读能力，覆盖 100 股、非 100 股、允许碎股、全清尾股与只减不清。
- [ ] 统一旧费用参数迁移，接入 replay 的提前验证和错误信息；保持原快照、幂等、冻结、进度和停止流程。
- [ ] 添加单一模板与模板 API，生成后能通过 loader 校验；不创建活动文件。
- [ ] 更新后端拥有的旧 SDK fixture 与测试调用：显式环境、books()；不能让 test helper 再调用 strategy.execution_policy 来取默认。
- [ ] 交付给协调者远端测试清单与 Node 无关的静态检查结果；如本机不能跑 Python，明确标注未执行。

### Task B — 设置页、回测环境与历史复用

- [ ] 在设置页增加独立引擎环境区和加载/保存行为；保留原 token/scheduler 设置；两处 UI 都可编辑固定费用（元/每次成交）与 minimum（元），说明二者差异和费用表覆盖比例费率的规则。
- [ ] 环境表单由同一套投影/校验/序列化 helper 使用；全局保存只更新默认配置，回测表单修改只影响当前运行。
- [ ] 将按 strategy key 的环境草稿改成单份当前运行环境，切换策略只刷新决策参数、requirements、books 与 source hash；不得恢复某策略的旧专属环境。
- [ ] 新回测/明确“载入统一默认”从后端获取；未修改的环境可随主动刷新采用当前默认；已有用户覆盖或历史恢复的完整环境不得被后台 prepare 或全局保存覆盖。
- [ ] 历史恢复完整保存环境，旧 fixed_fee 缺省明确当 0；所有字段（包括空费率表、0、false）保持。未知模型/不完整环境应明确说明无法完整复用；不能声称恢复成功后用当前默认替代。
- [ ] 旧费用字段交给明确迁移边界处理并展示 notice；未知业务参数不能通过 compatibleStrategyParams 静默丢弃。历史仍采用当前源码并给出已有源码变化提示；books 不匹配展示后端具体原因。
- [ ] `newStrategy` 改为异步获取模板，失败显示错误且不覆盖原草稿；请求竞争按现有 selection version 防护；移除 JS STRATEGY_TEMPLATE 副本。
- [ ] 保持三块设置、保存配置并运行、source hash 409 不自动重复提交、任务 receipt、progress/stop/retry 与历史复用链路。
- [ ] 执行所有相关 Node 测试，更新 test_static_frontend.py 的结构断言交协调者验证。

### Task C — 仅重构线上两份策略与规范

- [ ] 核对 before 文件哈希；从这些文件开始，不从 Git 旧 AMV 副本重新生成。先保留不参与发现的测试基线，再移动已删除的旧活动 AMV 至 archive。
- [ ] 两份文件加入完整中文逻辑说明并按模板结构组织；保留 key/label、所有决策默认、条件优先级、orders/fills 状态迁移。
- [ ] 移除 TradeCost/ExecutionPolicy、cost 参数、环境声明；0AMV 的原书本逻辑改成 books()：none 使用原 sleeves，daily 使用 main；B1 用 main。
- [ ] B1 改用 normalize_quantity 归一化，保持 full/partial 合并、cancel_requested、AMV快减/分段减仓、white readd 反馈顺序；可抽 select_candidates 但不能移动调用时点或改 readd 候选含义。
- [ ] 迁移现有策略测试到新活动身份和显式环境；将既有“fee defaults 来自 strategy”的测试换成业务参数不含费用、books 正确、业务规则一致的测试。
- [ ] 增加 before/after 对照：相同显式 policy 与相同 EngineData/资金/业务 params，比较订单意图、生命周期、成交、费用、开放持仓与逐日净值；详见下列矩阵。
- [ ] 更新 strategy-authoring.md 和现行架构契约，引用模板唯一来源；不重写 history/ 下历史设计，不复制第二份模板。

### Task D — 协调者集成、候选验证与发布

- [ ] .gitignore 放行 0AMV/B1，忽略实际 engine_environment.json；源码 release allowlist/manifest 按实际线上状态处理，运行配置不得进入源码包。旧 Git AMV 必须不在新活动发布内容。
- [ ] 检查所有 owner 文件无冲突，相关 Python 测试调用已显式给 policy；模板、API、UI 字段 fixed_fee 一致。
- [ ] 上传隔离候选目录，执行相关 Python 测试后完整套件；检查 Node 全套和源码发布保护测试。
- [ ] 单独建立用户确认的实际默认环境文件；若已有线上文件，先核对内容再按本任务确认值更新，不能随源码包覆盖其他配置。
- [ ] 用候选服务验证策略目录仅有两份现行策略、新建模板、设置持久化、prepare/run/full-history reuse/409、后台排队/进度/停止。发布前再核对线上两份源码未发生未纳入修改。
- [ ] 验证后按现有授权部署；保留原 source/history artifacts，核对生产环境与新快照费用；更新运维记录和最终结果说明。

## 验收矩阵

| 类别 | 必须观察的行为 |
| --- | --- |
| 全局默认 | 两个不同策略及一个新模板，未传覆盖时环境字段完全相同；仅 books 可由策略不同。统一默认是 T1/100/不碎股/fixed5/rate0.8。 |
| 默认独立性 | 修改默认 JSON 后，新 prepare 生效；已冻结 task、已有历史完整 policy 不变；直接 engine 缺 policy 报错；没有 strategy.key→环境映射。 |
| 固定费用 | 10000 元成交为 5.8 元；100000 元为 13 元；零成交为 0；双向相同基础公式；minimum 与日期表组合按公式；现金 1005.08、price10、lot100 可买100，略少不足则不能；更多现金不能因固定费遗漏而透支。 |
| 历史费用 | 旧六字段 schema-v2 恢复 fixed_fee=0，minimum 原语义不变；新记录全量保存 fixed_fee。原记录/源码文件/hash 的字节不变。 |
| 覆盖与校验 | 0、false、空 fee_schedule 均可覆盖；未知环境字段、books 覆盖、负/非有限费用、非法整手类型、非零滑点被拒绝；写配置失败不破坏旧文件。 |
| 策略边界 | 运行/校验/保存带 execution_policy 的源码明确拒绝，方法计数/抛错哨兵证明不调用；策略 books 与显式 policy 冲突明确报错。 |
| 旧参数 | 有完整历史 policy 的已迁移两策略移除费用字段并发 notice；缺 policy 明确失败；未知业务参数失败且不被前端吞掉。 |
| 数量归一化 | 100 股环境 q100 的半减 skip=0；q100 比例减且 below_minimum=all 得100；q300 三分之一得100；非100手数和 fractional 不再按100硬取整；只减不清返回0时无交易。 |
| 0AMV parity | 独立 sleeves 和 daily 两模式；entry、amv_stop、two_day、MA next_open、峰值 same_close、冲突优先级、同日退出再进、blocked/expired 反馈，显式同环境逐单逐日一致。 |
| B1 parity | gate、原排序+seed抽样、ST/MV过滤、AMV full/trim/fast、stop_pending、shadow分段、white trim/readd、full覆盖partial、未成交/部分成交反馈，显式100股环境逐单逐日一致。 |
| 候选 | select_candidates 不下单；调用时点由策略控制；未启用与空候选区分，空候选不会导致自动清仓；B1 readd 不误用不同过滤集合。 |
| UI | 设置页持久保存与回测当次修改独立；切策略不切环境；历史 fixed0 不因全局fixed5漂移；模板来自API且校验/保存/运行链路正常；费用不残留策略隐藏参数。 |
| 非回归 | 同 submission_id 原请求重复返回原任务、不重新加载新默认/源码；不同原请求冲突仍失败；持久失败不submit；409不重试；progress/stop/retry保持。 |
| 发布 | 新活动源码恰为0AMV/B1；不恢复旧副本、不覆盖数据/历史/secrets；真实环境配置不进源码包。 |

Parity 的 before 源码是测试专用原文，不通过新 loader 执行旧环境方法：测试先建立明确 policy，再用仅供测试的 DecisionStrategy 包装对象委托原实例的 requirements/决策/反馈回调，单独提供 books()，不公开也不调用原 execution_policy；业务 params 保留原文。此包装只存在测试，不是生产兼容入口。before/after 都用同一引擎、同一 policy。固定费用=0 的旧显式环境检查纯重构；再用用户新默认检查两边在相同新成本下相等。0AMV 额外保留其旧 T0/fractional 环境的对照。B1 必须至少在显式100股环境保持严格 parity；非100手数用新环境规则独立验收，不能宣称旧硬编码模型在不同整手环境本来就一致。

协调者已在旧候选代码上保存三个真实数据基线至候选目录 `runtime/strategy-boundary-parity-before`：B1 2024 年一季度十只有交易股票（24 笔成交）、0AMV 全年（46 笔）、0AMV 单指数（18 笔）。原请求包含源码与显式 policy；后续由协调者用相同数据和 policy 比较完整订单、成交与净值，不能只比较成交笔数。

Node 本机验证命令：

```powershell
node --test tests/test_backtest_run_settings.cjs tests/test_backtest_history_rehydration.cjs tests/test_strategy_source_editor.cjs tests/test_backtest_async_tasks.cjs tests/test_single_engine_results.cjs tests/test_maintenance_replay_boundary.cjs tests/test_consolidation_runtime.cjs
```

协调者在隔离候选根目录执行（解释器路径先确认有效）：

```text
/home/qbw-user/quant-venv/bin/python -m pytest -q tests/test_engine_environment.py tests/test_strategy_template.py tests/test_execution_policy.py tests/test_single_engine_costs.py tests/test_backtest_run_settings.py tests/test_strategy_runtime.py tests/test_single_engine_integration.py tests/test_migrated_amv_portfolio.py tests/test_migrated_b1_gate.py tests/test_strategy_environment_parity.py tests/test_source_release.py -p no:cacheprovider
/home/qbw-user/quant-venv/bin/python -m pytest -q tests -p no:cacheprovider
```

新测试文件由上表 owner 创建，具体测试函数按行为组织；若现有文件已覆盖同一行为可扩展原测试，但不要跨 ownership 并发编辑。当前计划阶段仅作源码核对，尚未声称任何实现或测试通过。

