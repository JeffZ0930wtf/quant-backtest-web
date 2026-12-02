"""把全 A 股的日线（含复权因子）灌进本地 parquet。

每只股票两次调用：``daily``（不复权 OHLCV）+ ``adj_factor``（复权因子），合并后
``hfq = close * adj_factor`` 由存储层在读的时候算，这里只保证两列都在。

用法::

    python scripts/sync_all_a.py --limit 20            # 先拿 20 只看通路
    python scripts/sync_all_a.py --workers 8           # 全量（约 5500 只）
    python scripts/sync_all_a.py --only-missing        # 断点续跑：跳过已有 parquet 的
    python scripts/sync_all_a.py --codes 000001.SZ,600519.SH

注意：tushare 单次 ``daily`` 最多 6000 行，按「一只股票一次」取不会被截断；
按「一个交易日一次」取全市场（5000+ 行）也够，但那样要 2500 次调用、更难续跑。
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.secrets import resolve_tushare_token  # noqa: E402
from app.data.providers.tushare_provider import HttpTushareClient  # noqa: E402
from app.data.storage.parquet_store import MarketDataStore  # noqa: E402
from app.market.scope import AssetType  # noqa: E402

DAILY_FIELDS = "ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount"
_LOCK = threading.Lock()
_RATE_LOCK = threading.Lock()
_GATE = {"next": 0.0, "interval": 1.0 / 3.0}


def _throttle(interval: float) -> None:
    if interval <= 0:
        return
    with _RATE_LOCK:
        now = time.time()
        wait = _GATE["next"] - now
        if wait > 0:
            time.sleep(wait)
        _GATE["next"] = max(now, _GATE["next"]) + interval


def _query(client: HttpTushareClient, api: str, **params: object) -> pd.DataFrame:
    """带限速与「频率超限」退避重试的查询。"""
    interval = float(_GATE["interval"])
    last = ""
    for attempt in range(5):
        _throttle(interval)
        try:
            return client.query(api, **params)
        except ValueError as exc:
            last = str(exc)
            if "频率" in last:
                time.sleep(3 * (attempt + 1))
                continue
            raise
    raise ValueError(last)


def build_client() -> HttpTushareClient:
    settings = get_settings()
    token, _source = resolve_tushare_token(settings.tushare.token)
    if not token:
        raise SystemExit("没有可用的 tushare token，请先在页面设置里填，或设置 TUSHARE_TOKEN")
    return HttpTushareClient(token)


def sync_one(
    client: HttpTushareClient,
    store: MarketDataStore,
    code: str,
    *,
    start: str | None,
    end: str | None,
    overwrite: bool,
) -> tuple[str, int, str]:
    try:
        daily = _query(client, "daily", ts_code=code, start_date=start, end_date=end, fields=DAILY_FIELDS)
        if daily.empty:
            return code, 0, "empty"
        adj = _query(client, "adj_factor", ts_code=code, start_date=start, end_date=end)
        if not adj.empty:
            daily = daily.merge(adj[["trade_date", "adj_factor"]], on="trade_date", how="left")
        else:
            daily["adj_factor"] = 1.0
        daily["adj_factor"] = pd.to_numeric(daily["adj_factor"], errors="coerce").fillna(1.0)
        daily = daily.drop_duplicates(subset=["trade_date"])
        store.write_daily_bars(daily, asset_type=AssetType.STOCK, code=code, overwrite=overwrite)
        return code, len(daily), "ok"
    except (ValueError, OSError) as exc:
        return code, 0, f"error: {exc}"


def main() -> int:
    parser = argparse.ArgumentParser(description="同步全 A 日线")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--start", default=None, help="YYYYMMDD，默认取本地 trade_cal 首日")
    parser.add_argument("--end", default=None)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 只（0=全部）")
    parser.add_argument("--codes", default="", help="逗号分隔的 ts_code 列表")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--only-missing", action="store_true", help="跳过已有 parquet 的标的")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--rate", type=float, default=3.0, help="每秒请求数（tushare 单接口 200/分钟）")
    args = parser.parse_args()
    _GATE["interval"] = 1.0 / args.rate if args.rate > 0 else 0.0

    settings = get_settings()
    data_dir = Path(args.data_dir) if args.data_dir else Path(settings.paths.data_dir)
    store = MarketDataStore(base_dir=data_dir)
    client = build_client()

    basic_path = data_dir / "universe" / "stock_basic.parquet"
    if not basic_path.exists():
        raise SystemExit("缺少 data/universe/stock_basic.parquet，请先跑 scripts/build_universe.py")
    basic = pd.read_parquet(basic_path)

    if args.codes:
        codes = [value.strip() for value in args.codes.split(",") if value.strip()]
    else:
        codes = basic["ts_code"].astype(str).tolist()

    if args.only_missing:
        codes = [code for code in codes if not store.has_daily_bars(AssetType.STOCK, code)]
    if args.limit:
        codes = codes[: args.limit]

    print(f"待同步 {len(codes)} 只，workers={args.workers}，区间 {args.start or '最早'}~{args.end or '最新'}")
    started = time.time()
    ok = empty = failed = 0
    rows = 0
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(
                sync_one,
                client,
                store,
                code,
                start=args.start,
                end=args.end,
                overwrite=args.overwrite,
            ): code
            for code in codes
        }
        for index, future in enumerate(as_completed(futures), start=1):
            code, count, status = future.result()
            if status == "ok":
                ok += 1
                rows += count
            elif status == "empty":
                empty += 1
            else:
                failed += 1
                failures.append(f"{code} {status}")
            if index % 100 == 0:
                elapsed = time.time() - started
                speed = index / elapsed if elapsed else 0
                eta = (len(codes) - index) / speed if speed else 0
                with _LOCK:
                    print(
                        f"  {index}/{len(codes)} · ok={ok} empty={empty} fail={failed} "
                        f"· {rows} 行 · {speed:.1f} 只/秒 · 剩余 {eta / 60:.1f} 分钟"
                    )

    print(f"完成：ok={ok} empty={empty} fail={failed} · 共 {rows} 行 · 用时 {(time.time() - started) / 60:.1f} 分钟")
    if failures:
        print("失败清单（前 20 条）：")
        for line in failures[:20]:
            print("  " + line)
        failed_path = data_dir / "universe" / "sync_failures.txt"
        failed_path.write_text("\n".join(failures), encoding="utf-8")
        print(f"完整清单写入 {failed_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
