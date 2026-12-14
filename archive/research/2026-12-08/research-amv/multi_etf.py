"""同一 0AMV 信号，换成不同标的 ETF，看择时效果是否普适。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()

ASSETS = [
    ('上证50 ETF 510050', 'etf510050'),
    ('沪深300 ETF 510300', 'etf510300'),
    ('中证500 ETF 510500', 'etf510500'),
    ('中证1000 ETF 512100', 'etf512100_qfq'),
    ('中证2000 ETF 563300', 'etf563300'),
]
CFG = {
    'V0 原始': dict(use_ma=False, intraday=None, same_day=False),
    'V1 +MA13': dict(use_ma=True, intraday=None, same_day=False),
    'V4 峰值4%': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False),
}

def one(tag, key, start, end=None):
    px = B.load_px(key)
    px = px.loc[start:end] if end else px.loc[start:]
    out = {}
    bh = px['close']
    bh_ret = bh.iloc[-1] / bh.iloc[0] - 1
    yrs = (bh.index[-1] - bh.index[0]).days / 365.25
    out['买入持有'] = ((1 + bh_ret) ** (1 / yrs) - 1, min(0, 0), 0, 0)
    for name, kw in CFG.items():
        nav, held, tr = run(px, amv, start=start, end=end, **kw)
        pf = B.perf(nav, held)
        out[name] = (pf['cagr'], pf['mdd'], len(tr), pf['exposure'])
    return out, bh_ret, yrs

print('=' * 100)
print('A. 全历史（各自 ETF 上市起，但 0AMV 只从 2014-10-20 可用，故统一从 2014-10-20 起；512100 从上市日 2016-11-04 起）')
print('=' * 100)
for name, key in ASSETS:
    px = B.load_px(key)
    if key == 'etf512100_qfq':
        start = max(px.index[0], pd.Timestamp('2016-11-04'))
    else:
        start = max(px.index[0], pd.Timestamp('2014-10-20'))
    out, bhr, yrs = one(name, key, start)
    print(f'\n{name}  {start.date()} ~ {px.index[-1].date()}  ({yrs:.1f}年)   买入持有 {bhr*100:+7.1f}%')
    for k, v in out.items():
        if k == '买入持有':
            print(f'  {k:<10s} 年化 {v[0]*100:6.2f}%  回撤 {v[1]*100:6.1f}%')
        else:
            print(f'  {k:<10s} 年化 {v[0]*100:6.2f}%  回撤 {v[1]*100:6.1f}%  笔数 {v[2]:3d}  持仓 {v[3]*100:3.0f}%')

print('\n' + '=' * 100)
print('B. 共同窗口 2023-09-14 ~ 2026-11-30（五个 ETF 都在）')
print('=' * 100)
S = '2023-09-14'
rows = []
for name, key in ASSETS:
    out, bhr, yrs = one(name, key, S)
    row = {'标的': name, '持有': f'{bhr*100:+.1f}%'}
    for k, v in out.items():
        if k != '买入持有':
            row[k] = f'{v[0]*100:+.1f}% / {v[1]*100:.0f}%'
    rows.append(row)
print(pd.DataFrame(rows).to_string(index=False))

print('\n' + '=' * 100)
print('C. 共同窗口 2016-11-04 ~ 2026-11-30（除中证2000）')
print('=' * 100)
S = '2016-11-04'
for name, key in ASSETS:
    if key == 'etf563300':
        continue
    out, bhr, yrs = one(name, key, S)
    line = f'{name:<22s} 买入持有 {bhr*100:+7.1f}%'
    for k, v in out.items():
        if k != '买入持有':
            line += f' | {k} {v[0]*100:5.1f}%/{v[1]*100:4.0f}%'
    print(line)
