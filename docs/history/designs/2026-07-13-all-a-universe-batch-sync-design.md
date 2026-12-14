# 全 A 股票池与批量行情同步设计

## 1. 背景

当前系统已经具备：

- 本地 parquet 存储：`stock_basic`、交易日历、单票日线、单票 daily basic。
- Tushare provider：可同步 `stock_basic`、交易日历、单票日线、单票 daily basic、单日全市场 daily basic。
- `UniverseService`：支持 `manual` 和 `all_a.local_data_only=true`。
- `FactorEngine`：支持行情字段、窗口因子、指标因子、`total_mv` / `circ_mv`。
- 条件选股页：支持因子模板、因子预览和动态结果表。
- 数据管理页：支持查看基础数据状态，并同步某日全 A daily basic。

当前缺口：

- `stock_basic` 字段不够完整，行业、交易所、上市状态等股票池过滤字段没有强契约。
- 交易日历只是存在性检查，没有统一服务支撑“交易日范围”“前 N 个交易日”“最近交易日”等能力。
- 全 A 日线长区间同步还没有专门的批量入口，只能逐个股票手工同步或依赖小范围数据准备。
- `all_a` 股票池仍偏“本地已有数据过滤”，还不能清晰表达全 A 准备状态、缺失原因和可用覆盖率。
- 覆盖率目前主要依赖扫描 parquet 文件；当数据扩展到几千只股票、多个数据集后，纯扫描会越来越慢。
- 数据管理页只能看轻量状态，不能解释“为什么某日全 A 选股只有部分股票参与”。

下一阶段目标是把全 A 股票池和批量数据准备打通，让真实策略开发前具备可靠的数据底座。

## 2. 目标

第一阶段目标：

1. 固定 `stock_basic` 本地字段契约，支持全 A 股票池过滤所需的基础字段。
2. 增加交易日历服务，统一处理交易日范围、最近交易日、向前回退 N 个交易日。
3. 增加 CLI 批量同步全 A 日线能力，按交易日拉取全市场 daily 截面，而不是按股票循环。
4. 增加 CLI 批量同步区间 daily basic 能力，按交易日循环拉取全市场截面。
5. 增加 `DataManifest`，记录每只股票各数据集的日期范围、行数和最近更新时间。
6. 增强 `DataCoverageService`，能输出全 A 股票池、日线、daily basic 在指定区间/日期的覆盖情况和数据健康度。
7. 增强 `UniverseService`，让 `all_a` 股票池基于完整 `stock_basic` 字段过滤，并给出明确 warnings 与 skip reasons。
8. 增强数据管理页，只展示状态和建议命令，不开放长区间全市场网页同步。
9. 保持个人本地轻量架构：不引入数据库、不引入 Redis/Celery、不引入后台任务队列。

## 3. 非目标

本阶段不做：

- 网页端一键长区间全 A 日线同步。
- 后台任务系统、任务取消、进度轮询。
- 分钟线、Tick、Level2。
- 财务报表、公告、研报、复杂行业板块指数体系。
- 复权行情重算。
- 自动定时任务。
- 多用户权限。
- 策略参数在线编辑器。

## 4. 核心原则

### 4.1 大规模同步只走 CLI

全 A 日线长区间同步会产生大量 Tushare 请求，可能持续数十分钟甚至更久。第一阶段必须继续禁止网页请求触发长任务。

正确边界：

```text
CLI 显式同步全 A 日线 / 区间 daily basic
-> 写入本地 parquet
-> 更新 DataManifest
-> 数据管理页展示覆盖率
-> 条件选股和组合回测只读取本地数据
```

错误边界：

```text
用户运行 all_a 选股
-> 后端自动发现缺数据
-> 自动同步几千只股票
```

### 4.2 股票池先解释，再参与策略

`all_a` 解析结果必须能解释：

- 原始 `stock_basic` 数量。
- 过滤后股票数量。
- 因上市状态、市场、交易所、行业过滤掉多少。
- 因缺本地日线过滤掉多少。
- 因缺 daily basic 过滤掉多少。
- 是否超过 `max_universe_size`。

策略结果不可解释时，优先补数据状态，不急着补策略逻辑。

### 4.3 日线和 daily basic 分开准备

日线用于 OHLCV、成交额、涨跌幅、自定义指标。

daily basic 用于市值、换手率、估值等截面字段。

二者同步路径、覆盖率和错误统计必须分开。不要把 daily basic 混入日线 parquet。

### 4.4 交易日历是时间基础设施

后续窗口因子、调仓日、回测区间、warmup_days 都应依赖交易日历，而不是自然日估算。

第一阶段先以 SSE 日历作为 A 股统一日历。后续如果需要更严谨支持深交所/北交所差异，再扩展多交易所日历。

### 4.5 全市场截面优先按交易日同步

全 A 日线和 daily basic 都是天然的截面数据准备任务。第一阶段统一采用：

```text
交易日列表
-> 按 trade_date 拉全市场截面
-> 按 ts_code 分组
-> upsert 到每只股票自己的 parquet
-> 更新 DataManifest
```

不采用“股票列表 -> 每只股票拉长区间”的默认路径。单股票长区间同步仍保留，用于排查和小范围补数据。

### 4.6 Parquet 是事实来源，Manifest 是派生索引

本地 parquet 文件是唯一事实来源。`DataManifest` 只是从 parquet 派生出来的加速索引：

- 业务查询最终以 parquet 为准。
- 覆盖率和数据管理页优先读 manifest，但当 manifest 缺失或明显不一致时，应提示重建。
- 同步顺序必须是先写 parquet，再更新 manifest。
- 禁止先更新 manifest 再写 parquet，避免进程中断导致索引污染。

### 4.7 Normalize Layer 是唯一单位转换入口

所有 Tushare 原始字段必须在数据写入边界统一归一化：

```text
Tushare raw
-> Normalize Layer
-> Schema Validation
-> Parquet canonical unit
-> MarketData / FactorEngine / UniverseService
```

业务层禁止再次做 Tushare 单位转换，避免市值或股本字段重复乘以 10000。

Schema Validation 属于写入前保护，职责是阻止坏数据进入 parquet；`DataQualityService` 属于写入后诊断，职责是发现历史数据质量问题。两者不能混在一起。

## 5. 数据契约

### 5.1 stock_basic

本地路径保持：

```text
data/stock/basic/data.parquet
```

建议字段：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `ts_code` | str | 统一股票代码，如 `000001.SZ` |
| `symbol` | str | 六位代码 |
| `name` | str | 股票名称 |
| `area` | str \| null | 地域 |
| `industry` | str \| null | 行业 |
| `market` | str \| null | 市场层级，如主板、创业板、科创板、北交所 |
| `exchange` | str \| null | 交易所，如 SSE、SZSE、BSE |
| `list_status` | str | 上市状态，默认 `L` |
| `list_date` | str \| null | 上市日期，`YYYYMMDD` |
| `delist_date` | str \| null | 退市日期，`YYYYMMDD` |
| `is_hs` | str \| null | 沪深港通标识 |

写入规则：

- `ts_code` 必须非空且唯一。
- 所有日期字段统一为 `YYYYMMDD` 字符串或 `null`。
- `list_status` 默认只同步 `L`，后续可通过 CLI 同步 `D` / `P`。
- 重复 `ts_code` 保留最后一条。
- `min_list_days` 使用上市交易日数量，不使用自然日数量。计算口径为 `TradingCalendarService.count_trade_days(list_date, trade_date)`。

### 5.2 trade_calendar

本地路径保持：

```text
data/stock/trade_cal/exchange=SSE/data.parquet
```

建议字段：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `exchange` | str | 交易所 |
| `cal_date` | str | 自然日期，`YYYYMMDD` |
| `is_open` | int | 1 为交易日，0 为非交易日 |
| `pretrade_date` | str \| null | 上一交易日 |

第一阶段服务能力：

- `is_trade_date(date) -> bool`
- `previous_trade_date(date) -> str`
- `trade_dates(start_date, end_date) -> list[str]`
- `lookback_trade_date(date, bars) -> str`
- `latest_trade_date(on_or_before=None) -> str`

如果交易日历缺失：

- CLI 同步命令返回明确错误，提示先执行 `data sync-trade-cal`。
- 网页数据状态显示缺失。
- 不在选股/回测请求中自动同步交易日历。

### 5.3 daily bars

本地路径保持：

```text
data/stock/daily/code=000001.SZ/data.parquet
```

字段继续沿用现有归一化结果：

```text
ts_code, trade_date, open, high, low, close, pre_close, change, pct_chg, volume, amount
```

同步写入规则：

- 单票日线按 `trade_date` 去重。
- 新数据覆盖同日期旧数据。
- `vol` 在写入边界统一为 `volume`，单位股。
- `amount` 统一为元。
- 股票代码统一为 `xxxxxx.SZ` / `xxxxxx.SH` / `xxxxxx.BJ`。
- 全市场批量同步优先使用 `fetch_daily_by_trade_date(trade_date)`，再按 `ts_code` 分组写入该路径。

### 5.4 daily basic

继续沿用当前设计：

```text
data/stock/daily_basic/code=000001.SZ/data.parquet
```

字段至少包括：

```text
ts_code, trade_date, close, turnover_rate, turnover_rate_f, volume_ratio,
pe, pe_ttm, pb, ps, ps_ttm, dv_ratio, dv_ttm,
total_share, float_share, free_share, total_mv, circ_mv
```

单位继续保持：

- `total_mv` / `circ_mv`：元。
- `total_share` / `float_share` / `free_share`：股。
- 换手率、估值字段保持 Tushare 原始百分数或倍数。
- `close` 保留 Tushare daily basic 原始收盘价，用于后续与日线 `close` 做一致性检查。

### 5.5 DataManifest

新增本地数据清单：

```text
data/manifest.json
```

用途：

- 避免 `DataCoverageService` 每次扫描几千个 parquet 文件。
- 保存每只股票各数据集的起止日期、行数和最近更新时间。
- 为数据管理页提供快速状态。
- 为 `skip_existing` 和 `coverage_mode` 提供基础索引。

结构示例：

```json
{
  "manifest_version": 1,
  "schema_version": 1,
  "updated_at": "2026-07-13T02:30:00+00:00",
  "assets": {
    "000001.SZ": {
      "daily": {
        "first": "20100104",
        "last": "20260713",
        "count": 3800,
        "updated_at": "2026-07-13T02:30:00+00:00"
      },
      "daily_basic": {
        "first": "20150105",
        "last": "20260713",
        "count": 2800,
        "updated_at": "2026-07-13T02:30:00+00:00"
      }
    }
  }
}
```

更新规则：

- 每次写入日线或 daily basic 成功后，才更新对应资产、对应数据集的 `first`、`last`、`count`、`updated_at`。
- 写 manifest 使用 `.tmp` + `os.replace()` 原子替换。
- 第一阶段 manifest 由同步路径增量维护；同时必须提供 `rebuild()` 设计入口，从 parquet 全量重建 manifest。
- 如果 manifest 与 parquet 不一致，以 parquet 为准；coverage 可以提示 `manifest_stale` warning。
- `manifest_version` 表示 manifest 文件结构版本。
- `schema_version` 表示本地 canonical 数据 schema 版本。
- 批量同步时不能每写一只股票就落一次 manifest；必须支持 batch 更新，最后一次性 commit。

### 5.6 Normalize Layer

新增统一归一化层：

```text
app/data/normalize.py
```

职责：

- 将 Tushare `daily` 原始字段归一化为 canonical daily schema。
- 将 Tushare `daily_basic` 原始字段归一化为 canonical daily basic schema。
- 统一日期字符串、股票代码、数值类型和单位。

归一化规则：

| 数据集 | 原始字段 | canonical 字段 | 转换 |
| --- | --- | --- | --- |
| daily | `vol` | `volume` | 万股 -> 股 |
| daily | `amount` | `amount` | 千元 -> 元 |
| daily_basic | `total_mv` | `total_mv` | 万元 -> 元 |
| daily_basic | `circ_mv` | `circ_mv` | 万元 -> 元 |
| daily_basic | `total_share` | `total_share` | 万股 -> 股 |
| daily_basic | `float_share` | `float_share` | 万股 -> 股 |
| daily_basic | `free_share` | `free_share` | 万股 -> 股 |

第一阶段要求：

- Provider 只负责拉原始数据。
- SyncService 调用 Normalize Layer。
- Store 只写 canonical data。
- FactorEngine、CoverageService、UniverseService 只读取 canonical data，不做单位转换。

### 5.7 Schema Validation

新增写入前 schema 校验：

```text
app/data/schema.py
```

职责：

- 校验 Normalize Layer 输出的 canonical dataframe。
- 阻止关键字段缺失、空值和明显非法值进入 parquet。
- 输出明确错误，便于定位 provider、normalize 或数据源异常。

建议接口：

```python
validate_daily(data: pd.DataFrame) -> pd.DataFrame
validate_daily_basic(data: pd.DataFrame) -> pd.DataFrame
validate_stock_basic(data: pd.DataFrame) -> pd.DataFrame
```

第一阶段校验规则：

daily：

- 必须包含 `ts_code`、`trade_date`、`open`、`high`、`low`、`close`、`volume`、`amount`。
- `ts_code`、`trade_date` 非空。
- `close > 0`。
- `trade_date` 统一为 `YYYYMMDD` 字符串。

daily basic：

- 必须包含 `ts_code`、`trade_date`。
- `ts_code`、`trade_date` 非空。
- 如存在 `total_mv`、`circ_mv`，必须 `>= 0` 或 `null`。
- 如存在 `total_share`、`float_share`、`free_share`，必须 `>= 0` 或 `null`。

stock basic：

- 必须包含 `ts_code`。
- `ts_code` 非空且去重后唯一。
- `list_date`、`delist_date` 如存在，必须为 `YYYYMMDD` 或 `null`。

## 6. 服务设计

### 6.1 TradingCalendarService

新增：

```text
app/data/calendar.py
```

职责：

- 读取本地交易日历。
- 提供交易日判断和日期回退。
- 为 `DataPreparationService`、`FactorEngine`、组合回测和批量同步提供统一日期工具。
- 首次读取后缓存到内存；后续查询直接使用缓存。

缓存规则：

- `TradingCalendarService` 初始化时不立即读取 parquet，首次调用时 lazy load。
- 同一服务实例内复用 `_calendar_cache`。
- 交易日历同步完成后，新建服务实例即可读取新数据；第一阶段不做跨实例缓存失效。

核心方法：

```python
is_trade_date(date: str) -> bool
previous_trade_date(date: str) -> str
trade_dates(start_date: str, end_date: str) -> list[str]
lookback_trade_date(date: str, bars: int) -> str
latest_trade_date(on_or_before: str | None = None) -> str
count_trade_days(start_date: str, end_date: str) -> int
```

不负责：

- 调用 Tushare。
- 自动同步交易日历。
- 推断不同交易所特殊交易日。

### 6.2 FullMarketSyncService

新增：

```text
app/data/sync/full_market.py
```

职责：

- 从 `stock_basic` 解析待同步股票池。
- 按交易日循环同步全市场 daily。
- 按交易日循环同步区间 daily basic。
- 支持跳过已有完整覆盖的股票或日期。
- 记录每个交易日和每次写入的成功、空响应、失败。
- 控制请求节奏，避免触发 Tushare 限流。

Provider 需要补充：

```python
def fetch_daily_by_trade_date(
    *,
    trade_date: str,
    fields: str = DEFAULT_DAILY_FIELDS,
) -> pd.DataFrame:
    ...
```

全 A daily 同步流程：

```text
TradingCalendarService.trade_dates(start_date, end_date)
-> 对每个 trade_date 调用 fetch_daily_by_trade_date()
-> 在本地根据 stock_basic 过滤 exchange / market / industry / max_assets
-> 按 ts_code 分组
-> bulk upsert 到 stock/daily/code=xxx/data.parquet
-> batch 更新 DataManifest
-> 写 SyncRunStore progress/checkpoint
```

过滤规则：

- 第一阶段 provider 总是拉全市场 `daily(trade_date=...)`。
- 不把 exchange / market / industry 过滤条件传给 Tushare。
- 所有股票池过滤在本地 `stock_basic` 上执行，保证截面获取口径一致。

全 A daily basic 同步流程：

```text
TradingCalendarService.trade_dates(start_date, end_date)
-> 对每个 trade_date 调用 fetch_daily_basic_by_trade_date()
-> 按 ts_code 分组
-> bulk upsert 到 stock/daily_basic/code=xxx/data.parquet
-> batch 更新 DataManifest
-> 写 SyncRunStore progress/checkpoint
```

核心入参：

```python
FullMarketDailySyncRequest(
    start_date: str,
    end_date: str,
    exchanges: list[str] = [],
    markets: list[str] = [],
    industries: list[str] = [],
    max_assets: int | None = None,
    skip_existing: bool = True,
    coverage_mode: Literal["range", "strict_count", "strict_exact"] = "range",
    continue_on_error: bool = True,
    sleep_seconds: float = 0.2,
)
```

```python
FullMarketDailyBasicSyncRequest(
    start_date: str,
    end_date: str,
    skip_existing: bool = True,
    coverage_mode: Literal["range", "strict_count", "strict_exact"] = "range",
    continue_on_error: bool = True,
    sleep_seconds: float = 0.2,
)
```

核心返回：

```python
FullMarketSyncResult(
    dataset: str,
    start_date: str,
    end_date: str,
    requested_count: int,
    row_count: int,
    success_count: int,
    skipped_count: int,
    empty_count: int,
    failed_count: int,
    errors: list[SyncError],
    warnings: list[str],
)
```

`coverage_mode` 语义：

- `range`：只检查 manifest 中 `first <= start_date` 且 `last >= end_date`。速度快，适合同步时跳过已有大段数据。
- `strict_count`：用 manifest `count` 与交易日历区间交易日数量比较，适合回测前快速严格检查。
- `strict_exact`：逐日期检查每个交易日是否存在，适合数据质量诊断；第一阶段只预留，不作为默认同步检查。

第一阶段 CLI 默认 `coverage_mode="range"`；后续回测前数据质量检查优先使用 `strict_count`。

### 6.3 DataManifestService

新增：

```text
app/data/manifest.py
```

职责：

- 读取、写入 `data/manifest.json`。
- 根据单个 parquet 文件或批量写入结果更新资产数据集状态。
- 从 parquet 全量重建 manifest。
- 为覆盖率服务提供快速查询。
- 为 `skip_existing` 提供 `covers_range()` / `has_trade_date()` 查询。

不负责：

- 同步数据。
- 读取完整行情内容。
- 判断策略是否可运行。

核心方法：

```python
load() -> DataManifest
save(manifest: DataManifest) -> None
begin_batch() -> DataManifestBatch
update_asset_dataset(code: str, dataset: str, path: Path) -> DataManifestEntry
rebuild() -> DataManifest
covers_range(code: str, dataset: str, start_date: str, end_date: str) -> bool
has_trade_date(code: str, dataset: str, trade_date: str) -> bool
```

一致性规则：

- `update_asset_dataset()` 必须在 parquet 写入成功后调用。
- 批量同步使用 `begin_batch()` 收集更新，全部 parquet 写入完成后一次性 `commit()`。
- `rebuild()` 扫描 parquet，重新计算 `first`、`last`、`count`。
- 如果 manifest 缺失，不阻塞数据查询；coverage 可退回轻量扫描或提示需要重建。
- 如果 manifest 与 parquet 不一致，parquet 优先，manifest 需要重建。

### 6.4 SyncRunStore

新增轻量同步记录：

```text
data/sync_runs/YYYYMMDDHHMMSS-<dataset>.json
```

用途：

- 数据管理页显示最近同步结果。
- 排查批量同步失败原因。
- 不作为任务队列，不支持恢复执行。

字段：

```json
{
  "sync_id": "20260713103000-full-market-daily",
  "dataset": "stock.daily",
  "status": "success|partial|failed",
  "request": {
    "start_date": "20240101",
    "end_date": "20260713",
    "filters": {
      "exchanges": [],
      "markets": [],
      "industries": []
    },
    "coverage_mode": "range"
  },
  "progress": {
    "total_targets": 610,
    "completed_targets": 610
  },
  "checkpoint": {
    "dimension": "trade_date",
    "last_success": "20260713"
  },
  "created_at": "2026-07-13T02:30:00+00:00",
  "finished_at": "2026-07-13T02:45:00+00:00",
  "duration_seconds": 900.0,
  "requested_count": 610,
  "row_count": 3160000,
  "success_count": 600,
  "skipped_count": 0,
  "empty_count": 10,
  "failed_count": 0,
  "errors": [
    {
      "target": "20240102",
      "error_type": "rate_limited",
      "message": "Tushare rate limit"
    }
  ]
}
```

写入规则：

- 先写 `.tmp`，再用 `os.replace()` 原子替换。
- `list(limit=20)` 返回最近记录。
- 第一阶段不自动清理旧记录。
- 第一阶段不实现断点恢复，但 `progress` 和 `checkpoint` 字段必须预留，后续恢复逻辑可以复用。
- `checkpoint.dimension` 第一阶段为 `trade_date`；后续如果出现按资产任务，可使用 `asset`。
- `duration_seconds` 在写入完成记录时由后端计算，方便数据管理页直接展示。

### 6.5 DataCoverageService 增强

新增输出：

- `all_a_count`
- `filtered_universe_count`
- `daily_missing_count`
- `daily_basic_missing_count`
- `daily_ready_ratio`
- `daily_basic_ready_ratio`
- `daily_health`
- `daily_basic_health`
- `latest_sync_runs`

覆盖检查支持：

- `coverage_mode="range"`：基于 manifest 起止日期判断。
- `coverage_mode="strict_count"`：对单资产用 manifest `count` 与交易日历区间长度比较。
- `coverage_mode="strict_exact"`：对单资产逐交易日检查是否存在；第一阶段仅预留给质量诊断。
- 日线覆盖和 daily basic 覆盖分开计算。
- 股票池级覆盖率不因单只股票缺一天直接整体失败，而是按 `ready_ratio` 和 `min_ready_ratio` 判断。

股票池覆盖参数：

```python
coverage_mode: Literal["range", "strict_count", "strict_exact"] = "range"
min_ready_ratio: float = 0.95
```

语义：

- 单资产 `strict_count`：manifest `count` 必须不小于区间交易日数量。
- 单资产 `strict_exact`：必须覆盖区间内全部交易日。
- 股票池严格检查：逐资产检查，再计算 `ready_count / universe_count`。
- `ready_ratio >= min_ready_ratio` 表示股票池可用；低于阈值时返回 warning 或失败，由调用方决定。

第一阶段优先实现：

- 文件数量。
- 指定交易日覆盖数。
- 区间起止覆盖数。
- 数据健康度。
- 最近同步记录。

数据健康度规则：

```text
ready_ratio >= 0.95 -> good
0.80 <= ready_ratio < 0.95 -> warning
ready_ratio < 0.80 -> bad
无股票池或无数据 -> missing
```

第一阶段严格覆盖检查可以基于 manifest `count` 与交易日历数量做初步判断；如果需要输出逐日缺口矩阵，后续再单独做质量诊断命令。

### 6.6 Store Bulk Upsert

全市场按交易日同步时，不能退化成大量重复 manifest 写入；但每只股票的 parquet 仍是最终落盘单位。

`MarketDataStore` 建议新增批量入口：

```python
bulk_upsert_daily_bars(data: pd.DataFrame, *, overwrite: bool = False) -> BatchWriteResult
bulk_upsert_daily_basic(data: pd.DataFrame, *, overwrite: bool = False) -> BatchWriteResult
```

规则：

- 输入必须是 canonical dataframe。
- 写入前已通过 schema validation。
- 按 `ts_code` 分组。
- 每组按 `trade_date` upsert 到对应单票 parquet。
- 返回写入行数、文件数、路径列表。
- manifest 不在 Store 内自动写入，由 SyncService 在批量写入完成后统一 batch commit。

### 6.7 UniverseService 增强

默认全 A 定义：

```json
{
  "type": "all_a",
  "list_status": "L",
  "exchanges": ["SSE", "SZSE", "BSE"],
  "exclude_st": false
}
```

说明：

- `all_a_count` 默认表示当前本地 `stock_basic` 中 `list_status=L` 且交易所属于 SSE/SZSE/BSE 的股票数量。
- 不默认排除 ST。
- 不默认要求有日线或 daily basic；数据覆盖由 coverage 字段单独解释。

`all_a` 解析流程固定为：

```text
读取 stock_basic
-> list_status == L
-> exchange / market / industry 过滤
-> min_list_days 过滤
-> exclude_st 过滤（如果字段不可用则 warning 或 strict 失败）
-> local_data_only 过滤日线文件
-> required_daily_basic_date 过滤 daily basic 指定日
-> max_universe_size 检查
```

新增 `UniverseResult` 统计字段建议：

```python
raw_count: int
filtered_count: int
missing_daily_count: int = 0
missing_daily_basic_count: int = 0
skip_reasons: dict[str, int] = {}
warnings: list[str]
```

`skip_reasons` 示例：

```json
{
  "not_listed": 50,
  "wrong_exchange": 300,
  "wrong_market": 120,
  "wrong_industry": 80,
  "min_list_days": 40,
  "missing_daily": 1200,
  "missing_daily_basic": 300,
  "st_filter_unavailable": 1
}
```

`skip_reasons` 统计规则：

- 过滤器按流水线顺序执行。
- 每只股票只记录第一次被过滤的原因。
- 审计等式必须成立：`raw_count = filtered_count + sum(skip_reasons.values())`。
- 如果某股票同时不满足多个条件，只归入最早命中的过滤阶段。

`exclude_st` 规则：

- 如果本地没有 ST 元数据且 `strict_filters=false`，保留股票并返回 warning：`exclude_st ignored because ST metadata unavailable`。
- 如果本地没有 ST 元数据且 `strict_filters=true`，直接返回错误，避免严格策略在过滤条件失效时继续运行。

第一阶段兼容现有响应：新增字段只往后兼容，不删除旧字段。

### 6.8 DataQualityService 预留

数据质量不等于覆盖率。第一阶段不实现完整数据质量服务，但预留边界：

```text
app/data/quality.py
```

未来职责：

- 检查重复 `trade_date`。
- 检查关键字段 `null` 或非正数。
- 检查价格异常，如 `close <= 0`。
- 检查 daily close 与 daily basic close 的一致性。
- 检查市值、股本、成交额的单位异常。

建议接口：

```python
check_daily_quality(code: str) -> DataQualityReport
check_daily_basic_quality(code: str) -> DataQualityReport
```

本阶段只在文档中预留，不进入实施顺序。

close 一致性限制：

- 只适用于未复权日线。
- 后续如果接入前复权/后复权行情，不能直接用复权 close 与 daily basic close 比较。

## 7. CLI 设计

### 7.1 stock_basic

现有命令保留：

```bash
python -m app.cli data sync-stock-basic
```

增强选项：

```bash
python -m app.cli data sync-stock-basic --list-status L
python -m app.cli data sync-stock-basic --list-status D
python -m app.cli data sync-stock-basic --exchange SSE
```

第一阶段默认：

```text
list_status=L
exchange=""
```

### 7.2 trade calendar

现有命令保留：

```bash
python -m app.cli data sync-trade-cal --exchange SSE --start-date 20100101 --end-date 20260713
```

第一阶段建议默认同步 SSE 即可。数据管理页提示命令。

### 7.3 全 A 日线

新增命令：

```bash
python -m app.cli data sync-full-market-daily --start-date 20240101 --end-date 20260713
```

选项：

```text
--exchange SSE|SZSE|BSE
--market 主板|创业板|科创板|北交所
--industry <行业名>
--max-assets 200
--coverage-mode range|strict-count|strict-exact
--dry-run
--skip-existing / --no-skip-existing
--continue-on-error / --fail-fast
--sleep-seconds 0.2
```

默认行为：

- 从本地交易日历读取交易日列表。
- 对每个交易日调用 `fetch_daily_by_trade_date()`。
- 如果传入股票池过滤条件，则用本地 `stock_basic` 过滤返回截面；无过滤条件时保留全市场返回。
- 缺交易日历直接失败。
- `skip_existing=True` 时按 `coverage_mode` 跳过已覆盖交易日或资产。
- 单交易日失败时记录错误并继续。
- 结束后写 `SyncRunStore`。
- `--dry-run` 只输出股票池规模、交易日数量、预计请求数、预计写入行数和预计存储体积，不调用 Tushare、不写 parquet、不写 manifest。

dry-run 输出示例：

```json
{
  "dataset": "stock.daily",
  "mode": "dry_run",
  "start_date": "20240101",
  "end_date": "20260713",
  "trade_day_count": 610,
  "universe": {
    "raw_count": 5200,
    "filtered_count": 5200,
    "skip_reasons": {}
  },
  "estimate": {
    "request_count": 610,
    "max_expected_rows": 3172000,
    "estimated_storage_mb": 450
  }
}
```

### 7.4 区间 daily basic

新增命令：

```bash
python -m app.cli data sync-daily-basic-range --start-date 20240101 --end-date 20260713
```

执行方式：

- 从本地交易日历获取交易日列表。
- 对每个交易日调用 `fetch_daily_basic_by_trade_date()`。
- 写入每个股票自己的 `daily_basic` parquet。
- 已存在指定交易日全市场 daily basic 时可跳过。
- 更新 `DataManifest`。
- 写 `SyncRunStore`。
- 支持 `--dry-run`，只输出交易日数量、预计请求数、预计最大行数和预计存储体积。

默认不提供 Web 长任务按钮。

## 8. API 与前端设计

### 8.1 API

保留现有：

```http
GET /data/status
POST /data/sync/daily-basic-date
```

本阶段可新增只读：

```http
GET /data/sync-runs
```

返回最近同步记录摘要，用于数据管理页展示。

本阶段不新增：

```http
POST /data/sync/full-market
```

原因：

- 同步时间不可控。
- 无后台任务和取消机制。
- 用户重复点击风险高。
- 错误恢复需要更细任务状态。

### 8.2 数据管理页

增强展示：

- 股票基础信息是否存在、数量。
- 交易日历是否存在。
- 日线文件数量。
- daily basic 文件数量。
- 指定交易日日线可用数量。
- 指定交易日 daily basic 可用数量。
- 日线健康度。
- daily basic 健康度。
- 最近 5 次同步记录。
- 建议 CLI 命令。

第一阶段按钮保持：

- 刷新数据状态。
- 同步某日全 A daily basic。

不增加：

- 同步全 A 日线按钮。
- 同步区间 daily basic 按钮。

## 9. 错误处理

### 9.1 数据前置缺失

- 缺交易日历：全市场 daily 和区间 daily basic 同步失败，提示先执行 `sync-trade-cal`。
- 缺 `stock_basic` 且请求了 exchange / market / industry / max_assets 等股票池过滤：批量日线同步失败，提示先执行 `sync-stock-basic`。
- 缺 `stock_basic` 但未请求股票池过滤：全市场 daily 可按交易日截面同步，写入后由 manifest 记录实际股票。
- `start_date > end_date`：请求错误。
- 非交易日：区间同步跳过；单日选股/回测严格报错。

### 9.2 Tushare 错误分类

沿用并补齐：

- `token_missing`
- `permission_denied`
- `rate_limited`
- `empty_expected`
- `empty_unexpected`
- `network_error`
- `unknown_error`

批量同步默认 `continue_on_error=True`，单项失败记录到 `SyncRunStore.errors`。

空响应分类：

- `empty_expected`：停牌、无交易数据、过滤后截面为空等可解释情况，不视为红色失败。
- `empty_unexpected`：全市场交易日截面返回空、daily basic 交易日截面返回空、接口异常但未报错等需要排查的情况。

### 9.3 覆盖率不足

选股和回测不自动补齐全市场数据。

如果 `all_a` 过滤后因缺数据导致股票数量明显减少，返回 warning：

```text
Skipped 3124 assets without local daily bars.
Skipped 280 assets without daily basic on 20260713.
```

## 10. 测试策略

### 10.1 stock_basic

- provider 字段包含 `exchange`、`list_status`、`delist_date`、`is_hs`。
- 写入时 `ts_code` 去重。
- `UniverseService` 能按 `exchange`、`market`、`industry` 过滤。
- `min_list_days` 按交易日数量计算。

### 10.2 TradingCalendarService

- 判断交易日。
- 返回区间交易日。
- 回退前 N 个交易日。
- 统计两个日期之间的交易日数量。
- 同一实例内复用缓存，不重复读取 parquet。
- 缺日历时给出明确错误。

### 10.3 DataManifestService

- 写入日线后更新 manifest。
- 写入 daily basic 后更新 manifest。
- 支持 `covers_range()`。
- 支持 `has_trade_date()`。
- 支持 `rebuild()` 从 parquet 重建。
- manifest 与 parquet 不一致时以 parquet 为准，并产生 `manifest_stale` warning。
- 原子写入 manifest。

### 10.4 SyncRunStore

- 写入同步记录包含 `request`、`progress`、`checkpoint`。
- `list(limit=20)` 返回最近记录。
- 原子写入同步记录。

### 10.5 FullMarketSyncService

- 缺交易日历时失败。
- 缺 `stock_basic` 且请求股票池过滤时失败。
- 全 A daily 按交易日调用 `fetch_daily_by_trade_date()`。
- daily 截面按 `ts_code` 分组写入单票 parquet。
- `skip_existing=True` 且 `coverage_mode=range` 时跳过已覆盖范围。
- `coverage_mode=strict_count` 时用 manifest count 和交易日数量检查。
- `coverage_mode=strict_exact` 第一阶段仅预留，不作为默认路径。
- 单交易日失败时继续并记录错误。
- 区间 daily basic 按交易日循环调用 provider。
- `--dry-run` 不调用 provider、不写 parquet、不写 manifest，并输出存储体积估算。
- 同步结果写入 `SyncRunStore`。

### 10.6 DataCoverageService

- 返回日线/daily basic 文件数量。
- 返回指定交易日覆盖数。
- 返回 `daily_health` / `daily_basic_health`。
- 支持 `coverage_mode=range|strict_count|strict_exact`。
- 支持 `min_ready_ratio`。
- 返回最近同步记录。
- stock_basic 不存在时各计数稳定为 0 或 `null`。

### 10.7 UniverseService

- 返回 `skip_reasons`。
- `raw_count = filtered_count + sum(skip_reasons.values())`。
- `exclude_st` 元数据缺失时 warning。
- `strict_filters=true` 且过滤元数据缺失时失败。
- daily basic 指定日缺失时统计 `missing_daily_basic`。

### 10.8 API / CLI

- CLI 输出 JSON summary。
- CLI dry-run 输出预计请求数、预计行数和预计存储体积，且不写文件。
- `/data/status` 返回新增字段且兼容旧字段。
- `/data/sync-runs` 返回最近同步记录。
- 不存在 `/data/sync/full-market` 写操作，或明确不在路由中注册。

### 10.9 前端

- 数据管理页展示新增字段。
- 数据管理页展示建议 CLI 命令。
- 数据管理页展示最近同步记录。
- 数据管理页展示健康度。
- 页面不包含“同步全 A 日线”长任务按钮。

## 11. 实施顺序建议

1. 扩展 `DEFAULT_STOCK_BASIC_FIELDS`，补齐 `exchange`、`list_status`、`delist_date`、`is_hs`。
2. 新增 Normalize Layer，统一 daily 与 daily basic 的 canonical schema 和单位转换。
3. 新增 Schema Validation，阻止坏数据写入 parquet。
4. 新增 `TradingCalendarService`，包含缓存、交易日范围、回退和交易日计数。
5. 增强日线 / daily basic parquet upsert，新增 bulk upsert。
6. 新增 `DataManifestService`，包含 batch 更新和 `rebuild()`。
7. 新增 provider 方法：`fetch_daily_by_trade_date()`。
8. 新增 `SyncRunStore`，预留 `request`、`progress`、`checkpoint.dimension/last_success` 和 `duration_seconds`。
9. 新增 `FullMarketSyncService`，全 A daily 和 daily basic 均按交易日循环同步。
10. 新增 CLI：`data sync-full-market-daily`，支持 `--dry-run` 和存储估算。
11. 新增 CLI：`data sync-daily-basic-range`，支持 `--dry-run` 和存储估算。
12. 增强 `DataCoverageService`，支持 `coverage_mode`、`min_ready_ratio`、健康度和最近同步记录。
13. 增强 `/data/status` 和新增 `GET /data/sync-runs`。
14. 增强 `UniverseService` 的 all_a 过滤统计、互斥 `skip_reasons`、`strict_filters`。
15. 增强数据管理页状态展示、健康度、CLI 建议命令和最近同步记录。
16. 更新开发日志并提交。

## 12. 已知限制

- 第一阶段批量同步仍是同步 CLI 过程，不支持暂停、恢复、取消；但同步记录预留 progress/checkpoint。
- `coverage_mode=range` 只检查起止覆盖，不检查区间内每个交易日是否完整。
- `coverage_mode=strict_count` 可用于更严格检查；`strict_exact` 第一阶段仅预留给质量诊断，不做完整缺口矩阵可视化。
- `DataManifest` 是派生索引，不是事实来源；manifest 损坏或过期时需要 rebuild。
- `DataQualityService` 只预留边界，第一阶段不实现重复值、异常值和 close 一致性检测。
- SSE 交易日历暂作为 A 股统一交易日历。
- 行业字段来自 Tushare `stock_basic.industry`，不是申万/中信行业分类。
- ST 元数据第一阶段可能缺失；`exclude_st` 默认 warning，严格策略可用 `strict_filters=true` 失败退出。
- 网页端仍不开放长区间全市场同步按钮。
- 大批量 Tushare 同步可能受积分、权限和频率限制影响，失败项需要根据同步记录手工重试。
