# 回测三块设置与整体保存实施计划

> 本计划由 Astra 只读分析现行实现后给出；两个 Luna 按文件所有权并行实施，root 负责集成、线上策略元数据、浏览器验收和发布。不再启动额外角色。

**目标：** 回测表单分成通用设置、策略设置、引擎设置；一次“保存配置并运行”在后台执行前持久化全部有效设置与源码身份；现有历史“复用参数”恢复三块。

**架构：** 保留现有单一 /backtest/run → BacktestExecutionService → adapter → BacktestEngine 链路。共享一个轻量设置解析器给只读 prepare、提交冻结及同步 adapter 使用；完整 ExecutionPolicy schema-v2 和现有快照 envelope 保持兼容。不新增独立配置、版本或任务列表。

**环境：** 独立工作树受本地写权限限制，实际开发位于 D:/Desktop/qbw，分支 codex/run-settings-local-20261209；已部署 main 基线保留为 60f82c5 / qbw-release-20261209e。本地 Windows 可运行 Node，后端 pytest 在 root 指定隔离 candidate 执行；不得把未运行的检查报告为通过。

## 已验证的依据与约束

- app/backtest/execution.py:149 的 submit 目前先保存原始 task，再只冻结源码；有效参数和 policy 直到 adapter 才解析。新逻辑必须在 executor.submit 前持久化完整有效设置。
- app/backtest/adapters.py:141 的 normalized_request 没有 execution_policy，尽管 create_run_snapshot 会另存 policy.value。
- app/web/static/app.js:3834 的 reuseHistoryRecord 只读 request；恢复的参数只进入高级 JSON，可见控件仍显示当前默认值。collectParams 再让 JSON 覆盖可见控件。
- app/backtest/orders.py:209 的 serializer 是唯一完整 policy 序列化入口；保留 snapshot.policy={value,hash}，result.payload.execution_policy 是结果中的唯一 policy 键。
- app/backtest/engine.py:1298：费率表按交易日选最新生效行，买卖率是各自总费率；第一行之前回退基础 commission/stamp；所有费率仍受 min_commission 约束。
- AMV 的 books 由 sleeves/rebalance 推导；B1 有 real/flat 两种旧费用默认。撮合层不能知道策略名称。
- 买卖时机、TIF、止损依据、仓位与分账声明归策略。引擎仅执行环境假设；daily_ohlc_exact v1 保持日线开/收盘价格成交、零价格滑点、不支持真实日内。

## 两个 Luna 的所有权

| 负责人 | 文件和职责 |
| --- | --- |
| 后端 Luna | 新 app/backtest/run_settings.py（或等价单一解析模块）；app/api/routes/backtest_execution.py、app/backtest/adapters.py、app/backtest/execution.py；必要时 app/backtest/commands.py、app/strategy_runtime/snapshots.py；app/strategy_runtime/loader.py；strategies/amv_v5_portfolio_a27767.py、strategies/b1-gate-v5.py；除 tests/test_static_frontend.py 外的 .py 测试；docs/architecture/execution-policy.md |
| 前端 Luna | app/web/static/app.js、index.html、styles.css，必要时 consolidation.js；所有 .cjs 测试及 tests/test_static_frontend.py |
| root | 线上 0AMV_multidx 源码仅补费用键声明并保留最新源码名称、默认参数；静态资源缓存版本；集成、浏览器验收、部署 |
| Astra | 仅本计划文件；后续按协调者请求复核 |

各执行者不独占仓库，不回滚他人改动，不越界修改对方文件。接口 fixture 可先固定后并行实现。无需改撮合算法、订单生命周期、行情 provider 或历史 replay 核心语义。

## 字段边界与费用

1. 通用设置：开始/结束日期、初始资金、复权。空日期保持既有“取本地起点/最新”含义。
2. 策略设置：选择策略、标的、当前源码声明的决策参数。books 及权重只读展示于策略块，由本次策略参数和源码推导，不作为 engine_overrides 输入。订单 timing/TIF 和止损规则不提供引擎级覆盖。
3. 引擎可编辑字段：cost.commission_bps、min_commission、stamp_duty_bps、lot_size、allow_fractional；fee_schedule；insufficient_cash、settlement、missing_bar、zero_volume、missing_volume、terminal。
4. 引擎只读说明：model_id/model_version、daily 频率、零 slippage、SDK 默认 timing/TIF 的说明、OHLC 止损与整日成交量代理假设。不能提供虚假的日内/滑点选项。
5. engine_overrides 严格拒绝 books、schema、model、sdk_defaults、assumptions、slippage 及未知字段；cost 子字段也限定。复用现有 policy 构造/serializer 校验，不重复建设验证框架。
6. 两份受管源码声明 execution_param_keys：AMV 为 cost_bps；B1 为 cost_bps、cost_model。loader/prepare 返回该列表。元数据只用于编辑归属，不让 engine 按策略名分支；未声明的自定义源码同名参数仍正常归策略。
7. 声明的旧费用参数保留在源码、有效 params 和历史快照，用于无 overrides 的旧调用与费用初始默认。回测表单不再在策略控件/高级 JSON 中编辑它们；内部保留原值，引擎有效费用是唯一可编辑入口。自定义引擎费用不需要伪造旧 cost_model 或反向猜测旧参数值。
8. 基础费率/分日期费率两种 UI 模式。分日期模式提供可编辑表格（生效日期、买入 bps、卖出 bps），允许增删行。fee_schedule=[] 明确清空历史表，不能回落默认表。日期按 YYYYMMDD 保存，严格升序且不重复。
9. 分日期表的买卖费率覆盖适用日期基础 commission/stamp，不叠加。基础费率仍可编辑，标明“首条生效日前适用”；min_commission 始终适用。数值 0、false、空数组必须原样保留。

## 固定 HTTP 契约

新增 POST /backtest/prepare 为无持久化的轻量预览：

请求沿用现有运行输入：
- strategy: {name?, source?, params}
- universe、start_date?、end_date?、initial_cash?、adjust?
- engine_overrides?，内容仅为上述可编辑投影。
- 完整 execution_policy 仍可作为兼容输入，和 engine_overrides 互斥。

响应形状：
```json
{
  "request": {
    "strategy": {"key": "key", "name": "key", "params": {}},
    "universe": [],
    "start_date": null,
    "end_date": null,
    "initial_cash": 1000000.0,
    "adjust": "qfq",
    "execution_policy": {}
  },
  "strategy": {
    "key": "key",
    "label": "label",
    "source_hash": "sha256-hex",
    "execution_param_keys": ["cost_bps"]
  },
  "requirements": {"universe": "explicit", "assets": []},
  "execution_policy": {}
}
```
execution_policy 为完整 canonical schema-v2，request.execution_policy 与顶层 execution_policy 相同；上面的空对象仅表示省略已有固定 schema 字段。request.strategy.params、费用和环境默认均已解析；universe 为实际范围解析后的标的。prepare 不建 task/backtest/source snapshot 文件，不取行情、不运行 engine。常规参数错误使用当前项目 400/422 规范，不发明第二套错误容器。

运行仍提交 POST /backtest/run：
- 原有 strategy/标的/通用字段；
- engine_overrides 为 UI 当前完整可编辑投影（API 可接受部分投影；缺省字段继承策略 policy）；
- expected_source_hash 为最后有效 prepare 响应的源码 hash；
- background=true、persist=true、submission_id 沿用现行幂等流程。

expected_source_hash 对旧调用可选。UI 总是带该值；提交在冻结所读的同一份 source 上校验，过期返回 HTTP 409 与 code=strategy_source_changed。前端刷新预览并说明源码已变，保留用户输入，不自动再次提交。prepare 本身用于获取当前源码，不绑定旧 hash。

完整 execution_policy 输入保留原有行为用于兼容、冻结命令和 replay，不强制调用 strategy.execution_policy。已有测试明确要求显式 policy 可绕过该方法。新 UI 只发送 engine_overrides，因此 UI 路径的 books 总由当前策略声明。

## 后端实施顺序

- [x] 提炼单一设置解析逻辑：读取并校验同一份源码、实例化有效参数、取得 requirements、scope 与策略 policy、合并环境覆盖、输出完整序列化 policy 和有效 request。prepare 和实际 run 共用。
- [x] 添加 execution_param_keys 元数据返回与只读 prepare 路由；加入 expected_source_hash 和互斥检查。
- [x] submit 先按原始请求 fingerprint 做幂等查重；重复成功/失败/排队请求直接返回原 task，不重新读现行源码。
- [x] 查重后冻结源码、完整 params、实际 scope、完整 policy。以已冻结数据建立持久 task，保存完成后才 executor.submit。源码 artifact 使用现有内容 hash/source_ref 机制。
- [x] 推荐 task.input_snapshot.request_snapshot 保存现有 create_run_snapshot 格式，submission_fingerprint 保留原始请求 hash；公开快照不写原始 source。submission 可沿既有结构保留兼容投影，但历史恢复优先 canonical request_snapshot。
- [x] 不增加独立配置实体。冻结解析失败仍可保存现有 failed task 及错误（当前测试依赖该语义），不得启动 executor；持久化失败不得进入执行器。
- [x] 冻结命令交给现有 adapter 时携带完整 params/source/policy，移除已消费的 engine_overrides/hash guard，避免排队后重新覆盖默认。必要的内部 dataclass/字段留给实现者选择，不能让客户端自报“已冻结”绕过校验。
- [x] adapter 的 normalized_request 增加完整 execution_policy。保存 request.execution_policy == snapshot.policy.value == result.payload.execution_policy；hash 使用同一 serializer。行情加载后仅正常补足 provenance，不改已冻结设置。
- [x] 同步 run/inline source/CLI 与 replay 保持同一引擎路径；不用新增撮合实现。已有取消、幂等、重启中断语义保持。

## 前端实施顺序

- [x] 重组同一表单为三块。策略选择与标的放策略块；按钮“保存配置并运行”；不新增配置列表、单独保存各块、任务面板或原始大 JSON 引擎编辑器。
- [x] 建立统一当前表单草稿，显式区分参数值、兼容费用参数、引擎设置。所有可见控件与高级策略 JSON 共享同一值源。可使用“应用 JSON”把值写回控件，或同步更新；不保留隐藏 JSON 覆盖可见输入的行为。
- [x] 选择策略/参数变动触发 prepare；按请求序号/草稿标识忽略过时响应。只保存有效预览 hash。引擎手动修改不能被后续默认预览覆盖；策略切换分别保存/恢复草稿，不能串入另一策略的参数、费用表。
- [x] 提交时收集三块的同一草稿并完成预览校验，现有 startBacktestTask 只提交一次。保存提交 body 的不可变副本，原 submission_id 重试该副本；网络重试不得重采当前表单或隐式新建任务。
- [x] 正常预览可用时显示源码 hash 身份与策略只读 books；结果展示有效 policy。保存失败保留草稿，不出现“已保存”成功提示。
- [x] 复用历史走一个共享 rehydrate helper；task 终态行也可从 request_snapshot 恢复，特别覆盖排队取消/重启中断而没有 backtest_id 的记录。仍使用既有历史行，不增列表。
- [x] 策略页“运行”至少继续经过同一后端冻结链路；不要让新 backtestBody 意外把另一个所选策略的引擎草稿注入 inline source。若入口转到三块回测表单，保留当前 editor source/日期/标的，勿悄悄执行另一份源码。

## 历史复用规则

1. 优先 snapshot.request 的通用/策略输入；policy 优先 snapshot.policy.value，再兼容 request.execution_policy，必要时 result.payload.execution_policy。新格式深等，旧格式分存也必须恢复。
2. params 恢复到可见控件与统一草稿；空字符串/0/false/[]按存在性判断，不能使用真假值替代缺省。已知退休 amv_path/calendar_path 仅在当前源码未声明时按既有规则去除，其他不兼容参数明确报告而非静默删。
3. 从完整历史 policy 提取环境投影，包括整张费用表、lot_size/fractional 和六项枚举。不可把整份旧 books 当引擎输入。
4. 复用调用当前源码 prepare；源码 hash 不同明确提示“当前源码已变化，本次为新运行”。若 books/requirements 因源码变化不同，显示当前值与变更说明，不能声称完整精确复现；精确复现继续走已有 replay 能力和 drift 检查。
5. 有历史 request 但无支持的完整 policy：恢复已知通用/策略字段，重新准备当前引擎默认并显著说明“旧记录未保存完整引擎设置，已载入当前默认”。不伪称恢复了旧费用、时机或环境。
6. 无可用 request 或当前策略已删除：明确错误，保留原表单，不修改历史结果。未知 model/schema 保持可查看，不静默把旧模型投射到当前模型。
7. 历史数据不可变；所有复用生成新快照，不回写原记录。

## 关键验收

后端必须验证：
- prepare 不创建任务/历史、不调用行情 preparer/engine，参数变化能改变 AMV books 等声明。
- engine_overrides 合并保留策略 books；禁改字段/未知值拒绝；0/false/[]有效；完整 execution_policy 原接口及 replay 回归通过。
- 改 commission、minimum、stamp、lots、fractional、费用表及六项枚举，结果和两份快照深等；表清空、首条生效日前回退与最低费含义正确。
- executor 启动前持久 task 已包含全部有效设置和 source hash/ref；队列等待时改源码/默认/表单，执行仍用提交时冻结值。
- 同 submission_id 同请求重试只一任务；不同请求409；持久化失败不执行；失败任务、取消、重启中断可见且不丢设置。
- hash过期409无任务执行；相同source+params的prepare和最终冻结policy一致；旧客户端无hash仍有效。

前端必须验证：
- 三块渲染、费用参数不重复；费用表可编辑增删，min_commission等零值可提交。
- 历史已有 schema2但request缺policy仍全部恢复；可见参数同步；编辑可见字段不被旧JSON覆盖。
- 复用后立即运行 body 与恢复值一致；只改一个字段，其余设置保留。
- 旧记录缺policy、源码变更、已删除策略、超前model版本均明确呈现，不伪称恢复。
- AMV/B1切换不串草稿；反复prepare的过时响应不覆盖当前策略/当前引擎修改。
- 409刷新preview且不自动重投；现有submission重试使用原完整body；task-only终态复用完整设置。
- editor运行、另存源码、历史结果和已有停止/恢复流程不受破坏。

建议验证命令：Node 运行新增 test_backtest_run_settings.cjs，以及 test_backtest_history_rehydration.cjs、test_backtest_async_tasks.cjs、test_strategy_source_editor.cjs、test_single_engine_results.cjs；后端隔离环境 pytest 运行新设置测试、test_backtest_execution_service.py、test_backtest_run_api.py、test_single_engine_integration.py、test_backtest_async_replay.py、test_execution_policy.py。root 最后在浏览器对 AMV/B1/0AMV_multidx 各走保存运行、历史恢复、改一项重跑；现场观察实际三块及费用表。

## 风险与不做事项

- 增加源码元数据会改变受管源码 hash，已有精确回放的源码 drift 必须诚实报告；不改历史证据，线上 0AMV_multidx 仅 root 在最新源码上补声明。
- prepare 会执行既有 Python loader/策略构造，但不运行 callbacks 或取行情。复用现有信任边界，不扩建沙箱系统。
- 默认解析提前可能使现有 mock 测试需要补真实 fixture；保持测试验证原有幂等/失败/取消语义，不能为了测试缩回只冻结源码。
- 新表单费用覆盖与历史 params 中旧费用 seed 不同是兼容设计：运行有效费用以 policy 唯一确定。UI 不把兼容 seed 当当前费用展示。
- 不做配置版本产品、单独draft列表、provider重构、真实日内、非零价格滑点或策略分支撮合。

## 实施与验收记录

- 后端隔离候选全量 pytest：728 passed；最终前端静态检查：8 passed。Node 的 7 个 CJS 套件及语法检查通过。
- AMV、线上 0AMV 副本、B1 子集均通过实际 HTTP prepare/保存/异步运行；提交前 task 快照、历史 request、policy 和结果中的有效执行配置一致。重复提交复用同一任务，过期源码返回 409 且不创建任务。
- 浏览器实际完成 0AMV 与 B1 的三块恢复、修改、保存运行和再次恢复。资金 1234567、零费用、关闭碎股、单指数权重及环境枚举均保持原值。日期费率表完成实际运行。
- 浏览器发现并修复旧资金步长限制、空日期费率模式被预览重置、首次目录重复加载覆盖历史选择、费率表刷新丢失焦点。最终复验通过。
- 实验仅写入隔离候选结果目录。发布使用受管源码清单和内容摘要核验，线上 0AMV 仅增加费用字段归属元数据，保留其用户名称、参数和策略逻辑。

