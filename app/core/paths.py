"""仓库内共享的路径常量。

项目有两种放法，两种都要能用：

1. **嵌套**（推荐，本地开发）：``private/qbw/amv_bt``（研究代码与 0AMV 参考数据在服务仓库里面）
2. **同级**（服务器部署）：``~/qbw`` 与 ``~/amv_bt`` 并排

所以凡是「找 amv_bt」的地方都走 :func:`amv_bt_root`，不要写死 ``../amv_bt``。
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent


def amv_bt_root() -> Path:
    """返回 amv_bt 目录：优先仓库内，其次同级；都不存在时返回同级候选（供报错用）。"""

    env = os.environ.get("QBW_AMV_BT_DIR", "").strip()
    if env:
        return Path(env)
    nested = PROJECT_ROOT / "amv_bt"
    sibling = PROJECT_ROOT.parent / "amv_bt"
    if nested.is_dir():
        return nested
    if sibling.is_dir():
        return sibling
    return sibling


def amv_bt_data_dir() -> Path:
    return amv_bt_root() / "data"
