"""Current listings and historical names used by the stock universe and ST filter."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


BASIC_FIELDS = "ts_code,symbol,name,area,industry,market,exchange,list_status,list_date,delist_date,is_hs"
NAME_FIELDS = "ts_code,name,start_date,end_date,ann_date,change_reason"


def fetch_stock_basic(query):
    parts = []
    for status in ("L", "D", "P"):
        frame = query("stock_basic", list_status=status, fields=BASIC_FIELDS)
        if len(frame) >= 6000:
            raise ValueError("股票基础表达到接口行数上限")
        if not frame.empty:
            parts.append(frame.assign(list_status=status))
    if not parts:
        raise ValueError("股票基础资料为空")
    stocks = pd.concat(parts, ignore_index=True).sort_values("ts_code").reset_index(drop=True)
    if stocks.ts_code.isna().any() or stocks.ts_code.duplicated().any() or stocks.name.isna().any():
        raise ValueError("股票代码或名称缺失，或上市状态重复")
    if not stocks.list_status.eq("L").any() or not stocks.list_status.eq("D").any():
        raise ValueError("上市或退市股票列表缺失")
    start = pd.to_datetime(stocks.list_date, format="%Y%m%d", errors="coerce")
    end = pd.to_datetime(stocks.delist_date, format="%Y%m%d", errors="coerce")
    if start.isna().any() or (end <= start).any() or (stocks.list_status.eq("D") & end.isna()).any():
        raise ValueError("股票上市或退市日期不完整")
    return stocks


def _fetch_names(query, today):
    # The range API filters announcement dates. The new name can take effect later.
    # Small batches also capture corrections to previously open ST intervals.
    batches = []
    for year in range(1985, int(today[:4]) + 1, 3):
        rows = query("namechange", start_date=f"{year}0101", end_date=min(f"{year + 2}1231", today),
                     fields=NAME_FIELDS)
        if len(rows) >= 5000:
            raise ValueError("历史更名记录可能被截断")
        if not rows.empty:
            batches.append(rows)
    if not batches:
        raise ValueError("更名记录为空")
    return pd.concat(batches, ignore_index=True).drop_duplicates()


def _keys(frame):
    return set(zip(frame.ts_code, frame.start_date))


def _check_coverage(stocks, names, today):
    if names[["ts_code", "name", "start_date"]].isna().any(axis=None) or names.duplicated(["ts_code", "start_date"]).any():
        raise ValueError("更名记录缺失或同日重复")
    start = pd.to_datetime(names.start_date, format="%Y%m%d", errors="coerce")
    end = pd.to_datetime(names.end_date, format="%Y%m%d", errors="coerce")
    if start.isna().any() or (names.end_date.notna() & end.isna()).any() or (end < start).any():
        raise ValueError("更名有效日期异常")
    listed = stocks[stocks.list_status.eq("L") & (stocks.list_date <= today)]
    active = names[(names.start_date <= today) & (names.end_date.isna() | (names.end_date >= today))]
    if set(listed.ts_code) - set(active.ts_code):
        raise ValueError("上市股票缺少当前有效名称")
    current_st = set(listed.loc[listed.name.str.contains("ST", case=False), "ts_code"])
    history_st = set(active.loc[active.name.str.contains("ST", case=False), "ts_code"]) & set(listed.ts_code)
    if current_st != history_st:
        raise ValueError("历史 ST 区间与上市股票风险标识不一致")
    return len(current_st)


def collect_stock_facts(data_dir: Path, query, today: str):
    """Fetch and validate before publishing any data. Never infer an exit from a missing row."""
    folder = data_dir / "universe"
    basic_path = folder / "stock_basic.parquet"
    names_path = folder / "namechange.parquet"
    stocks = fetch_stock_basic(query)
    prior = pd.read_parquet(basic_path) if basic_path.exists() else stocks.iloc[:0]
    if set(prior.ts_code) - set(stocks.ts_code):
        raise ValueError("股票基础资料丢失已收录代码")
    names = _fetch_names(query, today)
    prior_names = pd.read_parquet(names_path) if names_path.exists() else names.iloc[:0]
    old_keys = _keys(prior_names)
    # Records without an announcement date may be absent from every date batch.
    missing = {code for code, _ in old_keys - _keys(names)}
    missing.update(set(stocks.loc[stocks.list_status == "L", "ts_code"]) - set(names.ts_code))
    if len(missing) > 50:
        raise ValueError("更名历史大面积缺失，保留原版本")
    if missing:
        recovered = [query("namechange", ts_code=code, fields=NAME_FIELDS) for code in sorted(missing)]
        if any(part.empty or set(part.ts_code) != {code} for code, part in zip(sorted(missing), recovered)):
            raise ValueError("逐股核验更名记录失败")
        names = pd.concat([names[~names.ts_code.isin(missing)], *recovered], ignore_index=True)
        # A duplicate event may disappear after the provider corrects its effective
        # date. Only accept this if the same issuer, announcement and name survive.
        missing_events = old_keys - _keys(names)
        confirmed = set(zip(names.ts_code, names.ann_date, names.name))
        for row in prior_names[prior_names.ts_code.isin(missing)].itertuples():
            if (row.ts_code, row.start_date) in missing_events and (
                not row.ann_date or (row.ts_code, row.ann_date, row.name) not in confirmed
            ):
                raise ValueError("更名历史缺失，保留原版本")
    names = names.sort_values(["ts_code", "start_date"]).reset_index(drop=True)
    st_count = _check_coverage(stocks, names, today)
    report = {
        "checked_on": today, "stocks": len(stocks), "listed": int(stocks.list_status.eq("L").sum()),
        "delisted": int(stocks.list_status.eq("D").sum()), "paused": int(stocks.list_status.eq("P").sum()),
        "names": len(names), "active_st": st_count, "new_codes": len(set(stocks.ts_code) - set(prior.ts_code)),
        "latest_effective": names.start_date.max(),
    }
    return stocks, names, report
