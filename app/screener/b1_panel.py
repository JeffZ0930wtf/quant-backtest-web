"""B1 选股的逐日名单（预计算面板）。

B1 的四个条件里，前三条能写成截面表达式，第四条（过去一个月「放量上涨、缩量下跌」）
需要对上涨日/下跌日分别取成交量均值，表达式 DSL 无法表达，所以在 pandas 里向量化算。

:func:`build_b1_panel` 把全市场每只股票每一天是否命中 B1 算出来，落盘成
``data/screen/b1_daily.parquet``（列：``trade_date, code, score``），回测时只查表，
避免逐日跑 ``PanelScreener``（冷启动每天几十秒，十年不可行）。

口径与网页选股一致：**用不复权收盘/成交量**（``PanelScreener.frame`` 读的就是原始 parquet）。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

#: 与 ``app.screener.presets.PRESETS["b1"].defaults`` 保持一致
B1_DEFAULTS: Dict[str, Any] = {"window": 20, "ratio": 1.0, "min_days": 3, "j_max": 13.0}

#: 面板格式版本，算法变了就 +1，旧的缓存会被忽略
PANEL_VERSION = 3


def panel_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "screen" / "b1_daily.parquet"


def meta_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "screen" / "b1_daily.json"


def _volume_column(frame: pd.DataFrame) -> str:
    for name in ("volume", "vol"):
        if name in frame.columns:
            return name
    msg = "行情数据缺少 volume / vol 列"
    raise ValueError(msg)



def to_qfq(frame: pd.DataFrame) -> pd.DataFrame:
    """前复权：OHLC × adj_factor / adj_factor[-1]（与 b1_gate.prepare_bars 同口径）。"""
    if frame is None or "adj_factor" not in frame.columns:
        return frame
    adj = pd.to_numeric(frame["adj_factor"], errors="coerce")
    if adj.isna().all():
        return frame
    adj = adj.ffill().bfill()
    last = float(adj.iloc[-1])
    if not np.isfinite(last) or last <= 0:
        return frame
    factor = (adj / last).to_numpy(dtype=float)
    out = frame.copy()
    for col in ("open", "high", "low", "close"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=float) * factor
    return out


def compute_b1_rows(
    frame: pd.DataFrame,
    *,
    window: int = 20,
    ratio: float = 1.0,
    min_days: int = 3,
    j_max: float = 13.0,
) -> pd.DataFrame:
    """单只股票：返回命中 B1 的 ``(trade_date, score)``。

    score = 过去 ``window`` 个交易日「上涨日均量 / 下跌日均量」，越大越「放量涨、缩量跌」。
    """
    if frame is None or len(frame) < 70:
        return pd.DataFrame(columns=["trade_date", "score"])
    data = frame
    if "trade_date" not in data.columns:
        data = data.reset_index()
    dates = data["trade_date"].astype(str).str.replace("-", "", regex=False)
    close = pd.to_numeric(data["close"], errors="coerce")
    volume = pd.to_numeric(data[_volume_column(data)], errors="coerce")

    ma5 = close.rolling(5, min_periods=5).mean()
    ma10 = close.rolling(10, min_periods=10).mean()
    ma20 = close.rolling(20, min_periods=20).mean()
    ma60 = close.rolling(60, min_periods=60).mean()
    bull = (ma5 + ma10 + ma20 + ma60) / 4.0
    trend = close.ewm(span=10, adjust=False).mean().ewm(span=10, adjust=False).mean()
    vol_ma5 = volume.rolling(5, min_periods=5).mean()

    pct = close.pct_change() * 100.0
    up = volume.where(pct > 0)
    down = volume.where(pct < 0)
    up_mean = up.rolling(window, min_periods=1).mean()
    down_mean = down.rolling(window, min_periods=1).mean()
    up_days = up.notna().rolling(window, min_periods=1).sum()
    down_days = down.notna().rolling(window, min_periods=1).sum()
    score = up_mean / down_mean.replace(0.0, np.nan)

    low = pd.to_numeric(data["low"], errors="coerce") if "low" in data.columns else None
    high = pd.to_numeric(data["high"], errors="coerce") if "high" in data.columns else None
    if low is not None and high is not None:
        lowest = low.rolling(9, min_periods=9).min()
        highest = high.rolling(9, min_periods=9).max()
        span = (highest - lowest).replace(0.0, np.nan)
        rsv = (close - lowest) / span * 100.0
        k_line = rsv.ewm(alpha=1.0 / 3.0, adjust=False).mean()
        d_line = k_line.ewm(alpha=1.0 / 3.0, adjust=False).mean()
        j_value = 3.0 * k_line - 2.0 * d_line
    else:  # 没有高低价就算不出来，按不命中处理
        j_value = pd.Series(np.nan, index=close.index)

    hit = (
        (volume <= vol_ma5)
        & (trend > bull)
        & (close > bull)
        & (up_days >= min_days)
        & (down_days >= min_days)
        & (score >= float(ratio))
        & (j_value < float(j_max))
        & bull.notna()
        & vol_ma5.notna()
        & volume.notna()
        & (volume > 0)
    )
    out = pd.DataFrame({"trade_date": dates[hit].to_numpy(), "score": score[hit].to_numpy()})
    out["score"] = pd.to_numeric(out["score"], errors="coerce").round(6)
    return out.dropna(subset=["score"]).reset_index(drop=True)


def build_b1_panel(
    data_dir: str | Path,
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
    window: int = 20,
    ratio: float = 1.0,
    min_days: int = 3,
    j_max: float = 13.0,
    max_codes: Optional[int] = None,
    adjust: str = "qfq",
    progress: Optional[Callable[[int, int], None]] = None,
) -> pd.DataFrame:
    """扫描本地全部股票日线，生成逐日 B1 名单并写盘。返回长表。

    ``adjust="qfq"``（默认）先在每只股票内部做前复权再算条件，与回测口径一致。
    """
    data_dir = Path(data_dir)
    root = data_dir / "stock" / "daily"
    if not root.exists():
        msg = f"本地没有股票日线目录：{root}"
        raise FileNotFoundError(msg)
    codes: List[str] = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and child.name.startswith("code=") and (child / "data.parquet").exists():
            codes.append(child.name[len("code=") :])
    if max_codes:
        codes = codes[: int(max_codes)]

    total = len(codes)
    chunks: List[pd.DataFrame] = []
    started = time.time()
    for index, code in enumerate(codes, start=1):
        if progress is not None and (index == 1 or index % 200 == 0 or index == total):
            progress(index, total)
        try:
            raw = pd.read_parquet(root / f"code={code}" / "data.parquet")
        except Exception:  # noqa: BLE001 - 单只坏文件不该中断整批
            continue
        if adjust == "qfq":
            raw = to_qfq(raw)
        rows = compute_b1_rows(raw, window=window, ratio=ratio, min_days=min_days, j_max=j_max)
        if rows.empty:
            continue
        if start:
            rows = rows[rows["trade_date"] >= str(start)]
        if end:
            rows = rows[rows["trade_date"] <= str(end)]
        if rows.empty:
            continue
        rows = rows.assign(code=code)
        chunks.append(rows[["trade_date", "code", "score"]])
    panel = (
        pd.concat(chunks, ignore_index=True)
        if chunks
        else pd.DataFrame(columns=["trade_date", "code", "score"])
    )
    panel = panel.sort_values(["trade_date", "code"]).reset_index(drop=True)

    target = panel_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    panel.to_parquet(target, index=False)
    meta = {
        "version": PANEL_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elapsed_seconds": round(time.time() - started, 1),
        "codes_scanned": total,
        "rows": int(len(panel)),
        "days": int(panel["trade_date"].nunique()) if len(panel) else 0,
        "params": {"window": window, "ratio": ratio, "min_days": min_days,
                   "j_max": j_max, "adjust": adjust},
        "first_date": str(panel["trade_date"].min()) if len(panel) else "",
        "last_date": str(panel["trade_date"].max()) if len(panel) else "",
    }
    meta_path(data_dir).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return panel


_CACHE: Dict[str, Tuple[float, Dict[str, List[Tuple[str, float]]]]] = {}


def load_b1_panel(data_dir: str | Path) -> Dict[str, List[Tuple[str, float]]]:
    """读取面板 → ``{trade_date: [(code, score), ...]}``（按 score 降序）。

    文件不存在时返回空字典（策略会给出友好提示）。按文件 mtime 缓存。
    """
    path = panel_path(data_dir)
    if not path.exists():
        return {}
    key = str(path)
    stamp = path.stat().st_mtime
    cached = _CACHE.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    frame = pd.read_parquet(path)
    mapping: Dict[str, List[Tuple[str, float]]] = {}
    for date, group in frame.groupby("trade_date", sort=False):
        pairs = sorted(
            ((str(code), float(score)) for code, score in zip(group["code"], group["score"])),
            key=lambda item: (-item[1], item[0]),
        )
        mapping[str(date)] = pairs
    _CACHE[key] = (stamp, mapping)
    return mapping
