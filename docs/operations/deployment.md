# 部署与日常维护

## 当前环境

- 应用根：`/home/qbw-user/private/qbw`。
- 兼容入口：`/home/qbw-user/qbw` 指向应用根。
- Python 环境：`/home/qbw-user/quant-venv`，使用现有 Python 3.12 与已安装依赖。
- Web 监听：`0.0.0.0:8777`。
- 应用配置：`config/settings.toml`；回测引擎默认环境单独保存在 `config/engine_environment.json`。该 JSON 是运行配置，不纳入源码发布清单或源码包；备份环境时需单独记录文件原先是否存在，并在存在时将原件放入受限备份。
- 回测引擎环境可在网页设置页的“回测引擎默认环境”编辑，也可通过 `GET /settings/engine-environment` 读取、`PUT /settings/engine-environment` 保存。保存只影响之后的新回测；单次回测仍可使用自己的环境覆盖值。
- 凭据由环境或受限配置加载，不写入本文。

启动入口：

```bash
cd /home/qbw-user/private/qbw
/home/qbw-user/quant-venv/bin/python scripts/operations/serve.py --host 0.0.0.0 --port 8777
```

后台启动沿用服务器已有方式时，先确认没有同端口的应用实例，再使用：

```bash
cd /home/qbw-user/private/qbw
setsid nohup /home/qbw-user/quant-venv/bin/python scripts/operations/serve.py --host 0.0.0.0 --port 8777 >> logs/serve.log 2>&1 < /dev/null &
```

`scripts/serve.py` 和 `scripts/daily_update.py` 保留为外部旧启动脚本的薄兼容入口；实际实现分别位于 `scripts/operations/` 和 `scripts/ingestion/`。后续命令使用分类后的正式入口。

## 定时任务与写入范围

APScheduler 随 FastAPI 生命周期启动和停止。当前目标是工作日北京时间 18:30 仅更新数据；信号计算处于暂停状态。`GET /health` 返回实际调度状态，部署后应据此核对；不能根据文档推断任务已执行成功。

数据更新任务会写有效 `settings.paths.data_dir` 下的市场数据，并把 AMV 配对值与日期写入 `data/series/amv/`；可选参考 CSV 位于 `data/reference/amv/`。`amv_bt/data/` 只作为显式 legacy 参考目录，维护任务不再写活动 AMV 序列到该目录。更新状态写入 `results/last_update.json`。信号计算暂停期间，不应期待新的 `results/signals/` 写入；已有信号与回测记录仍是运行数据，应由源码回滚保留。维护批次、筛选结果和回测运行状态保存在运行结果目录；实际源码、参数与执行政策作为回测历史的自动快照保存，相关源码文件位于 `strategies/.qbw/`。这些运行文件不进入源码发布包。单引擎源码包仅管理明确列出的策略源码文件；未知用户策略和 `.qbw` 内容继续受保护。维护时应确认相关子进程已退出，避免数据更新与源码切换同时发生。

AMV 数据归并使用精确 allowlist、外置归档和 SHA-256 校验。停止维护写入并核实运行时数据根后，按 [AMV 数据布局与迁移](amv-data-layout.md) 执行 staging 与发布迁移；不要把迁移归档工具直接指向生产环境以外未审阅的路径。迁移和源码回滚的发布步骤及保留后续 AMV 追加数据的要求见 [源码基线](source-baseline.md)。

## 日常检查

```bash
curl -fsS http://127.0.0.1:8777/health
```

网页入口为 `/app`，接口文档为 `/docs`。端口是否能从其他机器访问取决于现有网络配置；本次文件整理不改变网络规则。

停止服务应先根据监听进程核对 PID、用户和工作目录，再向确认的应用进程发送正常终止信号。不要用泛化的进程名批量终止 Python。

## 测试与发布

自动化测试和迁移验证在独立 staging 中执行，使用隔离的数据、结果、用户策略和配置目录，关闭调度。测试不得通过可写软链接指向生产数据，不携带生产凭据。

```bash
/home/qbw-user/quant-venv/bin/python -m pytest -q tests -p no:cacheprovider
```

先在原样副本建立测试基线，再与整理版比较。具体执行目录、环境与结果记在每次发布的验证记录中。

实际部署版本与验收证据以对应发布目录中的记录为准；2026-12-09 策略与环境边界批次以 `metadata.json`、`deployed.json`、`release-drill.json`、`verification.json` 为权威证据。材料不齐备时不得执行源码 `switch`。本次候选基线、精确文件数、环境备份与证据文件说明见 [源码基线](source-baseline.md)；本文不表示该候选已部署。
源码版本和恢复方式见 [源码基线](source-baseline.md)。
