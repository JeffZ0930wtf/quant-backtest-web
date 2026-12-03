"""用前复权价重建 B1（J<13）面板 → data/screen/b1_daily_qfq.parquet。"""

import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from app.screener.b1_panel import compute_b1_rows, to_qfq


def work(path_str: str):
    path = Path(path_str)
    code = path.parent.name[len("code="):]
    try:
        raw = pd.read_parquet(path)
    except Exception:  # noqa: BLE001
        return None
    rows = compute_b1_rows(to_qfq(raw))
    if rows.empty:
        return None
    rows = rows.assign(code=code)
    return rows[["trade_date", "code", "score"]]


def main():
    root = Path("data/stock/daily")
    paths = [str(p / "data.parquet") for p in sorted(root.iterdir())
             if p.is_dir() and p.name.startswith("code=") and (p / "data.parquet").exists()]
    print("stocks", len(paths), flush=True)
    started = time.time()
    chunks = []
    with ProcessPoolExecutor(max_workers=12) as pool:
        for index, rows in enumerate(pool.map(work, paths, chunksize=16), start=1):
            if index % 500 == 0:
                print(f"{index}/{len(paths)} {time.time()-started:.0f}s", flush=True)
            if rows is not None:
                chunks.append(rows)
    panel = pd.concat(chunks, ignore_index=True).sort_values(["trade_date", "code"])
    out = Path("data/screen/b1_daily_qfq.parquet")
    out.parent.mkdir(parents=True, exist_ok=True)
    panel.to_parquet(out, index=False)
    print("rows", len(panel), "codes", panel["code"].nunique(),
          "days", panel["trade_date"].nunique(), f"{time.time()-started:.0f}s", flush=True)


if __name__ == "__main__":
    main()
