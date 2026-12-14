"""本地启动入口：``python scripts/operations/serve.py [--port 8000]``。

直接跑 uvicorn，并把临时目录指到工作区内（Windows 沙箱下系统 TEMP 不可写时会用到）。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script  # noqa: E402

ROOT = project_root_for_script(__file__)


def main() -> int:
    parser = argparse.ArgumentParser(description="启动 quant-backtest-web 本地服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="改代码自动重启（开发用）")
    args = parser.parse_args()

    tmp = ROOT / "_tmp"
    tmp.mkdir(exist_ok=True)
    os.environ.setdefault("TMP", str(tmp))
    os.environ.setdefault("TEMP", str(tmp))
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)

    import uvicorn

    print(f"服务地址: http://{args.host}:{args.port}/app")
    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
