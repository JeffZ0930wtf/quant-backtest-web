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

这些能力在文件存储模型稳定后再进入后续阶段。

## 存储结构

第一期使用 JSON 文件：

```text
results/backtests/<backtest_id>.json
```

`results/` 目录已经被 `.gitignore` 忽略，真实回测结果不会进入 Git。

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
- `scope`: `dict`
- `status`: `BacktestRunStatus`
- `created_at`: ISO 8601 字符串，Asia/Shanghai 本地时间。
- `started_at`: ISO 8601 字符串。
- `finished_at`: ISO 8601 字符串或 `null`。
- `result`: `dict` 或 `null`，成功时保存 `StrategyResult.to_dict()`。
- `error`: `dict` 或 `null`。

`error` 结构：

- `type`: `str`
- `message`: `str`

第一期只保存可 JSON 序列化内容，不保存 DataFrame、Python 对象或异常堆栈。

## 存储服务

新增 `app/backtest/runs.py`。

### `BacktestRunStore`

职责：

- 根据 `result_dir` 创建 `results/backtests/`。
- 创建 `running` 记录。
- 保存成功结果。
- 保存失败错误。
- 读取单条记录。
- 按 `created_at` 倒序列出记录摘要。

方法：

- `create(strategy_name, scope) -> BacktestRunRecord`
- `save_success(record, result) -> BacktestRunRecord`
- `save_failure(record, error) -> BacktestRunRecord`
- `get(backtest_id) -> BacktestRunRecord`
- `list() -> list[BacktestRunSummary]`

`get()` 找不到文件时抛出 `FileNotFoundError`，API 层转换为 HTTP 404。

### `BacktestRunSummary`

列表接口只返回摘要，避免一次性加载过大的完整结果。

字段：

- `backtest_id`
- `strategy_name`
- `status`
- `created_at`
- `finished_at`
- `total_return`
- `max_drawdown`

若回测失败或结果为空，`total_return` 和 `max_drawdown` 为 `null`。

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
- 如果策略运行失败，第一期继续返回 HTTP 400，同时保存 `failed` 记录。失败响应可以包含 `backtest_id`：

```json
{
  "detail": {
    "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
    "message": "Unknown strategy: missing-strategy"
  }
}
```

### `GET /backtests`

返回：

```json
[
  {
    "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
    "strategy_name": "ma5-cross",
    "status": "success",
    "created_at": "2026-06-29T10:00:00+08:00",
    "finished_at": "2026-06-29T10:00:01+08:00",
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

第一期不新增历史列表 CLI；后续如需要再增加 `backtest list` 和 `backtest show`。

## 错误处理

- `result_dir` 不存在：自动创建。
- 回测成功但保存文件失败：向调用方抛出错误，因为结果无法进入系统历史。
- 策略名错误、scope 错误、行情错误：保存 `failed` 记录，并由 API/CLI 返回原有错误语义。
- JSON 文件损坏：`get()` 和 `list()` 抛出 `ValueError`；API 返回 HTTP 500。第一期不做自动修复。

## 测试策略

新增测试覆盖：

- `BacktestRunStore` 能创建 running 记录。
- `save_success()` 保存完整结果并能读取。
- `save_failure()` 保存错误信息。
- `list()` 按 `created_at` 倒序返回摘要。
- `POST /strategy/run` 成功时返回 `backtest_id` 并写入文件。
- `POST /strategy/run` 失败时保存 failed 记录。
- `GET /backtests` 返回摘要列表。
- `GET /backtests/{backtest_id}` 返回详情。
- CLI `strategy run` 输出 `backtest_id` 并写入文件。

## 第一阶段实施顺序

1. 新增 `app/backtest/runs.py`，实现文件存储模型和 `BacktestRunStore`。
2. 新增 `app/api/routes/backtests.py`，实现列表与详情查询。
3. 改造 `POST /strategy/run`，保存成功和失败记录，并返回 `backtest_id`。
4. 改造 CLI `strategy run`，保存成功结果并输出 `backtest_id`。
5. 更新开发日志。
6. 运行 `pytest` 和 `ruff`。
