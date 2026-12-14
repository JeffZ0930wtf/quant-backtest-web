"""Build the local qbw data warehouse (parquet) from tushare or local CSV seeds.

Layout follows ``app.data.storage.parquet_store.MarketDataStore``::

    data/stock/basic/data.parquet
    data/stock/trade_cal/exchange=SSE/data.parquet
    data/{asset_type}/daily/code={code}/data.parquet
    data/stock/daily_basic/code={code}/data.parquet

tushare (http://api.tushare.pro) is preferred. The token is read from the
``TUSHARE_TOKEN`` environment variable or from ``../amv_bt/.ts_token``. When
tushare is unavailable the script falls back to the CSV snapshots under
``data_dir/reference/amv`` (already adjusted, so ``adj_factor`` defaults to
1.0). The paired AMV dates under ``data_dir/series/amv`` retain their
historical offline seed role for the SSE calendar.

Examples::

    python scripts/ingestion/build_warehouse.py --universe demo
    python scripts/ingestion/build_warehouse.py --universe all --start 20140101 --end 20261231

The script is idempotent: every run rewrites the files it owns.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import pandas as pd
from loguru import logger

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script

PROJECT_ROOT = project_root_for_script(__file__)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import get_settings
from app.core.paths import amv_reference_data_dir, amv_series_dir, configured_data_dir
from app.data.storage.parquet_store import MarketDataStore
from app.market.scope import AssetType

TUSHARE_API_URL = "http://api.tushare.pro"

def _amv_bt_root() -> Path:
    """amv_bt 目录：仓库内的 ``amv_bt/`` 优先，其次同级 ``../amv_bt``。"""

    nested = PROJECT_ROOT / "amv_bt"
    if nested.is_dir():
        return nested
    return PROJECT_ROOT.parent / "amv_bt"

CALL_INTERVAL_SECONDS = 0.1
MAX_ATTEMPTS = 3
TOKEN_FILE = _amv_bt_root() / ".ts_token"
LOCAL_DATA_DIR = amv_reference_data_dir(PROJECT_ROOT / "data")

DAILY_COLUMNS = ["ts_code", "trade_date", "open", "high", "low", "close", "volume", "amount", "adj_factor"]
PRICE_COLUMNS = ["open", "high", "low", "close"]

TRADE_CAL_FIELDS = ["exchange", "cal_date", "is_open", "pretrade_date"]
STOCK_BASIC_FIELDS = [
    "ts_code",
    "symbol",
    "name",
    "area",
    "industry",
    "market",
    "exchange",
    "list_status",
    "list_date",
    "delist_date",
    "is_hs",
]
FUND_BASIC_FIELDS = ["ts_code", "name", "fund_type", "list_date", "delist_date", "market", "status"]
BAR_FIELDS = ["ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"]
ADJ_FIELDS = ["ts_code", "trade_date", "adj_factor"]
DAILY_BASIC_FIELDS = [
    "ts_code",
    "trade_date",
    "turnover_rate",
    "pe",
    "pe_ttm",
    "pb",
    "ps",
    "total_share",
    "float_share",
    "total_mv",
    "circ_mv",
]


@dataclass(frozen=True)
class Target:
    asset_type: AssetType
    code: str
    local_csvs: tuple[str, ...] = ()


DEMO_TARGETS: tuple[Target, ...] = (
    Target(AssetType.ETF, "512100.SH", ("etf512100_qfq.csv", "etf512100.csv")),
    Target(AssetType.ETF, "510500.SH", ("etf510500.csv",)),
    Target(AssetType.ETF, "510300.SH", ("etf510300.csv",)),
    Target(AssetType.ETF, "512890.SH", ("etf512890.csv",)),
    Target(AssetType.INDEX, "000852.SH", ("csi1000_qfq.csv", "csi1000.csv", "idx852_ts.csv")),
    Target(AssetType.INDEX, "000300.SH", ("csi300.csv",)),
    Target(AssetType.INDEX, "000905.SH", ("csi500.csv",)),
    Target(AssetType.INDEX, "932000.SH", ("idx2000.csv",)),
    Target(AssetType.STOCK, "000001.SZ"),
    Target(AssetType.STOCK, "600519.SH"),
    Target(AssetType.STOCK, "300750.SZ"),
)

EXTRA_TARGETS: tuple[Target, ...] = (
    Target(AssetType.ETF, "510050.SH", ("etf510050.csv",)),
    Target(AssetType.ETF, "563300.SH", ("etf563300.csv",)),
    Target(AssetType.INDEX, "000016.SH", ("idx50.csv",)),
    Target(AssetType.INDEX, "000001.SH", ("shcomp.csv",)),
)

DEMO_STOCK_CODES = {target.code for target in DEMO_TARGETS if target.asset_type is AssetType.STOCK}


class TushareClient:
    """Minimal tushare HTTP client (the ``tushare`` python package is not installed)."""

    def __init__(self, token: str) -> None:
        self._token = token
        self._last_call_at = 0.0

    def query(self, api_name: str, params: dict[str, str], fields: list[str]) -> pd.DataFrame:
        payload = {
            "api_name": api_name,
            "token": self._token,
            "params": params,
            "fields": ",".join(fields),
        }
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait_for_slot()
            try:
                response = httpx.post(TUSHARE_API_URL, json=payload, timeout=30.0)
                response.raise_for_status()
                body = response.json()
                if body.get("code") != 0:
                    msg = f"tushare {api_name} error code={body.get('code')}: {body.get('msg')}"
                    raise RuntimeError(msg)
                data = body.get("data") or {}
                return pd.DataFrame(data.get("items") or [], columns=data.get("fields") or [])
            except Exception as exc:  # noqa: BLE001 - retry boundary
                last_error = exc
                logger.warning("tushare {} attempt {}/{} failed: {}", api_name, attempt, MAX_ATTEMPTS, exc)
                if attempt < MAX_ATTEMPTS:
                    time.sleep(0.5 * attempt)
        msg = f"tushare {api_name} failed after {MAX_ATTEMPTS} attempts"
        raise RuntimeError(msg) from last_error

    def _wait_for_slot(self) -> None:
        elapsed = time.monotonic() - self._last_call_at
        if elapsed < CALL_INTERVAL_SECONDS:
            time.sleep(CALL_INTERVAL_SECONDS - elapsed)
        self._last_call_at = time.monotonic()


def resolve_token() -> str | None:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if token:
        return token
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if token:
            return token
    return None


def normalize_trade_date(values: pd.Series) -> pd.Series:
    return values.astype(str).str.strip().str.replace("-", "", regex=False).str.slice(0, 8)


def standardize_bars(raw: pd.DataFrame, *, code: str) -> pd.DataFrame:
    if raw.empty:
        return pd.DataFrame(columns=DAILY_COLUMNS)

    frame = raw.copy()
    frame["ts_code"] = code
    frame["trade_date"] = normalize_trade_date(frame["trade_date"])

    if "vol" in frame.columns:
        volume = frame["vol"]
    elif "volume" in frame.columns:
        volume = frame["volume"]
    else:
        volume = pd.Series([pd.NA] * len(frame), index=frame.index)
    frame["volume"] = pd.to_numeric(volume, errors="coerce")
    frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce") if "amount" in frame.columns else pd.NA

    for column in PRICE_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame = frame.dropna(subset=["close"])
    frame = frame[frame["close"] > 0]
    return frame.reindex(columns=[column for column in DAILY_COLUMNS if column != "adj_factor"])


def attach_adj_factor(bars: pd.DataFrame, adj: pd.DataFrame | None, *, default: float = 1.0) -> pd.DataFrame:
    frame = bars.drop(columns=["adj_factor"], errors="ignore").copy()
    if adj is not None and not adj.empty:
        factors = adj.copy()
        factors["trade_date"] = normalize_trade_date(factors["trade_date"])
        factors["adj_factor"] = pd.to_numeric(factors["adj_factor"], errors="coerce")
        factors = factors.dropna(subset=["adj_factor"]).drop_duplicates(subset=["trade_date"], keep="last")
        frame = frame.merge(factors[["trade_date", "adj_factor"]], on="trade_date", how="left")

    if "adj_factor" not in frame.columns:
        frame["adj_factor"] = default
    else:
        frame["adj_factor"] = pd.to_numeric(frame["adj_factor"], errors="coerce").fillna(default)
    return frame.reindex(columns=DAILY_COLUMNS)


def fetch_tushare_bars(client: TushareClient, target: Target, start: str, end: str) -> pd.DataFrame:
    params = {"ts_code": target.code, "start_date": start, "end_date": end}
    if target.asset_type is AssetType.INDEX:
        bars = standardize_bars(client.query("index_daily", params, BAR_FIELDS), code=target.code)
        if bars.empty and not target.code.endswith(".CSI"):
            alt_code = f"{target.code[:6]}.CSI"
            logger.warning("index_daily returned no rows for {}, retrying {}", target.code, alt_code)
            alt_params = {**params, "ts_code": alt_code}
            bars = standardize_bars(client.query("index_daily", alt_params, BAR_FIELDS), code=target.code)
        return attach_adj_factor(bars, None)
    if target.asset_type is AssetType.ETF:
        bars = standardize_bars(client.query("fund_daily", params, BAR_FIELDS), code=target.code)
        adj = client.query("fund_adj", {"ts_code": target.code, "start_date": start, "end_date": end}, ADJ_FIELDS)
        return attach_adj_factor(bars, adj)

    bars = standardize_bars(client.query("daily", params, BAR_FIELDS), code=target.code)
    adj = client.query("adj_factor", {"ts_code": target.code, "start_date": start, "end_date": end}, ADJ_FIELDS)
    return attach_adj_factor(bars, adj)


def load_local_bars(
    target: Target,
    start: str,
    end: str,
    *,
    local_data_dir: str | Path | None = None,
) -> pd.DataFrame | None:
    source_dir = Path(local_data_dir) if local_data_dir is not None else LOCAL_DATA_DIR
    for name in target.local_csvs:
        path = source_dir / name
        if not path.exists():
            continue
        logger.warning("tushare unavailable for {} -> local CSV {} (already adjusted, adj_factor=1.0)", target.code, name)
        raw = pd.read_csv(path)
        if "trade_date" not in raw.columns:
            raw = raw.rename(columns={"date": "trade_date"})
        if "vol" in raw.columns and "volume" not in raw.columns:
            raw = raw.rename(columns={"vol": "volume"})

        factor_frame = None
        if "adj_factor" in raw.columns:
            factor_frame = pd.DataFrame(
                {
                    "trade_date": normalize_trade_date(raw["trade_date"]),
                    "adj_factor": pd.to_numeric(raw["adj_factor"], errors="coerce"),
                }
            )
        bars = standardize_bars(raw, code=target.code)
        bars = bars[(bars["trade_date"] >= start) & (bars["trade_date"] <= end)].reset_index(drop=True)
        return attach_adj_factor(bars, factor_frame)
    return None


def resolve_bars(
    client: TushareClient | None,
    target: Target,
    start: str,
    end: str,
    *,
    local_data_dir: str | Path | None = None,
) -> tuple[pd.DataFrame | None, str]:
    if client is not None:
        try:
            bars = fetch_tushare_bars(client, target, start, end)
        except Exception as exc:  # noqa: BLE001 - fallback boundary
            logger.warning("tushare bars unavailable for {}: {}", target.code, exc)
        else:
            if not bars.empty:
                return bars, "tushare"
            logger.warning("tushare returned no bars for {}", target.code)

    local = load_local_bars(target, start, end, local_data_dir=local_data_dir)
    if local is None or local.empty:
        return None, "missing"
    return local, "local-csv"


def write_trade_calendar(
    client: TushareClient | None,
    store: MarketDataStore,
    start: str,
    end: str,
    *,
    amv_calendar_path: str | Path | None = None,
) -> int:
    if client is not None:
        try:
            calendar = client.query(
                "trade_cal",
                {"exchange": "SSE", "start_date": start, "end_date": end},
                TRADE_CAL_FIELDS,
            )
        except Exception as exc:  # noqa: BLE001 - fallback boundary
            logger.warning("tushare trade_cal unavailable: {}", exc)
        else:
            if not calendar.empty:
                calendar["cal_date"] = normalize_trade_date(calendar["cal_date"])
                store.write_trade_calendar(calendar, exchange="SSE")
                return len(calendar)

    calendar_path = (
        Path(amv_calendar_path)
        if amv_calendar_path is not None
        else amv_series_dir(PROJECT_ROOT / "data") / "calendar.json"
    )
    if not calendar_path.exists():
        logger.error("no trade calendar source available")
        return 0
    dates = [str(item).replace("-", "") for item in json.loads(calendar_path.read_text(encoding="utf-8"))]
    dates = sorted(date for date in dates if start <= date <= end)
    if not dates:
        return 0
    frame = pd.DataFrame({"exchange": "SSE", "cal_date": dates, "is_open": 1})
    frame["pretrade_date"] = frame["cal_date"].shift(1)
    store.write_trade_calendar(frame, exchange="SSE")
    logger.warning(
        "SSE trade calendar seeded from AMV paired observed dates as a historical offline fallback ({} rows); this is not a complete exchange calendar",
        len(frame),
    )
    return len(frame)


def load_local_stock_basic(local_data_dir: str | Path | None = None) -> pd.DataFrame | None:
    source_dir = Path(local_data_dir) if local_data_dir is not None else LOCAL_DATA_DIR
    codes_path = source_dir / "codes.json"
    if not codes_path.exists():
        return None
    records = json.loads(codes_path.read_text(encoding="utf-8"))
    rows = []
    for record in records:
        code = str(record.get("code", "")).strip()
        if not code:
            continue
        exchange = "SH" if str(record.get("mkt", "")) in {"1", "SH"} else "SZ"
        rows.append(
            {
                "ts_code": f"{code}.{exchange}",
                "symbol": code,
                "name": str(record.get("name", "")),
                "exchange": exchange,
                "list_status": "L",
            }
        )
    return pd.DataFrame(rows)


def write_stock_basic(
    client: TushareClient | None,
    store: MarketDataStore,
    universe: str,
    *,
    local_data_dir: str | Path | None = None,
) -> int:
    stock_basic = None
    if client is not None:
        try:
            stock_basic = client.query("stock_basic", {"exchange": "", "list_status": "L"}, STOCK_BASIC_FIELDS)
        except Exception as exc:  # noqa: BLE001 - fallback boundary
            logger.warning("tushare stock_basic unavailable: {}", exc)

    if stock_basic is None or stock_basic.empty:
        stock_basic = load_local_stock_basic(local_data_dir)
        if stock_basic is None or stock_basic.empty:
            logger.error("no stock_basic source available")
            return 0
        logger.warning("stock_basic rebuilt from local codes.json ({} rows)", len(stock_basic))

    if universe == "demo":
        stock_basic = stock_basic[stock_basic["ts_code"].isin(DEMO_STOCK_CODES)]

    store.write_stock_basic(stock_basic.reset_index(drop=True))
    return len(stock_basic)


def log_fund_basic(client: TushareClient | None) -> None:
    if client is None:
        return
    try:
        fund_basic = client.query("fund_basic", {"market": "E", "status": "L"}, FUND_BASIC_FIELDS)
    except Exception as exc:  # noqa: BLE001 - optional metadata
        logger.warning("tushare fund_basic unavailable: {}", exc)
        return
    if fund_basic.empty:
        logger.warning("tushare fund_basic returned no rows")
        return
    known = set(fund_basic["ts_code"].astype(str))
    missing = [target.code for target in DEMO_TARGETS if target.asset_type is AssetType.ETF and target.code not in known]
    logger.info("fund_basic: {} ETFs listed; missing demo ETFs: {}", len(fund_basic), missing or "none")


def write_daily_basic(client: TushareClient | None, store: MarketDataStore, start: str, end: str) -> int:
    if client is None:
        logger.warning("skipping stock daily_basic: tushare unavailable (no local fallback)")
        return 0
    written = 0
    for code in sorted(DEMO_STOCK_CODES):
        try:
            raw = client.query("daily_basic", {"ts_code": code, "start_date": start, "end_date": end}, DAILY_BASIC_FIELDS)
        except Exception as exc:  # noqa: BLE001 - optional dataset
            logger.warning("tushare daily_basic unavailable for {}: {}", code, exc)
            continue
        if raw.empty:
            logger.warning("tushare daily_basic returned no rows for {}", code)
            continue
        frame = raw.copy()
        frame["trade_date"] = normalize_trade_date(frame["trade_date"])
        for column in DAILY_BASIC_FIELDS:
            if column not in {"ts_code", "trade_date"}:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
        store.write_daily_basic(frame.reindex(columns=DAILY_BASIC_FIELDS), code=code, overwrite=True)
        written += len(frame)
    return written


def select_targets(universe: str) -> tuple[Target, ...]:
    return DEMO_TARGETS if universe == "demo" else DEMO_TARGETS + EXTRA_TARGETS


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--universe", choices=("demo", "all"), default="demo", help="demo = 11 core assets, all = + local-mapped extras")
    parser.add_argument("--start", default="20140101", help="inclusive start date, YYYYMMDD")
    parser.add_argument("--end", default="20261231", help="inclusive end date, YYYYMMDD")
    parser.add_argument("--data-dir", default=None, help="warehouse root (default: <project>/data)")
    args = parser.parse_args(argv)
    if len(args.start) != 8 or len(args.end) != 8:
        parser.error("--start/--end must be YYYYMMDD")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    started_at = time.monotonic()

    data_dir = (
        Path(args.data_dir).expanduser().resolve()
        if args.data_dir
        else configured_data_dir(get_settings())
    )
    reference_data_dir = amv_reference_data_dir(data_dir)
    paired_amv_calendar = amv_series_dir(data_dir) / "calendar.json"
    store = MarketDataStore(data_dir)

    token = resolve_token()
    client = TushareClient(token) if token else None
    if client is None:
        logger.warning("no tushare token (env TUSHARE_TOKEN / {}), using local CSV fallback", TOKEN_FILE)
    else:
        logger.info("tushare token loaded from {}", "environment" if os.environ.get("TUSHARE_TOKEN") else TOKEN_FILE)

    logger.info("building warehouse at {} (universe={}, {}..{})", data_dir, args.universe, args.start, args.end)

    calendar_rows = write_trade_calendar(
        client,
        store,
        args.start,
        args.end,
        amv_calendar_path=paired_amv_calendar,
    )
    stock_basic_rows = write_stock_basic(
        client, store, args.universe, local_data_dir=reference_data_dir
    )
    log_fund_basic(client)
    daily_basic_rows = write_daily_basic(client, store, args.start, args.end)

    targets = select_targets(args.universe)
    written = 0
    missing: list[str] = []
    for target in targets:
        bars, source = resolve_bars(
            client, target, args.start, args.end, local_data_dir=reference_data_dir
        )
        if bars is None or bars.empty:
            missing.append(target.code)
            logger.error("no bars available for {}:{}", target.asset_type.value, target.code)
            continue
        bars = bars.sort_values("trade_date").reset_index(drop=True)
        store.write_daily_bars(bars, asset_type=target.asset_type, code=target.code, overwrite=True)
        written += len(bars)
        logger.info(
            "{:5s} {} rows={:5d} {}..{} source={}",
            target.asset_type.value,
            target.code,
            len(bars),
            bars["trade_date"].iloc[0],
            bars["trade_date"].iloc[-1],
            source,
        )

    elapsed = time.monotonic() - started_at
    logger.info(
        "done in {:.1f}s: bars={} rows ({} assets), trade_cal={} rows, stock_basic={} rows, daily_basic={} rows, files under {}",
        elapsed,
        written,
        len(targets) - len(missing),
        calendar_rows,
        stock_basic_rows,
        daily_basic_rows,
        data_dir,
    )
    if missing:
        logger.error("missing bars for: {}", ", ".join(sorted(missing)))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
