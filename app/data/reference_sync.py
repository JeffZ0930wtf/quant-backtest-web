"""Build an atomic, content-addressed history for stock pools and market timing."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

from app.data.stock_facts import collect_stock_facts
from app.universe.catalog import after, catalog, read_source


INDICES = {
    "000300.SH": "沪深300", "000905.SH": "中证500", "000852.SH": "中证1000",
    "932000.CSI": "中证2000", "000016.SH": "上证50", "000510.SH": "中证A500",
    "000688.SH": "科创50", "399001.SZ": "深证成指", "399006.SZ": "创业板指",
    "000001.SH": "上证综指", "H30269.CSI": "中证红利低波动",
}
# Curated fund mandates. Membership is bounded by listing and delisting, never inferred from ticker similarity.
TRACKERS = {
    "000300.SH": ("510300.SH", "沪深300"), "000905.SH": ("510500.SH", "500"),
    "932000.CSI": ("563300.SH", "2000"), "000852.SH": ("512100.SH", "1000"),
    "000016.SH": ("510050.SH", "50"), "399330.SZ": ("159901.SZ", "深证100"),
    "399006.SZ": ("159915.SZ", "创业板"), "000510.SH": ("563360.SH", "A500"),
    "000688.SH": ("588000.SH", "科创板50"), "H30269.CSI": ("512890.SH", "红利低波动"),
    "000001.SH": ("510210.SH", "综合指数"), "399975.SZ": ("512880.SH", "证券公司"),
}
INDEX_START = {"000300.SH": 2005, "000905.SH": 2007, "932000.CSI": 2023, "000852.SH": 2014,
               "000510.SH": 2024, "000016.SH": 2004, "000688.SH": 2020, "399006.SZ": 2010, "399001.SZ": 2015}


def _save(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    os.replace(tmp.name, path)


class CatalogWriter:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "universe/pit"
        (self.root / "objects").mkdir(exist_ok=True, parents=True)
        self.entries = {}

    def add(self, key, label, frame, note, last, **metadata):
        if frame.empty:
            raise ValueError(f"缺少有效历史记录 {key}")
        buf = BytesIO()
        frame.to_parquet(buf, index=False)
        value = buf.getvalue()
        digest = sha256(value).hexdigest()
        path = self.root / "objects" / (digest + ".parquet")
        if not path.exists():
            _save(path, value)
        self.entries[key] = dict(label=label, sha256=digest, first=frame.available_at.min(),
                                 last=last, note=note, rows=len(frame), **metadata)

    def publish(self, facts=None):
        metadata = dict(version=1, sources=self.entries)
        updates = {}
        if facts is not None:
            stocks, names, report = facts
            updates[self.root.parent / "stock_basic.parquet"] = stocks.to_parquet(index=False)
            updates[self.root.parent / "namechange.parquet"] = names.to_parquet(index=False)
            metadata["stock_facts"] = {**report, "sha256": {
                path.name: sha256(content).hexdigest() for path, content in updates.items()
            }}
        updates[self.root / "catalog.json"] = json.dumps(metadata, sort_keys=True, ensure_ascii=False).encode()
        # Publish the catalog last. If a replacement fails, put back earlier files.
        replaced = {}
        try:
            for path, content in updates.items():
                old = path.read_bytes() if path.is_file() else None
                if old == content:
                    continue
                _save(path, content)
                replaced[path] = old
        except OSError:
            for path, old in reversed(replaced.items()):
                if old is None:
                    path.unlink(missing_ok=True)
                else:
                    _save(path, old)
            raise
        return len(self.entries)


def _dates(series):
    return series.fillna("").astype(str).str.replace("-", "", regex=False).str[:8]


def _intervals(rows, kind, first, end, *, delayed=False):
    starts, ends = _dates(rows[first]), _dates(rows[end])
    known = (lambda x: after(x) if x else "") if delayed else (lambda x: x)
    return pd.DataFrame(dict(asset=kind + ":" + rows.ts_code, effective_from=starts, effective_to=ends,
                             available_at=starts.map(known), removed_at=ends.map(known)))


def _observations(writer, query, key, start, today, previous):
    kind, code = key.split(":")
    monthly = kind == "members"
    frames = []
    since = str(start) + "0101"
    if key in previous:
        old = read_source(writer.data_dir, previous[key])
        frames.append(old)
        since = after(old.trade_date.max())
    # Bound monthly calls below the service row cap even for CSI 2000.
    months = (2 if code == "932000.CSI" else 4 if code == "000852.SH" else 8) if monthly else 108
    while since <= today:
        end = min(today, (pd.Timestamp(since) + pd.offsets.MonthEnd(months)).strftime("%Y%m%d"))
        if monthly:
            rows = query("index_weight", index_code=code, start_date=since, end_date=end)
        else:
            rows = query("index_dailybasic", ts_code=code, start_date=since, end_date=end,
                         fields="ts_code,trade_date,pe,pe_ttm,pb")
        if not rows.empty:
            if len(rows) >= 5000 and monthly:
                raise ValueError(f"{key} 月度响应可能被截断")
            cols = ["trade_date", "con_code"] if monthly else ["trade_date", "pe", "pe_ttm", "pb"]
            rows = rows[cols].copy()
            rows["available_at"] = rows.trade_date.map({day: after(day) for day in rows.trade_date.unique()})
            frames.append(rows)
        since = after(end)
    if not frames:
        raise ValueError(f"未取得 {key}")
    keys = ["trade_date", "con_code"] if monthly else ["trade_date"]
    frame = pd.concat(frames, ignore_index=True).drop_duplicates(keys).sort_values(keys).reset_index(drop=True)
    note = ("月度快照，次日起采用最近一期，超过 45 日失效，无法还原月内调样。" if monthly
            else "日终估值次日起可用，缺失、非正或过期值不准入。")
    writer.add(key, INDICES[code], frame, note, frame.trade_date.max())
    return frame.trade_date.min()


def _industries(writer, query, today):
    classes = query("index_classify", level="L1", src="SW2021")
    rows = []
    for code in classes.index_code:
        for status in ("N", "Y"):
            part = query("index_member_all", l1_code=code, is_new=status)
            if len(part) >= 2000 or (status == "Y" and part.empty):
                raise ValueError(f"申万行业返回不完整 {code}")
            if not part.empty:
                rows.append(part)
    frame = pd.concat(rows, ignore_index=True).drop_duplicates()
    # Do not project the revised SW2021 taxonomy back before its launch.
    frame = frame[frame.out_date.isna() | (frame.out_date > "20211213")].copy()
    frame["in_date"] = frame.in_date.clip(lower="20211213")
    for level in ("l1", "l2", "l3"):
        for code, group in frame.groupby(level + "_code"):
            periods = _intervals(group, "stock", "in_date", "out_date", delayed=True)
            periods = periods.drop_duplicates().sort_values(["asset", "effective_from", "effective_to"])
            writer.add("sw:" + code, group[level + "_name"].iloc[-1], periods,
                       f"申万 2021 {level.upper()}，按进出区间次日起可见，历史可见日为估算。", today, level=level.upper())


def _listings(writer, query, today, index_dates, stocks):
    funds = pd.concat([query("fund_basic", market="E", status=status,
                             fields="ts_code,name,benchmark,list_date,delist_date")
                       for status in ("L", "D")], ignore_index=True)
    etfs = funds[funds.name.str.contains("ETF", case=False, na=False)].drop_duplicates("ts_code")
    for key, frame in (("stock", stocks), ("etf", etfs)):
        rows = frame[frame.list_date.notna()].sort_values("ts_code")
        writer.add("all:" + key, key.upper(), _intervals(rows, key, "list_date", "delist_date"),
                   "按上市与退市区间，交易还需本地行情。", today)
    for index, (code, term) in TRACKERS.items():
        row = etfs[etfs.ts_code == code]
        if row.empty or term not in row.benchmark.iloc[0]:
            raise ValueError(f"请核实基金 {code} 的跟踪关系")
        writer.add("tracking:" + index, row.name.iloc[0], _intervals(row, "etf", "list_date", "delist_date"),
                   "指定代表 ETF，按上市区间，非全量基金历史。", today)
    indices = pd.DataFrame([dict(ts_code=k, start=v, end="") for k, v in index_dates.items()])
    writer.add("all:index", "可用指数", _intervals(indices, "index", "start", "end"),
               "以可核对的指数估值序列起点为界，不使用发布前回填行情。", today)


def sync_references(data_dir, query, today):
    writer = CatalogWriter(data_dir)
    previous = catalog(writer.data_dir)
    facts = collect_stock_facts(writer.data_dir, query, today)
    starts = {code: _observations(writer, query, "valuation:" + code, 2004, today, previous)
              for code in INDICES}
    for code, year in INDEX_START.items():
        _observations(writer, query, "members:" + code, year, today, previous)
    _industries(writer, query, today)
    _listings(writer, query, today, starts, facts[0])
    return writer.publish(facts)
