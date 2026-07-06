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

## 5. 数据集设计

### 5.1 stock_basic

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

### 5.2 trade_calendar

现有路径：

```text
data/stock/trade_cal/exchange=SSE/data.parquet
```

本阶段继续使用 SSE 交易日历作为 A 股交易日判断来源。后续如要更严谨支持北交所差异，可扩展 SZSE/BSE 日历，但第一阶段不做。

### 5.3 stock daily

现有路径：

```text
data/stock/daily/code=000001.SZ/data.parquet
```

字段单位在因子层统一：

- Tushare `vol`：手，因子/API 层转换为股。
- Tushare `amount`：千元，因子/API 层转换为元。
- Tushare `pct_chg`：百分数，因子/API 层转换为小数收益率。

### 5.4 stock daily basic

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

- `total_mv`：元。若 Tushare 返回万元，则写入或因子层统一乘以 10000。
- `circ_mv`：元。若 Tushare 返回万元，则写入或因子层统一乘以 10000。
- `turnover_rate`：百分数。第一阶段保留原始百分数，后续如用于收益率类计算再单独定义。
- `pe`、`pb`、`ps` 等估值倍数按原始倍数保存。

为保持与当前日线单位设计一致，建议在因子层输出时统一市值单位为元。

## 6. 存储服务调整

### 6.1 MarketDataStore

新增方法：

```python
def daily_basic_path(self, code: str) -> Path:
    return self.base_dir / "stock" / "daily_basic" / f"code={code}" / "data.parquet"

def write_daily_basic(self, data: pd.DataFrame, *, code: str) -> Path:
    return self._write(data, self.daily_basic_path(code))

def has_daily_basic(self, code: str) -> bool:
    return self.daily_basic_path(code).exists()
```

### 6.2 DuckDBMarketData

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

## 7. 同步服务设计

### 7.1 Provider 扩展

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
```

`TushareProvider` 使用 `daily_basic` 接口实现。

### 7.2 单股票 daily basic 同步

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
- 如果存在重复 `trade_date`，保留最后一行并写 warning 或在测试中固定去重规则。
- `total_mv`、`circ_mv` 不在存储层强制转换也可以，但因子输出必须统一为元。为了减少重复，建议在 `_normalize_daily_basic()` 中转换为元。

### 7.3 全 A 批量同步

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
    datasets: list[Literal["daily", "daily_basic"]] = ["daily", "daily_basic"]
    universe: UniverseDefinition = UniverseDefinition(type="all_a", local_data_only=False, max_universe_size=6000)
    overwrite: bool = False
    max_assets: int = Field(default=5000, ge=1, le=6000)
```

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

第一阶段同步执行，不引入异步队列。由于同步可能较慢，建议优先提供 CLI，Web API 只用于小范围或显式触发。

### 7.4 请求节流与失败策略

第一阶段采用简单策略：

- 按股票逐只同步。
- 单只股票失败不终止整体任务，记录到 `errors`。
- 连续失败超过阈值时停止，例如 `max_consecutive_failures=20`。
- 不做自动重试，避免 Tushare 积分或频控问题被放大。
- 不在日志中输出 token。

## 8. 覆盖率与数据状态

### 8.1 Coverage 计算

新增服务：

```python
class DataCoverageService:
    def stock_coverage(self, *, start_date: str | None = None, end_date: str | None = None) -> StockCoverage:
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
    all_a_daily_ready_count: int
    all_a_daily_basic_ready_count: int
    start_date: str | None
    end_date: str | None
    warnings: list[str]
```

第一阶段 `ready_count` 只检查文件存在和日期范围覆盖，不计算缺失交易日比例。后续再扩展“缺失交易日数量”和“覆盖率百分比”。

### 8.2 数据管理 API

扩展：

```http
GET /data/status
```

新增字段：

```json
{
  "daily_basic_count": 123,
  "daily_file_count": 123,
  "stock_basic_count": 5000,
  "all_a_daily_ready_count": 120,
  "all_a_daily_basic_ready_count": 120
}
```

新增：

```http
POST /data/sync/full-market
```

第一阶段约束：

- 该接口是显式同步入口。
- 默认拒绝超过 `max_assets` 的请求，除非用户在请求体里明确设置更大上限且不超过系统上限。
- 返回同步结果，不做后台进度推送。

如果实际运行耗时过长，再拆成“CLI 优先，Web 只展示状态”的方式。

## 9. 因子接入

### 9.1 FactorRegistry 调整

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

### 9.2 FactorEngine 调整

`FactorEngine.calculate()` 需要额外接收 daily basic 数据：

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

### 9.3 Screener API 调整

当请求中包含 daily basic 因子时：

- `/screener/run` 查询对应股票的 daily basic 数据。
- `/factors/preview` 同样查询。
- 缺失 daily basic 文件时不抛错，单股票字段为 `None` 并写 warning。
- 如果请求全 A 且所有股票都缺 daily basic，返回 400，提示先同步 daily basic。

## 10. 前端数据管理页

当前已有数据管理工作区，但展示较弱。下一阶段补充：

- 数据目录。
- `stock_basic` 状态。
- SSE 交易日历状态。
- 日线文件数量。
- daily basic 文件数量。
- 全 A 日线 ready 数。
- 全 A daily basic ready 数。
- 最近一次同步结果。

第一阶段按钮：

```text
同步股票基础信息
同步交易日历
同步全 A 日线
同步全 A daily basic
刷新数据状态
```

其中全 A 同步按钮必须有明确提示：这是长耗时操作。第一阶段可先只实现 API 和状态展示，按钮后续再接。

## 11. 错误处理

### 11.1 请求错误

返回 400 / 422：

- 日期格式错误。
- `start_date > end_date`。
- 未配置 Tushare token。
- 请求全 A 同步但缺少 `stock_basic`。
- 请求资产数量超过系统上限。
- 请求未知数据集。

### 11.2 单资产同步错误

不中断整体任务：

- 某股票 Tushare 返回空。
- 某股票请求失败。
- 某股票写入 parquet 失败。

记录到 `errors`：

```json
{
  "asset": "stock:000001.SZ",
  "dataset": "daily_basic",
  "message": "..."
}
```

### 11.3 数据缺失 warning

因子计算时：

- 某股票缺 daily basic 文件：warning。
- 某股票 `trade_date` 无 daily basic：warning。
- 字段值为 NaN：输出 null。

## 12. 测试策略

### 12.1 存储层

- `daily_basic_path()` 生成正确路径。
- `write_daily_basic()` 写入 parquet。
- `has_daily_basic()` 正确判断。
- `DuckDBMarketData.daily_basic()` 支持字段选择、日期过滤、排序。

### 12.2 同步层

- `TushareProvider.fetch_stock_daily_basic()` 调用 provider 的 `daily_basic`。
- `sync_stock_daily_basic()` 写入 parquet。
- `_normalize_daily_basic()` 将市值字段统一为元。
- 单股票空数据返回 rows=0 且不崩溃。

### 12.3 全市场同步

- stock_basic 缺失时报错。
- 按 UniverseDefinition 解析股票池。
- 单只失败不中断整体。
- 超过 `max_assets` 报错。
- 同步结果统计准确。

### 12.4 覆盖率

- 没有任何数据时返回清晰状态。
- 有 stock_basic 但没有 daily 文件时 ready=0。
- 有部分 daily/daily_basic 文件时计数准确。

### 12.5 因子

- `total_mv` / `circ_mv` 注册为 stable。
- 有 daily basic 时输出市值字段，单位为元。
- 缺 daily basic 时输出 None 并 warning。
- `/factors/preview` 能展示市值字段。
- `/screener/run` 能用 `total_mv` 过滤。

### 12.6 前端

- 数据管理页包含 daily basic 状态。
- 条件选股模板可引用市值因子。
- warning 能显示 daily basic 缺失。

## 13. 实施顺序

1. 扩展 `MarketDataStore` 和 `DuckDBMarketData`，支持 daily basic 存储与查询。
2. 扩展 `MarketDataProvider` / `TushareProvider` / sync 函数，支持单股票 daily basic 同步。
3. 新增 `DataCoverageService`，计算 stock_basic、daily、daily_basic 覆盖率。
4. 新增 `FullMarketSyncService`，支持显式全 A 同步。
5. 扩展 `/data/status`，新增覆盖率字段。
6. 新增 `/data/sync/full-market`，第一阶段同步执行并返回结果。
7. 将 `total_mv` / `circ_mv` 因子改为 stable。
8. 扩展 `FactorEngine`，读取 daily basic 数据并输出市值字段。
9. 扩展 `/screener/run` 和 `/factors/preview`，自动查询 daily basic 数据。
10. 前端数据管理页展示 daily basic 和覆盖率状态。
11. 条件选股页新增一个“市值 + 涨幅 + 成交额”模板。
12. 更新开发日志并提交。

## 14. 已知限制

- 第一阶段仍不做后台进度条和异步队列。
- 全 A 同步可能很慢，首次运行建议优先通过 CLI 或小范围测试。
- 不做复权行情。
- 不做精确 ST 过滤。
- 不做缺失交易日比例统计，只做文件和区间覆盖。
- 不自动填充缺失 daily basic 日期。
- 不把市值因子用于严肃绩效归因，只用于选股过滤和排序。

