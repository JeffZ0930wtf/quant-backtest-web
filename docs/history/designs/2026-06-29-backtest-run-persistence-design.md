# 回测任务与结果持久化第一期设计

## 背景

当前系统已经具备策略运行入口、回测引擎、标准化 `StrategyResult` 输出和本地 `results/` 目录。现在每次 CLI/API 运行策略只返回即时结果，运行记录不会保存。后续前端需要展示历史回测列表、回测详情、净值曲线和交易记录，因此需要先建立轻量的回测任务与结果持久化层。

第一期采用本地 JSON 文件存储，不引入数据库、异步任务队列或用户系统。

## 目标

- 每次运行策略时生成唯一 `backtest_id`。
- 将回测请求、运行状态、时间戳、结果或错误保存到本地文件。
- CLI/API 即时运行策略后返回 `backtest_id` 和原有结果字段。
- 新增 API：
  - `GET /backtests`：返回历史回测摘要列表。
  - `GET /backtests/{backtest_id}`：返回单次回测详情。
- 存储位置使用现有配置 `settings.paths.result_dir`。

## 非目标

第一期不实现：

- 异步任务队列。
- 后台任务调度。
- 数据库表和迁移。
- 用户、权限、共享。
- 回测结果删除、重跑、标签、备注。
- 前端页面。
- 多进程高并发文件锁。
- `running` 残留记录的自动清理或自动修复。
- 大规模历史记录索引、数据库分页或查询优化。第一期列表接口始终返回最近 N 条记录，不实现分页查询参数。

这些能力在文件存储模型稳定后再进入后续阶段。

## 存储结构

第一期使用 JSON 文件：

```text
results/backtests/<backtest_id>.json
```

`results/` 目录已经被 `.gitignore` 忽略，真实回测结果不会进入 Git。

所有写入采用原子替换：

```text
results/backtests/<backtest_id>.tmp
results/backtests/<backtest_id>.json
```

写入流程为先写完整 `.tmp` 文件，再用 `os.replace(src, dst)` 原子替换目标 `.json` 文件。`list()` 和 `get()` 只读取 `.json` 文件并忽略 `.tmp` 文件。这样进程崩溃时最多留下旧的完整 JSON 或临时文件，不会读取半写入的目标文件。实现时使用 `os.replace()` 作为唯一替换方式，避免 Windows 覆盖目标文件时的跨平台语义差异。

`backtest_id` 使用 UUID4 hex 字符串，例如：

```text
9f3a5e0e713d4d9f90d0f7b4d2df3421
```

## 数据模型

### `BacktestRunStatus`

取值：

- `running`
- `success`
- `failed`

第一期为同步执行，请求进入时创建 `running` 记录；执行成功后更新为 `success`；捕获可预期异常后更新为 `failed`。

### `BacktestRunRecord`

字段：

- `backtest_id`: `str`
- `strategy_name`: `str`
- `scope`: `dict`，保存本次策略运行请求的范围与参数。
- `status`: `BacktestRunStatus`
- `created_at`: ISO 8601 UTC 字符串，统一以 `+00:00` 结尾。
- `started_at`: ISO 8601 UTC 字符串，统一以 `+00:00` 结尾。
- `finished_at`: ISO 8601 UTC 字符串或 `null`，非空时统一以 `+00:00` 结尾。
- `result`: `dict` 或 `null`，成功时保存 `StrategyResult.to_dict()` 的 JSON 可序列化结果。
- `error`: `dict` 或 `null`。

第一期为同步执行，创建 `running` 记录时同时设置 `created_at` 和 `started_at`，两者通常相同。持久层统一存 UTC 时间，展示层如需本地时间再转换。

`error` 结构：

- `type`: `str`
- `message`: `str`
- `traceback`: `str | null`

第一期只保存可 JSON 序列化内容，不保存 DataFrame 或 Python 对象。异常堆栈以字符串形式保存在本地文件中，便于开发排查。`GET /backtests/{backtest_id}` 在本地单用户模式下返回完整 `error`，包括 `traceback`；后续进入多用户或外网部署时再增加脱敏策略。

## 存储服务

新增 `app/backtest/runs.py`。

### `BacktestRunStore`

职责：

- 根据 `result_dir` 创建 `results/backtests/`。如果 `result_dir` 是相对路径，则基于项目根目录解析。
- 创建 `running` 记录。
- 保存成功结果。
- 保存失败错误。
- 读取单条记录。
- 按 `created_at` 倒序列出记录摘要。
- 使用 `.tmp` 文件加 `os.replace()` 完成原子写入。
- 成功保存前对 `StrategyResult.to_dict()` 的结果执行 `json.dumps()` 序列化验证。

方法：

- `create(strategy_name, scope) -> BacktestRunRecord`
- `save_success(record, result) -> BacktestRunRecord`
- `save_failure(record, error) -> BacktestRunRecord`
- `get(backtest_id) -> BacktestRunRecord`
- `list(limit=100, offset=0) -> list[BacktestRunSummary]`

`get()` 找不到文件时抛出 `FileNotFoundError`，API 层转换为 HTTP 404。

第一期 API 不暴露分页参数，调用 `list(limit=100, offset=0)` 返回最近 100 条。`offset` 只作为 Store 签名预留，后续接入 `GET /backtests?limit=&offset=` 时不需要修改存储服务接口。

如果进程在创建 `running` 记录后被强制终止，该记录可能永久停留在 `running` 状态。第一期不自动删除、不自动改为失败；`list()` 继续按原状态返回，后续异步任务阶段再引入超时与清理机制。

### `BacktestRunSummary`

列表接口只返回摘要，避免一次性加载过大的完整结果。

字段：

- `backtest_id`
- `strategy_name`
- `status`
- `created_at`
- `finished_at`
- `total_return`: `float | null`
- `max_drawdown`: `float | null`

摘要指标从完整结果中提取：

- `total_return`: `record.result["metrics"]["total_return"]`
- `max_drawdown`: `record.result["metrics"]["max_drawdown"]`

若回测失败、结果为空、字段缺失或结构异常，`total_return` 和 `max_drawdown` 为 `null`。

## API 设计

### `POST /strategy/run`

保持同步执行，但返回中新增：

- `backtest_id`

成功响应结构：

```json
{
  "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
  "strategy_name": "ma5-cross",
  "scope": {},
  "payload": {},
  "equity_curve": [],
  "trades": [],
  "metrics": {}
}
```

兼容性约定：

- 原有顶层结果字段保留。
- 只新增 `backtest_id`。
- 如果策略运行失败，第一期继续返回 HTTP 400，同时保存 `failed` 记录。当前错误响应的 `detail` 保持字符串，以兼容 FastAPI 现有错误格式；`backtest_id` 放在顶层：

```json
{
  "detail": "Unknown strategy: missing-strategy",
  "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421"
}
```

实现注意事项：FastAPI 的 `HTTPException` 默认只能稳定表达 `detail`，不适合追加顶层 `backtest_id`。策略失败时路由层应直接返回 `JSONResponse(status_code=400, content={...})`，或通过统一异常处理器识别回测异常并注入 `backtest_id`。第一期优先在路由层显式构造 `JSONResponse`，减少全局异常处理复杂度。

### `GET /backtests`

第一期不支持分页查询参数，固定返回最近 100 条摘要。后续可扩展为 `GET /backtests?limit=100&offset=0`，并直接映射到 `BacktestRunStore.list(limit, offset)`。

返回：

```json
[
  {
    "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
    "strategy_name": "ma5-cross",
    "status": "success",
    "created_at": "2026-06-29T02:00:00+00:00",
    "finished_at": "2026-06-29T02:00:01+00:00",
    "total_return": 0.12,
    "max_drawdown": 0.03
  }
]
```

### `GET /backtests/{backtest_id}`

返回完整 `BacktestRunRecord`。

找不到记录时返回 HTTP 404。

## CLI 设计

### `python -m app.cli strategy run ...`

保持当前同步执行行为，输出 JSON 新增：

- `backtest_id`

CLI 也将结果保存到 `settings.paths.result_dir / "backtests"`。

当前 CLI 已经通过 `_echo_records` 输出 JSON；第一期只在现有 JSON 顶层增加 `backtest_id`，不切换输出格式，也不新增 `--json` 标志。

第一期不新增历史列表 CLI；后续如需要再增加 `backtest list` 和 `backtest show`。

## 错误处理

- `result_dir` 不存在：自动创建。
- `result_dir` 为相对路径：基于项目根目录解析，避免因当前工作目录不同写入到非预期位置。
- 回测成功但保存文件失败：向调用方抛出错误，因为结果无法进入系统历史。
- 策略名错误、scope 错误、行情错误：保存 `failed` 记录，并由 API/CLI 返回原有错误语义。API 第一阶段返回 HTTP 400。
- 策略内部 bug、指标代码异常等非预期异常：最外层捕获 `Exception`，保存 `failed` 记录，写入 `type`、`message`、`traceback`。API 返回 HTTP 500，CLI 退出码非 0，并保留错误输出，避免 `running` 长期残留。
- 成功结果序列化失败：在 `save_success()` 前对 `StrategyResult.to_dict()` 结果执行 `json.dumps()`。如果失败，将本次运行转为 `failed` 记录，错误类型保存为序列化异常类型，API 返回 HTTP 500。
- JSON 文件损坏：`get()` 和 `list()` 抛出 `ValueError`；API 返回 HTTP 500。第一期不做自动修复。
- `.tmp` 临时文件：`list()` 和 `get()` 忽略，不作为有效回测记录。
- `running` 残留：如果进程在运行中被强制终止，记录会停留在 `running`。第一期只展示原状态，不自动判断 stale，也不自动改写。
- 结果序列化：只持久化 `StrategyResult.to_dict()` 返回的 JSON 可序列化结构；如出现 `numpy` 标量等不可序列化对象，应在 `to_dict()` 边界转换，或由序列化验证转为失败记录。
- 文件规模：第一期面向个人使用，假设记录数小于 1000。10 年日线回测约 2500 个净值点，单条 JSON 体量通常可接受。列表默认返回最近 100 条，后续再引入索引文件、分页或数据库。

## 测试策略

新增测试覆盖：

- `BacktestRunStore` 能创建 running 记录。
- `save_success()` 保存完整结果并能读取。
- `save_failure()` 保存错误信息。
- `save_failure()` 将异常堆栈字符串写入文件。
- 写入使用 `.tmp` 加 `os.replace()` 原子替换，`list()` 忽略 `.tmp` 文件。
- `list()` 按 `created_at` 倒序返回摘要。
- `list()` 默认限制最近 100 条，并预留 `offset=0` 参数。
- `list()` 从 `result["metrics"]["total_return"]` 和 `result["metrics"]["max_drawdown"]` 安全提取摘要指标，缺失时返回 `null`。
- `running` 残留记录会按 `running` 原状态返回，不做自动清理。
- 时间戳为 UTC ISO 8601 字符串，并统一以 `+00:00` 结尾。
- 相对 `result_dir` 会被解析到项目根目录下。
- `save_success()` 前的 JSON 序列化验证能识别 `numpy` 标量等不可序列化对象，并转为 failed 记录。
- `POST /strategy/run` 成功时返回 `backtest_id` 并写入文件。
- `POST /strategy/run` 业务失败时保存 failed 记录，并通过 `JSONResponse` 返回字符串 `detail` 与顶层 `backtest_id`。
- `POST /strategy/run` 非预期异常时保存 failed 记录，记录 traceback，并返回 HTTP 500。
- `GET /backtests` 返回摘要列表。
- `GET /backtests/{backtest_id}` 返回详情，失败记录中包含完整 `error.traceback`。
- CLI `strategy run` 输出 `backtest_id` 并写入文件。

## 第一阶段实施顺序

1. 新增 `app/backtest/runs.py`，实现文件存储模型、UTC `+00:00` 时间戳、`os.replace()` 原子写入、序列化验证、默认列表限制、`offset` 预留和 `BacktestRunStore`。
2. 新增 `app/api/routes/backtests.py`，实现列表与详情查询。
3. 改造 `POST /strategy/run`，保存成功和失败记录，成功响应新增 `backtest_id`，业务失败通过 `JSONResponse` 保持字符串 `detail` 并新增顶层 `backtest_id`，非预期异常返回 HTTP 500。
4. 改造 CLI `strategy run`，保存成功结果并输出 `backtest_id`。
5. 更新开发日志。
6. 运行 `pytest` 和 `ruff`。
