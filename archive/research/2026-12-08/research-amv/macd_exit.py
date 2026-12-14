# -*- coding: utf-8 -*-
"""macd_exit.py：出场端再加一个 MACD 死叉，有没有用。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
pct = amv.pct_change() * 100.0
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)


def macd(s, fast=12, slow=26, sig=9):
    dif = s.ewm(span=fast, adjust=False).mean() - s.ewm(span=slow, adjust=False).mean()
    dea = dif.ewm(span=sig, adjust=False).mean()
    dead = (dif < dea) & (dif.shift(1) >= dea.shift(1))
    return dif, dea, dead


dif_a, dea_a, dead_a = macd(amv)          # 0AMV 的 MACD
CASES = [('etf510500', '中证500'), ('etf512100_qfq', '中证1000'), ('idx2000', '中证2000')]
PERIODS = [('2016-11-04', '2026-11-30', '10年'), ('2021-12-01', '2026-11-30', '近5年')]

print('=== 诊断：0AMV MACD 死叉的频次与后续收益（中证1000ETF）===')
px = B.load_px('etf512100_qfq')
dif_p, dea_p, dead_p = macd(px['close'])
idx = pct.index.intersection(px.index)
for lab, dd in [('0AMV 死叉', dead_a.reindex(idx).fillna(False)),
                ('ETF 价格死叉', dead_p.reindex(idx).fillna(False))]:
    d = dd[dd].index
    d = d[(d >= idx[0]) & (d <= idx[-1])]
    f5 = (px['close'].shift(-5) / px['close'] - 1).reindex(d) * 100
    f10 = (px['close'].shift(-10) / px['close'] - 1).reindex(d) * 100
    f20 = (px['close'].shift(-20) / px['close'] - 1).reindex(d) * 100
    print(f'  {lab}: {len(d)} 次，后5日 {f5.mean():+.2f}%（胜率 {(f5>0).mean()*100:.0f}%），'
          f'后10日 {f10.mean():+.2f}%，后20日 {f20.mean():+.2f}%')
print(f'  对照：全样本后5日 {(px["close"].shift(-5)/px["close"]-1).reindex(idx).mean()*100:+.2f}%')

rows = []
for name, lab in CASES:
    px = B.load_px(name)
    dif_p, dea_p, dead_p = macd(px['close'])
    for st, en, pn in PERIODS:
        base_kw = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, intraday=4.0,
                       intraday_ref='pos_peak', same_day=True, x_same_day=True,
                       cost_bps=2.0, start=st, end=en)
        cfgs = [
            ('MA13（现用）', dict(ma=13, use_ma=True)),
            ('MA13 + 0AMV死叉', dict(ma=13, use_ma=True, x_extra=dead_a)),
            ('MA13 + 价格死叉', dict(ma=13, use_ma=True, x_extra=dead_p)),
            ('MA10', dict(ma=10, use_ma=True)),
            ('MA10 + 0AMV死叉', dict(ma=10, use_ma=True, x_extra=dead_a)),
            ('MA10 + 价格死叉', dict(ma=10, use_ma=True, x_extra=dead_p)),
            ('只靠 0AMV死叉', dict(ma=13, use_ma=False, x_extra=dead_a)),
            ('只靠 价格死叉', dict(ma=13, use_ma=False, x_extra=dead_p)),
        ]
        for tag, kw in cfgs:
            nav, held, tr = run(px, amv, **base_kw, **kw)
            p = B.perf(pd.Series(nav), held > 0)
            n_macd = int((tr['exit_why'].astype(str) == 'macd').sum())
            rows.append(dict(标的=lab, 期间=pn, 配置=tag, 年化=p['cagr'] * 100, 回撤=p['mdd'] * 100,
                             SR=p['sharpe'], Calmar=p['cagr'] / abs(p['mdd']), 笔数=len(tr),
                             死叉出场=n_macd, 单笔=tr['ret'].mean() * 100 if len(tr) else np.nan))

df = pd.DataFrame(rows)
for pn in ['10年', '近5年']:
    print(f'\n===== {pn} =====')
    print(df[df['期间'] == pn].drop(columns=['期间']).to_string(index=False, float_format=lambda v: f'{v:6.2f}'))
df.to_csv(os.path.join(DATA, 'macd_exit.csv'), index=False, encoding='utf-8-sig')
