# A 股数据底座与市值因子接入设计

## 1. 背景

当前系统已经完成以下能力：

- 本地 parquet 行情存储：`stock_basic`、交易日历、单只股票日线。
- `DataPreparationService`：对单资产或小股票池按需补齐行情。
- `UniverseService`：支持 `manual` 和 `all_a.local_data_only=true` 的股票池解析。
- `FactorRegistry` / `FactorEngine`：支持基础行情字段、窗口因子和指标库因子。
- 条件选股前端：支持因子模板、因子预览和动态字段结果表。

当前主要缺口：

- `total_mv`、`circ_mv` 等市值因子仍是 `unavailable`。
- 没有 Tushare `daily_basic` 数据接入。
- `all_a` 只能基于已有本地日线文件运行，不能主动准备全市场数据。
- 数据管理页只能展示基础状态，不能发起或查看全 A 数据覆盖情况。
- 选股和回测无法可靠判断“某个日期全 A 数据是否足够完整”。

下一阶段应先补齐 A 股数据底座，而不是继续增加策略逻辑。否则真实策略使用市值、成交额、板块、涨跌幅组合选股时，会因为数据缺失或口径不清而产生不可解释结果。

## 2. 目标

第一阶段目标：

1. 接入 `daily_basic` 数据源，并存储为本地 parquet。
2. 将 `total_mv`、`circ_mv` 从 `unavailable` 改为可用因子。
3. 增加全 A 数据覆盖率检查，明确哪些股票已有日线、哪些已有 daily basic。
4. 增加显式的全 A 数据同步入口，不允许选股或回测请求隐式触发全市场同步。
5. 扩展数据管理 API 和前端工作区，展示数据目录、基础表状态、覆盖率和最近同步结果。
6. 保持个人本地使用的轻量方案：不引入数据库、不引入分布式队列、不做多用户权限。

## 3. 非目标

第一阶段不做：

- 分钟级数据。
- 前复权/后复权行情重算。
- 财务报表因子、估值因子历史回填之外的复杂财务指标。
- 因子缓存表。
- 增量索引数据库。
- 多进程任务队列、Celery、Redis。
- 自动定时任务守护进程。
- 全市场分钟级或 Tick 数据。
- 在线 Python 策略编辑器。

## 4. 核心原则

### 4.1 同步必须显式触发

全 A 同步可能涉及数千只股票和大量 Tushare 请求。第一阶段必须禁止以下行为：

```text
用户点击条件选股
-> 后端发现 all_a 数据不全
-> 自动同步几千只股票
```

正确行为：

```text
数据管理页或 CLI 显式执行全 A 数据准备
-> 写入本地 parquet
-> 选股和回测只读取本地数据
```

### 4.2 数据状态要先可见，再参与策略

使用者必须能在网页上看到：

- `stock_basic` 是否存在。
- 交易日历是否存在。
- 日线覆盖了多少只股票。
- daily basic 覆盖了多少只股票。
- 当前可用于全 A 选股的股票数量。
- 最近一次同步的范围、结果和错误。

如果没有这些可见状态，选股结果会难以解释。

### 4.3 daily basic 与日线分开存储

日线行情和 daily basic 属于不同数据集：

- 日线负责 OHLCV、成交额、涨跌幅。
- daily basic 负责市值、换手率、估值等截面基础字段。

不要把 daily basic 字段混入 `stock/daily/code=.../data.parquet`。分开存储能避免字段来源混乱，也方便后续单独检查覆盖率。

### 4.4 选股日期使用精确交易日

本阶段延续因子设计中的严格日期策略：

- `trade_date` 必须是本地存在行情的交易日。
- 不自动回退到前一交易日。
- daily basic 因子读取同一 `trade_date` 的 daily basic 行。
- 如果某股票当日缺 daily basic，则该股票对应市值字段为 `None`，并写 warning；如果策略显式请求市值过滤，`None` 会自然过滤掉。

## 5. 关键实现约束

1. 全市场 `daily_basic` 同步优先按 `trade_date` 拉取全市场截面，不按 `ts_code` 逐只股票循环。
2. 单股票 `daily_basic` 同步保留 `ts_code + start_date/end_date` 方式，用于补齐小范围或排查单票数据。
3. `daily_basic` 写入默认执行 upsert：按 `trade_date` 去重，新数据覆盖同日期旧数据；只有 `overwrite=True` 才整文件替换。
4. `_normalize_daily_basic()` 必须在写入边界统一单位：`total_mv` / `circ_mv` 转为元，`total_share` / `float_share` / `free_share` 转为股。
5. `/data/status` 默认只做轻量文件数量统计；带 `start_date/end_date` 或 `trade_date` 时才做范围或截面覆盖率检查。
6. `/screener/run` 和 `/factors/preview` 只有在请求 daily basic 类因子时才读取 daily basic 数据。
7. `total_mv` / `circ_mv` 因子必须命中 `trade_date` 当日记录，不自动前向填充。
8. Web 端第一阶段不默认开放全 A 长区间同步；长区间全市场同步优先走 CLI。
9. Tushare 错误必须区分 `token_missing`、`permission_denied`、`rate_limited`、`empty_response`、`network_error`。
10. 同步结果必须记录 `dataset`、`asset` 或 `trade_date`、`error_type`、`message`。

## 6. 数据集设计

### 6.1 stock_basic

现有路径：

```text
data/stock/basic/data.parquet
```

现有字段：

```text
ts_code
symbol
name
area
industry
market
list_date
```

本阶段可保留现有字段。后续如果要精确识别 ST，可扩展数据源或增加额外字段，但不阻塞当前阶段。

### 6.2 trade_calendar

现有路径：

```text
data/stock/trade_cal/exchange=SSE/data.parquet
```

本阶段继续使用 SSE 交易日历作为 A 股交易日判断来源。后续如要更严谨支持北交所差异，可扩展 SZSE/BSE 日历，但第一阶段不做。

### 6.3 stock daily

现有路径：

```text
data/stock/daily/code=000001.SZ/data.parquet
```

字段单位在因子层统一：

- Tushare `vol`：手，因子/API 层转换为股。
- Tushare `amount`：千元，因子/API 层转换为元。
- Tushare `pct_chg`：百分数，因子/API 层转换为小数收益率。

### 6.4 stock daily basic

新增路径：

```text
data/stock/daily_basic/code=000001.SZ/data.parquet
```

第一阶段建议字段：

```text
ts_code
trade_date
turnover_rate
turnover_rate_f
volume_ratio
pe
pe_ttm
pb
ps
ps_ttm
dv_ratio
dv_ttm
total_share
float_share
free_share
total_mv
circ_mv
```

字段单位约定：

- `total_mv`：元。Tushare 返回万元，`_normalize_daily_basic()` 写入前统一乘以 10000。
- `circ_mv`：元。Tushare 返回万元，`_normalize_daily_basic()` 写入前统一乘以 10000。
- `total_share`：股。Tushare 返回万股，`_normalize_daily_basic()` 写入前统一乘以 10000。
- `float_share`：股。Tushare 返回万股，`_normalize_daily_basic()` 写入前统一乘以 10000。
- `free_share`：股。Tushare 返回万股，`_normalize_daily_basic()` 写入前统一乘以 10000。
- `turnover_rate`：百分数。第一阶段保留原始百分数，后续如用于收益率类计算再单独定义。
- `dv_ratio`：百分数。
- `pe`、`pb`、`ps` 等估值倍数按原始倍数保存。

为避免重复转换或漏转换，daily basic 的字段单位必须在存储层归一化，因子层只读取已归一化后的值。

## 7. 存储服务调整

### 7.1 MarketDataStore

新增方法：

```python
def daily_basic_path(self, code: str) -> Path:
    return self.base_dir / "stock" / "daily_basic" / f"code={code}" / "data.parquet"

def write_daily_basic(self, data: pd.DataFrame, *, code: str, overwrite: bool = False) -> Path:
    ...

def upsert_daily_basic_batch(self, data: pd.DataFrame, *, overwrite: bool = False) -> BatchWriteResult:
    ...

def has_daily_basic(self, code: str) -> bool:
    return self.daily_basic_path(code).exists()
```

`write_daily_basic()` 语义：

- `overwrite=False`：读取旧文件后与新数据合并，按 `trade_date` 去重，`keep="last"`，并按 `trade_date` 升序保存。
- `overwrite=True`：替换该 `code` 的整个 daily basic 文件。
- 文件不存在时直接写入。
- 写入前必须调用 `_normalize_daily_basic()`，保证日期、数值类型和单位一致。

`upsert_daily_basic_batch()` 用于全市场按日同步后的批量落盘：

- 输入数据必须包含 `ts_code` 和 `trade_date`。
- Store 按 `ts_code` 分组，复用 `write_daily_basic(..., overwrite=False)` 写入各自 `code=.../data.parquet`。
- 分组和 upsert 逻辑放在 Store 层，避免 FullMarketSyncService 中散落文件写入细节。

### 7.2 DailyBasicService

新增 daily basic 查询封装，避免 `FactorEngine` 直接承担 parquet 查询和缺失判断：

```python
class DailyBasicService:
    def load_for_assets(
        self,
        *,
        assets: list[AssetRef],
        trade_date: str,
        fields: list[str],
    ) -> DailyBasicSnapshot:
        ...

    def load_history(
        self,
        *,
        code: str,
        start_date: str | None = None,
        end_date: str | None = None,
        fields: list[str] | None = None,
    ) -> pd.DataFrame:
        ...
```

规则：

- `load_for_assets()` 只返回精确命中 `trade_date` 的截面数据。
- 某股票缺文件或缺当日记录时返回空值并记录 warning，不做前向填充。
- 如果没有请求 daily basic 类因子，上层不得调用该服务。

### 7.3 DuckDBMarketData

新增查询：

```python
def daily_basic(
    self,
    *,
    code: str,
    start_date: str | None = None,
    end_date: str | None = None,
    fields: list[str] | None = None,
) -> pd.DataFrame:
    ...
```

语义：

- 不存在文件时返回空 DataFrame。
- 字段不存在时抛出明确 `ValueError`。
- 按 `trade_date` 排序。

## 8. 同步服务设计

### 8.1 Provider 扩展

`MarketDataProvider` 增加：

```python
def fetch_stock_daily_basic(
    self,
    *,
    ts_code: str,
    start_date: str | None = None,
    end_date: str | None = None,
    fields: str = ...,
) -> pd.DataFrame:
    ...

def fetch_daily_basic_by_trade_date(
    self,
    *,
    trade_date: str,
    fields: str = ...,
) -> pd.DataFrame:
    ...
```

`TushareProvider` 使用 `daily_basic` 接口实现。全市场同步必须优先调用 `fetch_daily_basic_by_trade_date()`；`fetch_stock_daily_basic()` 只用于单票补齐。

### 8.2 单股票 daily basic 同步

新增：

```python
def sync_stock_daily_basic(
    provider: MarketDataProvider,
    store: MarketDataStore,
    *,
    ts_code: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> SyncResult:
    ...
```

同步前做字段归一化：

- `trade_date` 转字符串。
- 如果存在重复 `trade_date`，按 `trade_date` 去重并保留最后一行。
- `total_mv` / `circ_mv` 从万元转换为元。
- `total_share` / `float_share` / `free_share` 从万股转换为股。

### 8.3 全 A daily basic 按日同步

全市场 daily basic 使用交易日循环：

```text
trade_calendar -> open dates
-> fetch_daily_basic_by_trade_date(trade_date)
-> _normalize_daily_basic()
-> upsert_daily_basic_batch()
```

理由：

- A 股股票数通常数千只，一年交易日约 240 个。
- `daily_basic` 支持按 `trade_date` 返回全市场截面，单次可覆盖当天大部分或全部股票。
- 按交易日同步天然适配条件选股的截面因子需求，也便于检查“某日 daily basic 可用股票数”。

### 8.4 全 A 批量同步服务

新增服务：

```python
class FullMarketSyncService:
    def sync(
        self,
        request: FullMarketSyncRequest,
    ) -> FullMarketSyncResult:
        ...
```

请求模型：

```python
class FullMarketSyncRequest(BaseModel):
    start_date: DateText
    end_date: DateText
    datasets: list[Literal["daily", "daily_basic"]] = ["daily_basic"]
    universe: UniverseDefinition = UniverseDefinition(type="all_a", local_data_only=False, max_universe_size=6000)
    overwrite: bool = False
    max_assets: int = Field(default=6000, ge=1, le=6000)
    dry_run: bool = False
```

实际资产上限：

```text
effective_max_assets = min(universe.max_universe_size, request.max_assets)
```

默认 `datasets=["daily_basic"]`，先打通市值因子需要的截面数据。全 A 长区间日线同步比 daily basic 更重，第一阶段不作为默认同步目标。

返回模型：

```python
class FullMarketSyncResult(BaseModel):
    start_date: str
    end_date: str
    requested_assets: int
    synced_assets: int
    failed_assets: int
    skipped_assets: int
    datasets: list[str]
    errors: list[dict[str, str]]
```

第一阶段同步执行，不引入异步队列。长区间全市场同步优先提供 CLI；Web API 只允许小范围显式同步，例如单数据集、短日期范围或 `max_assets <= 200` 的请求。

### 8.5 请求节流与失败策略

第一阶段采用简单策略：

- `daily_basic` 全市场同步按交易日循环。
- `daily` 全市场同步可暂时沿用按股票循环，但不作为第一阶段默认 Web 能力。
- 单只股票失败不终止整体任务，记录到 `errors`。
- 连续失败超过阈值时停止，例如 `max_consecutive_failures=20`。
- 不做自动重试，避免 Tushare 积分或频控问题被放大。
- 不在日志中输出 token。

## 9. 覆盖率与数据状态

### 9.1 Coverage 计算

新增服务：

```python
class DataCoverageService:
    def stock_coverage(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        trade_date: str | None = None,
    ) -> StockCoverage:
        ...
```

返回：

```python
class StockCoverage(BaseModel):
    stock_basic_exists: bool
    trade_calendar_exists: bool
    stock_basic_count: int
    daily_file_count: int
    daily_basic_file_count: int
    daily_range_ready_count: int
    daily_basic_range_ready_count: int
    daily_exact_date_ready_count: int | None = None
    daily_basic_exact_date_ready_count: int | None = None
    start_date: str | None
    end_date: str | None
    trade_date: str | None = None
    warnings: list[str]
```

三类状态必须分开：

- 文件存在：只统计 parquet 文件数量，适合数据管理页快速展示。
- 日期范围覆盖：检查 `start_date ~ end_date` 是否覆盖，服务于回测。
- 精确交易日可用：检查指定 `trade_date` 是否存在记录，服务于条件选股和 daily basic 截面因子。

性能约束：

- `/data/status` 不带日期参数时，只做轻量文件数量统计，不逐个打开数千个 parquet 文件。
- 带 `start_date/end_date` 时才执行范围覆盖检查。
- 带 `trade_date` 时才执行截面覆盖检查。

### 9.2 数据管理 API

扩展：

```http
GET /data/status
GET /data/status?start_date=20240101&end_date=20260702
GET /data/status?trade_date=20260702
```

新增字段：

```json
{
  "daily_basic_count": 123,
  "daily_file_count": 123,
  "stock_basic_count": 5000,
  "daily_range_ready_count": 120,
  "daily_basic_range_ready_count": 120,
  "daily_exact_date_ready_count": null,
  "daily_basic_exact_date_ready_count": null
}
```

第一阶段不默认开放大规模网页同步。可后续新增：

```http
POST /data/sync/full-market
```

第一阶段约束：

- CLI 支持 full-market 长区间同步。
- Web API 只允许小范围同步，例如 `max_assets <= 200` 或单日全 A daily basic。
- 数据管理页第一版展示状态和最近结果，不默认放“一键全 A 长区间同步”按钮。

后续引入任务记录、进度轮询和可取消任务后，再把长区间全市场同步提升为网页能力。

2026-07-07 阶段评估结论：

- 暂不新增 `/data/sync/full-market` Web API。
- 当前网页只开放单日全 A `daily_basic` 同步，满足市值因子和条件选股截面数据的最小闭环。
- 长区间全市场同步继续优先走 CLI，避免同步 HTTP 请求长时间阻塞、重复点击和无进度反馈。
- 后续如果要开放网页全市场同步，先实现任务记录、进度查询、取消任务、最大资产数量限制和最近同步结果持久化。

## 10. 因子接入

### 10.1 FactorRegistry 调整

将以下因子从 `unavailable` 改为 `stable`：

```text
total_mv
circ_mv
```

新增可选因子：

```text
turnover_rate
pe
pb
ps
```

第一阶段至少实现 `total_mv` 和 `circ_mv`。估值和换手率可以注册但不暴露到前端模板，避免一次性扩大测试范围。

### 10.2 因子计算器调整

新增 daily basic 因子计算器，避免把市值字段逻辑直接写进 `FactorEngine` 主流程：

```text
app/factors/calculators.py
  MarketFactorCalculator
  WindowFactorCalculator
  IndicatorFactorCalculator
  DailyBasicFactorCalculator
```

`DailyBasicFactorCalculator` 负责：

- `total_mv`
- `circ_mv`
- `turnover_rate`
- `pe`
- `pb`
- `ps`

`FactorEngine.calculate()` 可以接收已由 `DailyBasicService` 准备好的截面数据：

```python
def calculate(
    self,
    *,
    trade_date: str,
    assets: list[AssetRef],
    factor_requests: list[FactorRequest],
    market_data: dict[str, pd.DataFrame],
    daily_basic_data: dict[str, pd.DataFrame] | None = None,
) -> FactorResult:
    ...
```

规则：

- daily basic 因子只读取 `trade_date` 当日及之前数据。
- 对 `total_mv`、`circ_mv`，第一阶段必须命中 `trade_date` 当日记录；没有当日记录则输出 `None` 并 warning。
- 不自动用前一日市值填充，避免截面日期不一致。
- 输出单位为元。

### 10.3 Screener API 调整

当请求中包含 daily basic 因子时：

- `/screener/run` 通过 `DailyBasicService` 查询对应股票的 daily basic 数据。
- `/factors/preview` 同样查询。
- 缺失 daily basic 文件时不抛错，单股票字段为 `None` 并写 warning。
- 如果请求全 A 且所有股票都缺 daily basic，返回 400，提示先同步 daily basic。
- 如果请求不包含 `total_mv`、`circ_mv`、`turnover_rate`、`pe`、`pb`、`ps` 等 daily basic 因子，则不得查询 daily basic，也不得产生 daily basic 缺失 warning。

## 11. 前端数据管理页

当前已有数据管理工作区，但展示较弱。下一阶段补充：

- 数据目录。
- `stock_basic` 状态。
- SSE 交易日历状态。
- 日线文件数量。
- daily basic 文件数量。
- 日线范围覆盖股票数。
- daily basic 范围覆盖股票数。
- 指定交易日 daily basic 可用股票数。
- 最近一次同步结果。

第一阶段按钮：

```text
同步股票基础信息
同步交易日历
同步某日全 A daily basic
刷新数据状态
```

长区间“同步全 A 日线”和“同步全 A daily basic”第一阶段优先放 CLI，不默认放在网页按钮中。数据管理页可展示 CLI 建议命令和最近同步结果。

## 12. 错误处理

### 12.1 请求错误

返回 400 / 422：

- 日期格式错误。
- `start_date > end_date`。
- 未配置 Tushare token。
- 请求全 A 同步但缺少 `stock_basic`。
- 请求资产数量超过系统上限。
- 请求未知数据集。

### 12.2 Tushare 错误分类

Provider 层需要把 Tushare 错误规整为可识别类型：

```text
token_missing
permission_denied
rate_limited
empty_response
network_error
unknown_provider_error
```

示例：

```json
{
  "trade_date": "20260702",
  "dataset": "daily_basic",
  "error_type": "rate_limited",
  "message": "Tushare request rate limited"
}
```

权限不足和频控不能只表现为“空数据”，否则用户无法区分是没有行情、没有权限，还是请求被限流。

### 12.3 单资产同步错误

不中断整体任务：

- 某股票 Tushare 返回空。
- 某股票请求失败。
- 某股票写入 parquet 失败。

记录到 `errors`：

```json
{
  "asset": "stock:000001.SZ",
  "dataset": "daily_basic",
  "error_type": "empty_response",
  "message": "..."
}
```

### 12.4 数据缺失 warning

因子计算时：

- 某股票缺 daily basic 文件：warning。
- 某股票 `trade_date` 无 daily basic：warning。
- 字段值为 NaN：输出 null。

## 13. 测试策略

### 13.1 存储层

- `daily_basic_path()` 生成正确路径。
- `write_daily_basic()` 在文件不存在时写入 parquet。
- `write_daily_basic(overwrite=False)` 合并旧数据和新数据，同 `trade_date` 新数据覆盖旧数据。
- `write_daily_basic(overwrite=True)` 整文件替换。
- `upsert_daily_basic_batch()` 按 `ts_code` 分组写入多个 code 文件。
- `has_daily_basic()` 正确判断。
- `DuckDBMarketData.daily_basic()` 支持字段选择、日期过滤、排序。

### 13.2 同步层

- `TushareProvider.fetch_stock_daily_basic()` 调用 provider 的 `daily_basic`。
- `TushareProvider.fetch_daily_basic_by_trade_date()` 按 `trade_date` 拉取全市场截面。
- `sync_stock_daily_basic()` 写入 parquet。
- `_normalize_daily_basic()` 将市值字段统一为元，将股本字段统一为股。
- 单股票空数据返回 rows=0 且不崩溃。
- 权限不足、频控、空数据、网络错误会映射为独立 `error_type`。

### 13.3 全市场同步

- stock_basic 缺失时报错。
- 按 UniverseDefinition 解析股票池。
- daily_basic 全市场同步按交易日循环，不按股票循环。
- `upsert_daily_basic_batch()` 被调用且统计写入行数。
- 单日失败不中断整体区间。
- 超过 `max_assets` 报错。
- 同步结果统计准确。

### 13.4 覆盖率

- 没有任何数据时返回清晰状态。
- 有 stock_basic 但没有 daily 文件时 ready=0。
- 有部分 daily/daily_basic 文件时计数准确。
- 默认 `/data/status` 不扫描所有 parquet 内容。
- 带 `start_date/end_date` 时返回范围覆盖数。
- 带 `trade_date` 时返回精确截面可用数。

### 13.5 因子

- `total_mv` / `circ_mv` 注册为 stable。
- 有 daily basic 时输出市值字段，单位为元。
- 缺 daily basic 时输出 None 并 warning。
- 未请求 daily basic 因子时，不读取 daily basic，也不产生 daily basic warning。
- daily basic 类因子通过 `DailyBasicFactorCalculator` 计算。
- `/factors/preview` 能展示市值字段。
- `/screener/run` 能用 `total_mv` 过滤。

### 13.6 前端

- 数据管理页包含 daily basic 状态。
- 条件选股模板可引用市值因子。
- warning 能显示 daily basic 缺失。
- 第一阶段网页只提供单日全 A daily basic 同步入口，不提供长区间全 A 同步按钮。

## 14. 实施顺序

1. 扩展 `daily_basic` 存储、查询和 upsert。
2. 实现 `_normalize_daily_basic()`，固定市值和股本字段单位。
3. 实现单股票 `fetch_stock_daily_basic()`。
4. 实现按 `trade_date` 拉取全市场 `daily_basic`。
5. 实现 `upsert_daily_basic_batch()`。
6. 实现 CLI：同步某日或某区间 daily basic。
7. 实现 `DataCoverageService` 的轻量状态和按需日期覆盖检查。
8. 扩展 `/data/status`。
9. 将 `total_mv` / `circ_mv` 因子改为 `stable`。
10. 增加 `DailyBasicService` 和 `DailyBasicFactorCalculator`。
11. 扩展 `/factors/preview` 和 `/screener/run`。
12. 前端数据管理页展示 daily basic 状态，并提供单日全 A daily basic 同步入口。
13. 条件选股页新增“市值 + 涨幅 + 成交额”模板。
14. 最后再评估 `/data/sync/full-market` Web API 的小范围开放。
15. 更新开发日志并提交。

## 15. 已知限制

- 第一阶段仍不做后台进度条和异步队列。
- 全 A 同步可能很慢，首次运行建议优先通过 CLI 或小范围测试。
- 不做复权行情。
- 不做精确 ST 过滤。
- 不做缺失交易日比例统计，只做文件数量、区间覆盖和指定交易日覆盖。
- 不自动填充缺失 daily basic 日期。
- 不把市值因子用于严肃绩效归因，只用于选股过滤和排序。
