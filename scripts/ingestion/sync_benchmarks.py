"""补齐基准指数与对应的规模最大 ETF 的日线数据。

用法（在仓库根目录）：
    python scripts/ingestion/sync_benchmarks.py                 # 全量：10 个指数 + 10 只 ETF
    python scripts/ingestion/sync_benchmarks.py --only 510300.SH # 只补某几个代码
    python scripts/ingestion/sync_benchmarks.py --dry-run        # 只打印将要写入的内容

数据口径：
- 指数：tushare ``index_daily``，整段历史（1990 起），adj_factor 恒为 1.0。
- ETF：tushare ``fund_daily`` + ``fund_adj``，保存**不复权** OHLC 与 adj_factor，
  前复权由 ``DuckDBMarketData.history(adjust="qfq")`` 在读取时计算。
- 名称写进 ``data/asset_names.json``，供页面显示「中文名（代码）」与联想搜索。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
import pandas as pd

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script  # noqa: E402

ROOT = project_root_for_script(__file__)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.assets.catalog_service import upsert_asset_metadata  # noqa: E402
from app.data.storage.parquet_store import MarketDataStore  # noqa: E402

API_URL = "http://api.tushare.pro"
TOKEN_FILES = [
    ROOT / "amv_bt" / ".ts_token",
    ROOT.parent / "amv_bt" / ".ts_token",
    ROOT / ".ts_token",
]
INDEX_START = "19900101"
ETF_START = "19900101"

# key / 展示名 / 指数代码 / ETF 代码 / ETF 名称
BENCHMARKS = [
    ("shcomp", "上证指数", "000001.SH", "510210.SH", "富国上证综指ETF"),
    ("szcomp", "深证成指", "399001.SZ", "", ""),
    ("sz100", "深证100", "399330.SZ", "159901.SZ", "易方达深证100ETF"),
    ("chinext", "创业板指", "399006.SZ", "159915.SZ", "易方达创业板ETF"),
    ("star50", "科创50", "000688.SH", "588000.SH", "华夏上证科创板50成份ETF"),
    ("hs300", "沪深300", "000300.SH", "510300.SH", "华泰柏瑞沪深300ETF"),
    ("sse50", "上证50", "000016.SH", "510050.SH", "华夏上证50ETF"),
    ("csiA500", "中证A500", "000510.SH", "563360.SH", "华泰柏瑞中证A500ETF"),
    ("csi1000", "中证1000", "000852.SH", "512100.SH", "南方中证1000ETF"),
    ("csi2000", "中证2000", "932000.CSI", "563300.SH", "华泰柏瑞中证2000ETF"),
    ("divlow", "红利低波", "H30269.CSI", "512890.SH", "华泰柏瑞中证红利低波动ETF"),
    ("divlow_tr", "红利低波全收益", "H20269.CSI", None, None),
]

PINYIN = {
    "000001.SH": ("shangzhengzhishu", "szzs"),
    "399001.SZ": ("shenzhengchengzhi", "szcz"),
    "399006.SZ": ("chuangyebanzhi", "cybz"),
    "000688.SH": ("kechuang50", "kc50"),
    "000300.SH": ("hushan300", "hs300"),
    "000016.SH": ("shangzheng50", "sz50"),
    "000510.SH": ("zhongzhenga500", "zza500"),
    "000852.SH": ("zhongzheng1000", "zz1000"),
    "932000.CSI": ("zhongzheng2000", "zz2000"),
    "H30269.CSI": ("honglvdibo", "hldb"),
    "H20269.CSI": ("honglvdiboquerenshou", "hldbqs"),
    "510210.SH": ("fuguoshangzhengzongzhi", "fgszzz"),
    "159901.SZ": ("yifangdashenzheng100", "yfdsz100"),
    "159915.SZ": ("yifangdachuangyeban", "yfdcyb"),
    "588000.SH": ("huaxiakechuang50", "hxkc50"),
    "510300.SH": ("huataiboraihushan300", "htbrhs300"),
    "510050.SH": ("huaxiashangzheng50", "hxsz50"),
    "563360.SH": ("huataibo raizhongzhenga500", "htbrzza500"),
    "512100.SH": ("nanfangzhongzheng1000", "nfzz1000"),
    "563300.SH": ("huataiboraizhongzheng2000", "htbrzz2000"),
    "512890.SH": ("huataiboraizhongzhenghonglvdibo", "htbrzzhldb"),
}
PINYIN["563360.SH"] = ("huataiboraizhongzhenga500", "htbrzza500")


def token() -> str:
    env = os.environ.get("TUSHARE_TOKEN", "").strip()
    if env:
        return env
    for path in TOKEN_FILES:
        if path.exists():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text
    raise SystemExit("找不到 tushare token：设置 TUSHARE_TOKEN 或放 ../amv_bt/.ts_token")


class Client:
    def __init__(self, tok: str, min_interval: float = 0.35) -> None:
        self._token = tok
        self._min_interval = min_interval
        self._last = 0.0
        self._http = httpx.Client(timeout=60)

    def call(self, api: str, **params) -> pd.DataFrame:
        for attempt in range(4):
            wait = self._min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            body = {"api_name": api, "token": self._token, "params": params, "fields": ""}
            try:
                resp = self._http.post(API_URL, json=body)
                data = resp.json()
            except Exception as exc:  # noqa: BLE001
                if attempt == 3:
                    raise
                print(f"    {api} 网络异常，重试：{exc}")
                time.sleep(2)
                continue
            if data.get("code") == 0:
                block = data["data"]
                return pd.DataFrame(block["items"], columns=block["fields"])
            message = str(data.get("msg", ""))
            if "频率" in message or "超限" in message:
                print(f"    {api} 触发限频，等待 3s：{message}")
                time.sleep(3)
                continue
            raise RuntimeError(f"{api} 失败：{message}")
        raise RuntimeError(f"{api} 重试次数用尽")


def fetch_range(client: Client, api: str, code: str, start: str, end: str, *, window_years: int = 5) -> pd.DataFrame:
    """按 5 年分段抓取，避免单次返回被行数上限截断。"""

    frames: list[pd.DataFrame] = []
    year = int(start[:4])
    last_year = int(end[:4])
    while year <= last_year:
        chunk_start = f"{year}0101"
        chunk_end = f"{min(year + window_years - 1, last_year)}1231"
        part = client.call(api, ts_code=code, start_date=chunk_start, end_date=chunk_end)
        if not part.empty:
            frames.append(part)
        year += window_years
    if not frames:
        return pd.DataFrame()
    merged = pd.concat(frames, ignore_index=True).drop_duplicates("trade_date")
    return merged.sort_values("trade_date").reset_index(drop=True)


def fetch_index(client: Client, code: str) -> pd.DataFrame:
    frame = fetch_range(client, "index_daily", code, INDEX_START, "20991231")
    if frame.empty:
        return frame
    frame = frame.rename(columns={"vol": "volume"})
    frame["adj_factor"] = 1.0
    keep = ["ts_code", "trade_date", "open", "high", "low", "close", "volume", "amount", "adj_factor"]
    return frame[keep].sort_values("trade_date").reset_index(drop=True)


def fetch_etf(client: Client, code: str) -> pd.DataFrame:
    bars = fetch_range(client, "fund_daily", code, ETF_START, "20991231")
    if bars.empty:
        return bars
    bars = bars.rename(columns={"vol": "volume"})
    adj = fetch_range(client, "fund_adj", code, ETF_START, "20991231")
    if adj.empty:
        bars["adj_factor"] = 1.0
    else:
        adj = adj[["trade_date", "adj_factor"]].drop_duplicates("trade_date")
        bars = bars.merge(adj, on="trade_date", how="left")
        bars["adj_factor"] = bars["adj_factor"].ffill().fillna(1.0)
    keep = ["ts_code", "trade_date", "open", "high", "low", "close", "volume", "amount", "adj_factor"]
    return bars[keep].sort_values("trade_date").reset_index(drop=True)


def update_names(names_path: Path, extras: dict[str, tuple[str, str]]) -> int:
    existing_assets: dict[str, dict[str, object]] = {}
    if names_path.exists():
        payload = json.loads(names_path.read_text(encoding="utf-8"))
        assets = payload.get("assets", {}) if isinstance(payload, dict) else {}
        if isinstance(assets, dict):
            existing_assets = assets

    entries = []
    for code, (name, asset_type) in extras.items():
        pinyin, initials = PINYIN.get(code, ("", ""))
        current = existing_assets.get(code) or {}
        pinyin = current.get("pinyin") or pinyin
        initials = current.get("initials") or initials
        entries.append(
            {
                "code": code,
                "name": name,
                "type": asset_type,
                "pinyin": pinyin,
                "initials": initials,
            }
        )
    result = upsert_asset_metadata(names_path.parent, entries)
    return int(result["added"]) + int(result["updated"])



def main() -> None:
    parser = argparse.ArgumentParser(description="补齐基准指数与对应 ETF 的日线数据")
    parser.add_argument("--data-dir", default=str(ROOT / "data"))
    parser.add_argument("--only", nargs="*", default=None, help="只处理这些代码（指数或 ETF）")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--rate", type=float, default=0.35, help="两次调用之间的最小间隔（秒）")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    store = MarketDataStore(data_dir)
    client = Client(token(), min_interval=args.rate)
    wanted = set(args.only) if args.only else None

    print(f"数据目录：{data_dir}")
    rows: list[tuple[str, str, str, int, str, str]] = []
    names: dict[str, tuple[str, str]] = {}

    for key, label, index_code, etf_code, etf_name in BENCHMARKS:
        if not wanted or index_code in wanted:
            frame = fetch_index(client, index_code)
            if frame.empty:
                print(f"[指数] {label:<10} {index_code:<12} 无数据，跳过")
            else:
                span = f"{frame['trade_date'].iloc[0]}~{frame['trade_date'].iloc[-1]}"
                print(f"[指数] {label:<10} {index_code:<12} {len(frame):>5} 行 {span}")
                if not args.dry_run:
                    store.write_daily_bars(frame, asset_type="index", code=index_code, overwrite=True)
                rows.append(("index", index_code, label, len(frame), frame["trade_date"].iloc[0], frame["trade_date"].iloc[-1]))
                names[index_code] = (label, "index")
        if etf_code and (not wanted or etf_code in wanted):
            frame = fetch_etf(client, etf_code)
            if frame.empty:
                print(f"[ETF ] {label:<10} {etf_code:<12} 无数据，跳过")
            else:
                span = f"{frame['trade_date'].iloc[0]}~{frame['trade_date'].iloc[-1]}"
                hfq = frame["close"] * frame["adj_factor"]
                growth = hfq.iloc[-1] / hfq.iloc[0] - 1
                print(f"[ETF ] {label:<10} {etf_code:<12} {len(frame):>5} 行 {span}  累计 {growth:+.1%}")
                if not args.dry_run:
                    store.write_daily_bars(frame, asset_type="etf", code=etf_code, overwrite=True)
                rows.append(("etf", etf_code, etf_name, len(frame), frame["trade_date"].iloc[0], frame["trade_date"].iloc[-1]))
                names[etf_code] = (etf_name, "etf")

    if not args.dry_run:
        changed = update_names(data_dir / "asset_names.json", names)
        print(f"asset_names.json 更新 {changed} 条")
        try:
            from app.data.coverage_index import CoverageIndex

            CoverageIndex(data_dir).load(refresh=True)
            print("覆盖索引已重建")
        except Exception as exc:  # noqa: BLE001
            print(f"覆盖索引重建失败（不影响数据）：{exc}")

    print("\n代码           类型   名称                          行数   起止")
    for asset_type, code, name, count, start, end in rows:
        print(f"{code:<14} {asset_type:<5} {name:<28} {count:>6}   {start}~{end}")


if __name__ == "__main__":
    main()
