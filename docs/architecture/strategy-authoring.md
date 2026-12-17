# 策略源码编写

策略源码只描述交易决策与组合结构。根目录 `strategies/<key>.py` 中的源码是可编辑版本；统一草稿由 `app/strategy_runtime/templates/decision_strategy.py.txt` 提供，使用 `GET /strategies/template/source?key=<合法key>` 获取。不要把模板复制到前端或其他文档，也不要把未保存草稿写成活动策略。

## 从想法到完整策略

先把研究问题写成可验证的条件，再决定哪些组件可以直接复用，哪些需要新写。每个组件只处理自己的输入和输出。完整策略在 `strategies/<key>.py` 明确组合关系、数据需求、调用顺序、冲突优先级及成交反馈。

| 阶段 | 目录 | 本项目的例子 |
| --- | --- | --- |
| 市场择时 | `strategies/blocks/market/` | `amv.py` 判断开关闸，`opening_bias.py` 判断首次开闸的规模，`valuation.py` 用 PE、PE TTM、PB 判断准入 |
| 标的池 | `strategies/blocks/universe/` | 指数研究、代表 ETF、历史成分股、行业和按日期生效的名单 |
| 标的筛选 | `strategies/blocks/selection/` | B1 候选、指数均线、排序抽样 |
| 持仓管理 | `strategies/blocks/portfolio/` | `entry/` 买入、`holding/` 持有、`exit/` 退出、`allocation/` 仓位和轮动 |

### 用历史标的池和估值构建决策

在 `requirements()` 中声明数据，按需要组合。以下例子以沪深 300 的估值判断市场，以两个指数成分的并集与申万电子行业的交集作为选股范围。估值基准无需加入可交易范围。

```python
from app.backtest.data import BarRequest, DataRequirements, PoolRequest

def requirements(self):
    return DataRequirements(
        universe="all_a", bars=BarRequest(("close",), lookback=60),
        valuation_indices=("000300.SH",),
        pools=(PoolRequest("focus", "(members:000300.SH | members:000905.SH) & sw:801080.SI", "weekly"),),
    )

def market_timing(self, ctx):
    row = ctx.valuation("000300.SH")
    return bool(row and row.pe_ttm and 0 < row.pe_ttm <= self.params["pe_max"])

def direction(self, ctx, market):
    return ctx.universe("focus")
```

示例需要在参数中声明 `pe_max`。正式策略还应说明数据有效期。现有两份策略复用 `ValuationGate`，可选择静态 PE、滚动 PE、PB 或两项同时满足。默认关闭。开启后只限制新仓和信号补仓，已有仓位继续按原规则持有、调仓或退出。阈值只属于策略。其他基本面指标仍可按 `FeatureRequest`、`FinancialRequest` 声明，通过带可见时间的横截面或历史序列交给择时组件。

- `ctx.universe(name)` 返回不可变集合，元素是带资产类型的代码。传 `as_of` 可回看本次模拟中已经历的日期。空集表示无人入选，不能降级为全市场。
- `on_universe_changed(ctx, change)` 可在开盘撮合前处理 `added` 与 `removed`。回调中所有池均已切换到本期。`ctx.universe_change(name)` 无变化时返回 `None`。持仓和挂单的处理由主策略决定。
- `members:000300.SH` 查询指数成分，`sw:801080.SI` 查询申万行业，`tracking:000300.SH` 查询已核对的代表 ETF。支持 `all:stock`、`all:etf`、`all:index` 和单标的代码。运算符 `&`、`-` 同级且先于 `|`，可用括号指定顺序。成员资格与本地行情覆盖相互独立，实际交易仍须在已声明的行情范围内。
- 按日、周、月更新对应 `daily`、`weekly`、`monthly`，首次取模拟首日快照。仅在策略有信号时选股，可以直接在信号分支内查询。旧版 `direction` 导入保留兼容，新增组件存入 `universe`。

[数据覆盖、版本及时间口径](contracts.md#历史标的池与基本面时间规则) 属于通用执行契约。

### 增加和替换一个买点

假设已有候选池，只想试验「当日收盘高于昨日收盘才准买」。在 `strategies/blocks/portfolio/entry/close_up.py` 单独实现这个函数即可。

```python
def allow_entry(ctx, asset):
    bars = ctx.history(asset, bars=2)
    if len(bars) < 2 or str(bars.iloc[-1]["trade_date"]) != ctx.trade_date:
        return False
    return bool(bars.iloc[-1]["close"] > bars.iloc[-2]["close"])
```

1. 先用上涨、平盘、下跌、当日停牌和历史不足的样本单独测试这个函数。
2. 在策略仓库另存 B1 副本。在主文件顶部用 `from strategies.blocks.portfolio.entry.close_up import allow_entry` 替换原买点导入。在策略的 `allow_entry` 中调用 `allow_entry(ctx, row["asset"])`。
3. 移除副本中原买点的 `ENTRY_MA` 控件和 `entry_ma` 参数、校验及回看窗口引用，保留其他组件需要的预热长度。另存产生的参数字典也要同步。检查新买和补仓都经过新买点，持有与退出逻辑仍然独立。
4. 如果只改买点，使用同一日期、复权、资金、执行环境和抽样种子比较新旧回测。记录所有主动改变的交易规则。

可复用组件在自己的文件定义 `Controls`，由主文件中的 `compose` 按顺序汇总默认值和前端字段。同名参数会提示冲突。组件的运行状态应在每次策略实例化时创建。是否补回、退出和入场同时触发的顺序等由主策略明确决定。例如何时优先执行峰值止损，见 `0AMV_multidx.py` 的 `manage_positions`。

### 导入、快照和发布

使用合法的 Python 模块名，在文件顶部用绝对路径 `from strategies.blocks.<路径> import <名称>` 明确导入。支持别名和组件之间的依赖。不要用星号、动态导入、相对导入或在函数中临时加载其他组件。四个目录的 `__init__.py` 保留原有副本的导入入口。下划线开头的文件提供内部公共函数。

`loader.available_blocks()` 按目录列出模块，不执行模块代码。回测时递归保存实际导入的依赖，每个依赖只打包一次，循环依赖会报告路径。修改共享组件会影响所有引用它的策略以后的运行。要对比新旧逻辑，应先新建组件文件，只修改实验副本的引用。历史运行仍使用当时的快照。

新建文件后不需要在加载器或发布工具登记名称。正式部署时将新增的 Python 文件纳入受管源码清单，仍须校验版本、测试并演练回滚。前端策略仓库继续编辑完整策略，组件源码目前在文件目录中维护。

### 手写、辅助起草与独立复核

手写模板和未来的辅助起草共用 `SourceDraft`。接口见 `app/strategy_runtime/authoring.py`。本版本没有接入模型、联网调用或自动改写。

- `DraftAssistant.propose` 接收研究目标、当前草稿和选用的组件，返回可编辑草稿。草稿可以是新组件，也可以是完整策略。
- `loader.prepare_review` 只解析可编辑主文件和它静态引用的本地组件，保留源码、调用者显式提供的参数与执行假设。准备材料无需运行策略。已有的策略校验会执行 Python 源码，不能把它当作不受信任代码的隔离环境。
- `StrategyReviewer.review` 只返回风险或冲突清单。每条包含定位、触发条件、影响、现有处理规则、建议和待确认的问题。规则不明确时明确标记，交由研究者裁决。例如减仓与补仓同日出现，应明确当日是否允许买回、何时重新检查入场资格。
- 研究者确认后自行采用建议，重新校验、保存和回测。起草与复核均不授予修改文件或发起回测的权限。

## 策略与环境的边界

策略实现 `DecisionStrategy`，声明 `key`、`label`、业务 `default_params`、`requirements()` 和 `books()`。`books()` 返回有序 `tuple[BookSpec, ...]`，描述策略逻辑分账；它不定义费用、结算、整手、缺少行情或期末处理。低层 `BacktestEngine.run` 必须收到完整 `execution_policy`；prepare/run 服务先解析引擎默认环境或历史保存环境，再应用当次覆盖，最后组合策略 books。

费用参数属于引擎环境。不要在策略参数、源码元数据或方法中声明 `TradeCost`、`ExecutionPolicy`、`execution_policy`、`execution_param_keys`、`cost_bps` 或 `cost_model`。历史请求中的旧费用字段只由后端迁移边界处理，不能据此推导新环境。

## 建议源码顺序

1. 使用完整中文模块说明写清楚本策略的数据来源、可选候选、决策回调、反馈状态和 helper 职责。
2. 声明 key、label、只影响决策的默认参数和任何明确退役的业务参数。
3. 在 `requirements()` 声明决策所需数据；不要在策略中加载本地行情文件或自建回测循环。
4. 如需候选读取，实现只读 `select_candidates(ctx)`。它可返回 `None` 表示不启用，也可返回空列表表示本次没有候选。引擎不会自动调用；策略应在原有决策位置显式调用。候选筛选不得下单、改状态或自动清仓。
5. 在 `on_open` / `on_close`（或兼容的 `on_bar`）中根据点时可见数据形成订单意图，并为每个意图明确 timing 与 TIF。仓位分账通过 `book_id` 指向已声明的 book。
6. 在 `on_order` / `on_fill` 中依真实订单生命周期更新待处理状态、持仓阶段和成交后的业务反馈。不能把未成交意图当作已经发生的交易。
7. 将纯计算放入 helpers；费用撮合、账户、数量成交与现金约束留给统一执行环境和引擎。

## 策略上下文

`StrategyContext` 提供按事件阶段限制的历史、序列、特征、名单和持仓视图，以及 `buy`、`sell`、`target_weights`、撤单和止损意图接口。读取数据应服从 `requirements()` 与当前可见日期。`normalize_quantity(quantity, *, available_quantity=None, below_minimum="skip", allow_full_exit=True)` 可按本次环境规则归一化策略的目标数量；它不提交订单、不检查现金或可卖量、不改账本，最终成交仍由撮合器确定。

`same_open` / `same_close` / `next_open` / `next_close` 表示执行阶段，不代表真实日内成交。`DAY` 与 `GTC` 的等待和过期由统一引擎执行。策略自行决定信号何时成立、何时取消、部分减仓是否允许清仓，以及成交后如何更新状态。

## 按需取数与增量计算

策略决定观察哪些标的、何时检查候选、何时停止维护某个指标。引擎按当前事件提供行情、处理订单和估值。没有持仓的标的仍可在声明范围内通过 `ctx.price(asset)` 查询。读取价格不会让引擎自动为它选股、下单或长期维护指标。

`ctx.history(asset, bars=None, *, after=None)` 返回独立的日线表，日期按升序排列。传入上次已处理的交易日 `after` 后，只返回晚于该日且不晚于 `ctx.as_of` 的记录。若还指定了 `bars`，再从结果尾部取相应行数。开盘和盘中最多看到上一交易日的完整日线，收盘才能读到当天。没有新增行情时不推进指标，也不重复计算上次的记录。

首次启用递归指标时，使用本轮回测已裁剪的完整可见历史初始化，包含策略声明的预热区间。以后用 `ctx.history(asset, after=last_date)` 顺序补齐期间所有行情。不要仅取最近若干天重新初始化 EMA。释放状态后再次启用时，沿用同一历史起点重建。预热期间只更新数值，不生成订单，也不累计持仓后的止损确认天数。

通用滚动和递归计算放在 `app/backtest/indicators.py`。窗口长度、组合公式、观察范围、触发条件和成交后的状态转换保留在策略源码内。指标状态只在当前回测实例中有效。候选结果面板和表达式筛选各自独立，策略可按需调用任一接口。

## 声明行情、每日指标和多期财报

策略在 `requirements()` 中根据本轮参数声明依赖。仅为开关已启用的条件添加数据请求。策略决定何时选股、排名和换仓，数据层按声明提供当时可见的值，引擎负责事件时点、撮合和账户。

```python
from app.backtest.data import BarRequest, DataRequirements, FeatureRequest, FinancialRequest

def requirements(self):
    datasets = [FeatureRequest("daily_basic", ("pe_ttm", "pb"), lookback=1)]
    if self.params["use_roe"]:
        datasets.append(FinancialRequest(("roe", "revenue"), periods=12))
    return DataRequirements(
        universe="all_a",
        bars=BarRequest(("close", "volume"), lookback=60),
        datasets=tuple(datasets),
    )

def select_candidates(self, ctx):
    values = ctx.cross_section("daily_basic")
    candidates = values.loc[values["pe_ttm"].between(0, 15), "asset"].tolist()
    if self.params["use_roe"]:
        reports = ctx.cross_section("financials", candidates)
        candidates = reports.loc[reports["roe"] > 10, "asset"].tolist()
    return candidates
```

- `BarRequest.lookback` 是回测开始前保留的有效日线根数。进入回测后仍保留完整可见前缀，供 EMA 等递归指标初始化。行情查询返回日期及声明字段。撮合所需 OHLC、可用成交量和复权因子由数据层另取。未指定 `bars` 的旧策略继续按 `warmup_bars` 预热。独立序列沿用 `warmup_bars`。
- `ctx.histories(keys, bars=2)` 批量读取行情，返回以标准资产标识为键的字典。全部 A 股模式先扫描各股交易日期，按需读取价格，允许在空仓、停牌或切换股票时保留正确的全市场日历。固定组合直接读取指定资产。
- `FeatureRequest.lookback` 限制每次返回的可见观察数，独立于行情预热。使用 `ctx.feature_history("daily_basic", key)` 查历史，`ctx.feature("daily_basic", key)` 查最新一条。每日指标开盘时最多看至前一交易日。声明的每日数值字段也可用于 `ctx.screen("pe_ttm < 15")`。旧式 `features=("daily_basic",)` 仍读取整张表，不能同时用两种方式声明同一数据集。
- `ctx.cross_section(name, assets=None)` 返回每个标的最新可见的一行，省略没有可见记录的标的。传入候选列表时按首次出现顺序去重，空列表返回空表。省略范围时查询本轮声明范围，混合股票与指数的组合应传入股票子集。成分筛选、缺失值处理和排名规则由策略决定。
- `ctx.feature_history("financials", key)` 按报告期升序返回至多 `periods` 个不同报告期，各期只保留当时已可见的最高修订号。使用回调时点判断可见性，保留周末、停牌和预热窗口之前披露的历史版本。

### 财报数据接入约定

本地读取器使用 `data/stock/financials/code=<股票代码>/data.parquet`。每个版本保存完整字段值，保留全部历史版本。必要字段如下。

| 字段 | 含义 |
|---|---|
| `report_period` | 报告期末日，格式 YYYYMMDD |
| `available_date` | 按实际披露时间确定的首个可用日期，格式 YYYYMMDD |
| `available_phase` | `open` 从开盘起可见，`close` 从收盘起可见 |
| `revision` | 同一报告期递增的整数版本号，和报告期共同唯一 |
| 声明的业务字段 | 例如 `roe`、`revenue`，单位和财务口径随数据源明确记录 |

数据接入方应把盘后公告映射到下次可用开盘。仅有公告日期且缺少时刻时，采用下一交易日开盘的保守口径。严禁用报告期末日向过去回填。季度报表采集、字段单位转换和公告时间映射需要在上游完成。缺少已请求文件或列会报错，尚未披露的报告则返回空记录。每轮按实际查询缓存投影列，按需文件在准备和读取时校验版本，避免同一轮混用不同数据版本。

新增数据源在 `app/market/input_providers` 注册 `dataset` 提供器，按 `app/backtest/data.py` 的 `Dataset` 接口实现历史和截面查询。不要在引擎内按策略名称写分支。

## 当前线上策略

- `0AMV_multidx`：`requirements()` 声明 sleeves 对应的仓库日线与 AMV 序列；固定组合默认全部通过，可用 `selection_ma` 对入场候选增加均线条件。收盘 AMV 入场条件为单日涨幅达到 `entry_threshold`，或两日合计达到它且当日达到 `entry_floor`。退出顺序为 AMV 单日跌幅阈值、两日跌幅阈值、AMV 均线跌破；另以持有期间最高已观察收盘价计算 `peak_stop`。AMV 单日/两日和峰值止损在 `same_close` 卖出，均线退出通常 `next_open`；若均线退出与峰值止损同时满足，该标的按峰值止损 `same_close`。全都显式使用 `DAY`。`none` 为 sleeve 独立分账；`daily` 在 `main` 分账提交完整目标权重。当日有实际退出成交后，重新入场/组合目标延到 `next_open`。各规则与参数说明见主文件引用的组件。
- `b1-gate-v5`：`requirements()` 声明 AMV、仓库日线、B1 名单及按参数需要的 ST/流通市值特征。只读候选按分数降序、代码升序，要求当日收盘价和成交量为正，涨跌幅落在闭区间 [−2%, +2%] 内，并按设置检查 ST 与流通市值。补仓复用完整的入场检查，当日卖出或减仓的标的不得当日补回。gate 打开后按 `max_positions`、持仓及待入场槽位和 `Random(f"{seed}:{trade_date}")` 抽样，新入场使用 `same_close`、`DAY`。AMV 全退出高于个股退出；个股止损须连续两次收盘超过亏损阈值才确认，随后按代码顺序检查可选放量跌、影线阶段减仓、白线两日减仓、黄线两日全退和持有期限。AMV `full` 模式全退；`trim` 模式可按 `amv_stop` 全退或按 AMV 均线半减；`amv_fast_ma` 是独立的一次性收盘半减。普通个股退出和分段减仓为 `same_close`，AMV full exit 由 `amv_exit_timing` 映射到 `next_open` / `next_close`；当 `amv_liquidate=true` 时，宽兼容开关 `amv_crash_same_day` 会把任一 AMV 退出改成 `same_close` 全退。white 减仓成交并重新满足入场条件后，才允许按原槽位补仓。目标比例按运行环境归一：shadow/white 减仓在不足一手时可全清，AMV 半减不允许因取整而全清。订单都用 `DAY`。详细的状态转换和阈值见持仓管理组件。

### 参数单位速查

AMV 的 `entry_threshold`、`entry_floor`、`amv_stop`、`two_day_exit`、`two_day_floor` 是以百分数值表示的 AMV 变化（例如 `2.0` 表示 2%）；`peak_stop=0.03` 是比例值，表示从最高持有收盘回撤 3%。`ma_window` 是 AMV 均线交易日数，`sleeves` 是归一化相对权重，`rebalance` 为 `none` / `daily`。

B1 的 `min_gain` 是期限内最低涨幅：持仓未曾达到此值，且期限到达时仍低于此值，才触发期限退出。`hold_days` 按 AMV 日期序列计算交易日；默认 999 仍是 999 个交易日，`hold_days_enabled=false` 可以显式关闭期限退出。`stop_loss`、`big_drop`、AMV gate 阈值及 `shadow_range_min` / `shadow_shadow_min` 是百分数值；`mv_min` / `mv_max` 的单位是亿元，`mv_max` 留空表示无上限。`shadow_bear_trim`、`shadow_body_ratio`、`shadow_high_ratio` 在源码中是 0 到 1 的比例，界面以百分数输入；`big_vol_mult`、`shadow_vol_mult` 是成交量倍数。布尔参数包括 `exclude_st`、`white_trim`、`readd_on_signal`、`shadow_exit` 和 `amv_liquidate`；`amv_exit_mode` 为 `full` / `trim`，`amv_exit_timing` 为 `open` / `close`，`amv_crash_same_day` 是广义同日全退开关。0AMV 的三个指数权重分别编辑，输入为百分数且单个权重允许为 0。

策略可以在类级 `description` 和 `ui` 中提供列表简介及参数展示元数据。`ui.parameters` 按参数 key 声明 `label`、`unit`、`group`、`type`、`options`、`description`、`step`、`min`、`max` 和可选的 `scale`。下拉选项使用 `{value, label}`；`scale: 100` 表示界面输入乘以 100 后对应源码值，用于比例转百分数。`type: "weights"` 配合选项列表可以把一个逗号分隔的比例字符串显示成多个百分比输入。元数据仅影响显示和序列化，实际参数仍按 `default_params` 的值类型传入策略。

候选、信号与成交的回归测试使用显式完整环境，不调用策略环境方法。before 源码只在测试专用夹具中用于同环境决策对照，不作为运行时兼容入口。
