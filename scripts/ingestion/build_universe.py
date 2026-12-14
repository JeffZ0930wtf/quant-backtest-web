"""构建 point-in-time 股票池需要的三张基础表。

产出（默认写到 ``qbw/data/universe/``）：

* ``stock_basic.parquet`` —— 上市 + 退市 + 暂停上市的全部股票，带 ``list_date`` / ``delist_date``。
  这是还原「某天有哪些股票」的核心表。
* ``namechange.parquet`` —— 历史更名记录（可选，``--namechange`` 开启），用来还原「当时是否 ST」。
* ``suspend_d.parquet`` —— 停牌记录（可选，``--suspend`` 开启），用来还原「当时是否停牌」。

用法::

    python scripts/ingestion/build_universe.py                     # 只拉 stock_basic（3 次调用，几秒）
    python scripts/ingestion/build_universe.py --namechange        # 追加 ST 历史（每只一次调用，约 10 分钟）
    python scripts/ingestion/build_universe.py --suspend 20200101 20261130   # 追加停牌（每个交易日一次调用）

三张表都可以重复跑：``stock_basic`` 覆盖写，另两张按 ``ts_code``/``trade_date`` 增量合并。
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script, resolve_project_relative_path  # noqa: E402

ROOT = project_root_for_script(__file__)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.secrets import resolve_tushare_token  # noqa: E402
from app.data.providers.tushare_provider import HttpTushareClient  # noqa: E402

_RATE_LOCK = threading.Lock()

BASIC_FIELDS = (
    "ts_code,symbol,name,area,industry,market,exchange,list_status,list_date,delist_date,is_hs"
)


def build_client() -> HttpTushareClient:
    settings = get_settings()
    token, _source = resolve_tushare_token(settings.tushare.token)
    if not token:
        raise SystemExit("没有可用的 tushare token，请先在页面设置里填，或设置 TUSHARE_TOKEN")
    return HttpTushareClient(token)


def fetch_stock_basic(client: HttpTushareClient) -> pd.DataFrame:
    frames = []
    for status in ("L", "D", "P"):
        frame = client.query("stock_basic", list_status=status, fields=BASIC_FIELDS)
        frame["list_status"] = status
        frames.append(frame)
        print(f"  stock_basic list_status={status}: {len(frame)} 行")
    merged = pd.concat(frames, ignore_index=True)
    merged = merged.sort_values("ts_code").reset_index(drop=True)
    return merged


def fetch_namechange(
    client: HttpTushareClient, codes: list[str], workers: int, rate: float = 3.0
) -> pd.DataFrame:
    """逐只拉更名记录。

    tushare 对 ``namechange`` 限频 200 次/分钟，这里主动限速（默认 3 次/秒），
    并对「频率超限」做退避重试，避免整批失败。
    """
    frames: list[pd.DataFrame] = []
    done = 0
    started = time.time()
    interval = 1.0 / rate if rate > 0 else 0.0
    gate = {"next": time.time()}

    def throttle() -> None:
        if interval <= 0:
            return
        with _RATE_LOCK:
            now = time.time()
            wait = gate["next"] - now
            if wait > 0:
                time.sleep(wait)
            gate["next"] = max(now, gate["next"]) + interval

    def fetch_with_retry(code: str) -> pd.DataFrame:
        last_error = ""
        for attempt in range(4):
            throttle()
            try:
                return client.query("namechange", ts_code=code)
            except ValueError as exc:
                last_error = str(exc)
                if "频率" in last_error:
                    time.sleep(5 * (attempt + 1))
                    continue
                break
        print(f"  ! namechange {code} 失败：{last_error}")
        return pd.DataFrame()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_with_retry, code): code for code in codes}
        for future in as_completed(futures):
            code = futures[future]
            frame = future.result()
            if not frame.empty:
                frames.append(frame)
            done += 1
            if done % 200 == 0:
                print(f"  namechange {done}/{len(codes)} · {time.time() - started:.0f}s")
    if not frames:
        return pd.DataFrame()
    merged = pd.concat(frames, ignore_index=True)
    merged = merged.drop_duplicates(subset=["ts_code", "start_date", "name"])
    return merged.sort_values(["ts_code", "start_date"]).reset_index(drop=True)


def fetch_suspend(client: HttpTushareClient, start: str, end: str) -> pd.DataFrame:
    calendar = client.query("trade_cal", exchange="SSE", start_date=start, end_date=end, is_open="1")
    days = [str(value) for value in calendar["cal_date"].tolist()]
    frames = []
    for index, day in enumerate(days, start=1):
        try:
            frame = client.query("suspend_d", trade_date=day, suspend_type="S")
        except ValueError as exc:
            print(f"  ! suspend_d {day} 失败：{exc}")
            continue
        if not frame.empty:
            frames.append(frame)
        if index % 100 == 0:
            print(f"  suspend_d {index}/{len(days)} 天，累计 {sum(len(f) for f in frames)} 条")
    if not frames:
        return pd.DataFrame()
    merged = pd.concat(frames, ignore_index=True)
    return merged.drop_duplicates(subset=["ts_code", "trade_date"]).reset_index(drop=True)


def write_parquet(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    print(f"  写入 {path} · {len(frame)} 行 · {path.stat().st_size / 1024:.0f}KB")


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 PIT 股票池基础表")
    parser.add_argument("--data-dir", default=None, help="仓库 data 目录，默认取配置")
    parser.add_argument("--namechange", action="store_true", help="同时拉取历史更名（ST 判定）")
    parser.add_argument("--namechange-max", type=int, default=0, help="最多拉多少只（0=全部）")
    parser.add_argument("--suspend", nargs=2, metavar=("START", "END"), help="拉取停牌的日期区间")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--rate", type=float, default=3.0, help="namechange 每秒请求数（tushare 限 200/分钟）")
    parser.add_argument("--skip-basic", action="store_true", help="跳过 stock_basic（已有表时用，只补 namechange/suspend）")
    args = parser.parse_args()

    settings = get_settings()
    data_dir = (
        Path(args.data_dir)
        if args.data_dir
        else resolve_project_relative_path(settings.paths.data_dir, ROOT)
    )
    out_dir = data_dir / "universe"
    client = build_client()

    print("== 1. stock_basic ==")
    basic_path = out_dir / "stock_basic.parquet"
    if args.skip_basic and basic_path.exists():
        basic = pd.read_parquet(basic_path)
        print(f"  跳过拉取，复用 {basic_path} · {len(basic)} 行")
    else:
        basic = fetch_stock_basic(client)
        write_parquet(basic, basic_path)
    delisted = int((basic["list_status"] == "D").sum())
    print(f"  上市 {int((basic['list_status'] == 'L').sum())} · 退市 {delisted} · 暂停 {int((basic['list_status'] == 'P').sum())}")

    if args.namechange:
        codes = basic["ts_code"].tolist()
        if args.namechange_max:
            codes = codes[: args.namechange_max]
        print(f"== 2. namechange（{len(codes)} 只，workers={args.workers}）==")
        changed = fetch_namechange(client, codes, args.workers, args.rate)
        if changed.empty:
            print("  ! 没有拿到任何更名记录，跳过写入")
        else:
            write_parquet(changed, out_dir / "namechange.parquet")

    if args.suspend:
        start, end = args.suspend
        print(f"== 3. suspend_d {start}~{end} ==")
        suspended = fetch_suspend(client, start, end)
        if suspended.empty:
            print("  ! 没有拿到停牌记录，跳过写入")
        else:
            write_parquet(suspended, out_dir / "suspend_d.parquet")

    print("完成。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
