"""pytest 全局配置。

为什么需要覆盖 ``tmp_path`` / ``tmpdir``：
本机（Windows + DSH 沙箱）里 ``tempfile.mkdtemp`` 以 0o700 创建目录后，
当前进程反而无法 ``listdir`` 它（``PermissionError: [WinError 5]``），
pytest 内建的 ``tmp_path`` 正好走这条路径，于是所有用到它的用例直接 ERROR。
这里改成用 ``os.makedirs``（默认权限）在工作区内建目录，行为等价、可读写。
"""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

import pytest

BASE = Path(os.environ.get("QBW_TEST_TMP") or (Path.cwd() / "_testtmp"))


def _new_dir(name: str) -> Path:
    BASE.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)[:40]
    path = BASE / f"{safe}-{uuid.uuid4().hex[:8]}"
    os.makedirs(path, exist_ok=True)
    return path


@pytest.fixture(autouse=True)
def _isolate_settings_cache():
    """每个用例前后都清掉 ``get_settings`` 的 lru_cache。

    ``get_settings`` 用 ``@lru_cache(maxsize=1)`` 缓存全局配置；只要有用例用
    ``monkeypatch.setenv`` 改了 ``QUANT_DATA_DIR`` 并把缓存填满，后面的用例就会
    拿到指向临时目录的配置（表现为「数据明明在却没找到」）。这里强制每例重新加载。
    """
    from app.core.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def tmp_path(request) -> Path:
    path = _new_dir(request.node.name)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def tmpdir(request):
    import py.path

    path = _new_dir(request.node.name)
    yield py.path.local(str(path))
    shutil.rmtree(path, ignore_errors=True)
