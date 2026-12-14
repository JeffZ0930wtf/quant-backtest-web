# -*- coding: utf-8 -*-
"""compare_amv.py：比较「退市股也算进去」的新 0AMV 与旧版（仅存续股），并重跑终版策略。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)

old = B.load_amv()
new = pd.read_csv(os.path.join(DATA, 'amv_ts.csv'), parse_dates=['date']).set_index('date')['amv']
j = pd.concat([old.rename('old'), new.rename('new')], axis=1).dropna()
print(f'重叠 {len(j)} 天  {j.index[0].date()} ~ {j.index[-1].date()}')

po, pn = j['old'].pct_change() * 100, j['new'].pct_change() * 100
ok = po.notna() & pn.notna()
print(f'日涨跌幅：相关 {po[ok].corr(pn[ok]):.5f}  MAE {np.abs(po[ok] - pn[ok]).mean():.4f}pp  '
      f'最大差 {np.abs(po[ok] - pn[ok]).max():.2f}pp')
r = j['new'] / j['old']
print(f'水平比 new/old：中位 {r.median():.4f}  CV {r.std() / r.mean() * 100:.2f}%  '
      f'首 {r.iloc[0]:.3f} 末 {r.iloc[-1]:.3f}')
d = j.loc['2026-11']
for k in ['old', 'new']:
    print(f'  2026-11 平均 {k} {d[k].mean() / 1e12:.3f} 万亿')
for k, s in [('old', po), ('new', pn)]:
    s2 = s + s.shift(1)
    print(f'  {k}: 1日≥4% {int((s >= 4).sum())} 天  2日≥4% {int((s2 >= 4).sum())} 天  ≤-2.3% {int((s <= -2.3).sum())} 天')

print()
print('== 终版策略在两种 0AMV 上的表现 ==')
for name, lab in [('etf510500', '中证500ETF'), ('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]:
    px = B.load_px(name)
    for tag, amv in [('旧 0AMV（仅存续股）', old), ('新 0AMV（含退市股）', new)]:
        pct = amv.pct_change() * 100
        two = pct + pct.shift(1)
        f2 = (two >= 4.0) & (pct >= 2.0)
        K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
                 intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)
        nav, held, tr = run(px, amv, start='2016-11-04', end='2026-11-30', **K)
        ix = px.loc['2016-11-04':'2026-11-30'].index
        ns = pd.Series(nav, index=ix)
        p = B.perf(ns, pd.Series(held, index=ix) > 0)
        ts_ = B.trade_stats(tr, ns)
        print(f'{lab:12s} {tag:20s} 总 {(ns.iloc[-1] - 1) * 100:7.1f}%  年化 {p["cagr"] * 100:5.2f}%  '
              f'回撤 {p["mdd"] * 100:6.2f}%  SR {p["sharpe"]:.2f}  {len(tr)} 笔  胜率 {ts_.get("win_rate", 0):.0%}')
