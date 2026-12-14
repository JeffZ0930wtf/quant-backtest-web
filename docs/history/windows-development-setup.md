> 历史资料：保留原始记录。当前目录、部署方式和有效接口约定请从 [项目入口](../../README.md) 查阅。

# 开发环境说明

## 当前开发目录

电脑A 后续统一使用：

```text
D:\Desktop\quant-backtest-web
```

电脑B 当前日志记录的目录为：

```text
E:\quant-backtest-web
```

两台电脑目录可以不同，但必须通过本机 `.env` 或 `config/settings.toml` 配置数据目录，不要把真实本机路径写死进测试。

## Python 环境

推荐 Python 版本：

```text
Python 3.10.x
```

电脑A 当前固定使用 D 盘纯英文路径 Python：

```text
D:\Python310\python.exe
```

这样可以避免 Windows 虚拟环境启动器在中文用户名路径下解析失败。若需要重建虚拟环境，使用：

```powershell
cd D:\Desktop\quant-backtest-web
D:\Python310\python.exe -m venv --clear .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

电脑A 已创建项目虚拟环境：

```text
D:\Desktop\quant-backtest-web\.venv
```

激活环境：

```powershell
cd D:\Desktop\quant-backtest-web
.\.venv\Scripts\Activate.ps1
```

安装开发依赖：

```powershell
python -m pip install -r requirements-dev.txt
```

如果需要尽量复现提交时的精确包版本：

```powershell
python -m pip install -r requirements-lock.txt
```

## 本地配置

复制配置模板：

```powershell
Copy-Item .env.example .env
Copy-Item config/settings.example.toml config/settings.toml
```

不要提交以下文件：

```text
.env
config/settings.toml
```

电脑A 建议本地配置：

```text
QUANT_DATA_DIR=D:/Desktop/quant-backtest-web/data
```

电脑B 可以继续使用：

```text
QUANT_DATA_DIR=E:/quant-backtest-web/data
```

## 常用命令

启动后端：

```powershell
python -m uvicorn app.main:app --reload
```

运行测试：

```powershell
python -m pytest
```

运行代码检查：

```powershell
python -m ruff check .
```

检查 Git 状态：

```powershell
git status --short --ignored
```

## Git 同步流程

开始开发前：

```powershell
git pull --rebase
```

结束开发后：

```powershell
git add .
git commit -m "描述本次改动"
git push
```

## 数据同步原则

- 真实 Parquet 行情数据不进 Git。
- `.venv`、缓存、日志、本地数据库不进 Git。
- 同一时间只允许一台电脑执行数据同步任务。
- 若使用云盘同步数据，必须等待云盘显示同步完成后再切换电脑。
