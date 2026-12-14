# -*- coding: utf-8 -*-
"""ts_fetch.py：用 tushare 拉 512890 / 512100 的日线与复权因子，存 CSV。"""
import os
import pandas as pd
from ts_api import frame as call

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


for code, tag in [('512890.SH', 'etf512890'), ('512100.SH', 'etf512100_ts')]:
    px = call('fund_daily', {'ts_code': code, 'start_date': '20140101', 'end_date': '20261231'})
    adj = call('fund_adj', {'ts_code': code, 'start_date': '20140101', 'end_date': '20261231'})
    px['trade_date'] = pd.to_datetime(px['trade_date'])
    adj['trade_date'] = pd.to_datetime(adj['trade_date'])
    df = px.merge(adj, on=['ts_code', 'trade_date'], how='left')
    df = df.sort_values('trade_date').reset_index(drop=True)
    df['adj_factor'] = df['adj_factor'].ffill().bfill().astype(float)
    df['hfq_close'] = df['close'].astype(float) * df['adj_factor']
    df['qfq_close'] = df['hfq_close'] / df['adj_factor'].iloc[-1]
    out = df[['trade_date', 'open', 'close', 'high', 'low', 'vol', 'amount', 'adj_factor', 'hfq_close', 'qfq_close']]
    out.columns = ['date', 'open', 'close', 'high', 'low', 'volume', 'amount', 'adj_factor', 'hfq_close', 'qfq_close']
    out.to_csv(os.path.join(DATA, tag + '.csv'), index=False, encoding='utf-8')
    nd = df[df['adj_factor'].diff().abs() > 1e-9]
    print(f'{tag} {len(df)} 行  {df["trade_date"].iloc[0].date()} ~ {df["trade_date"].iloc[-1].date()}  '
          f'adj {df["adj_factor"].iloc[0]:.4f} -> {df["adj_factor"].iloc[-1]:.4f}  分红调整次数 {len(nd) - 1}')
    if len(nd) > 1:
        print('   ', [(str(r.trade_date.date()), round(float(r.adj_factor), 4)) for r in nd.itertuples()][:12])

idx = call('index_daily', {'ts_code': '000852.SH', 'start_date': '20140101', 'end_date': '20261231'})
idx['trade_date'] = pd.to_datetime(idx['trade_date'])
idx = idx.sort_values('trade_date')
idx[['trade_date', 'open', 'high', 'low', 'close', 'vol', 'amount']].to_csv(
    os.path.join(DATA, 'idx852_ts.csv'), index=False, encoding='utf-8')
print(f'idx852_ts {len(idx)} 行  {idx["trade_date"].iloc[0].date()} ~ {idx["trade_date"].iloc[-1].date()}')
