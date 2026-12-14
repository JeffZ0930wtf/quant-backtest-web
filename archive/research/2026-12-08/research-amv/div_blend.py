# -*- coding: utf-8 -*-
"""div_blend.py：空仓期间改持红利低波（中证红利低波动全收益指数 H20269）。"""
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
K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
         intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)

div = pd.read_csv(os.path.join(DATA, 'divlow_tr.csv'), parse_dates=['date']).set_index('date')['close']


def blend(nav, held, idx, rb):
    """持仓日用策略日收益，空仓日用红利低波；买入当日先吃红利低波再付成本。"""
    nav = pd.Series(nav, index=idx)
    rs = nav.pct_change().fillna(0).values
    hs = pd.Series(held, index=idx).values
    out = np.ones(len(idx))
    for t in range(1, len(idx)):
        if hs[t] and not hs[t - 1]:
            out[t] = out[t - 1] * (1 + rb[t]) * (1 + rs[t])
        elif hs[t]:
            out[t] = out[t - 1] * (1 + rs[t])
        elif hs[t - 1]:
            out[t] = out[t - 1] * (1 + rs[t])
        else:
            out[t] = out[t - 1] * (1 + rb[t])
    return pd.Series(out, index=idx)


for name, lab in [('etf510500', '中证500ETF'), ('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]:
    px = B.load_px(name)
    for st, en, pn in [('2016-11-04', '2026-11-30', '10年'), ('2021-12-01', '2026-11-30', '近5年')]:
        nav, held, tr = run(px, amv, start=st, end=en, **K)
        idx = px.loc[st:en].index
        rb = div.reindex(idx).ffill().pct_change().fillna(0.0).values
        n_pure = pd.Series(nav, index=idx)
        n_mix = blend(nav, held, idx, rb)
        n_div = (1 + pd.Series(rb, index=idx)).cumprod()
        n_bh = px['close'].loc[st:en] / px['close'].loc[st:en].iloc[0]
        for tag, s, h in [('纯策略（空仓吃 0）', n_pure, pd.Series(held, index=idx)),
                          ('空仓买红利低波', n_mix, pd.Series(np.ones(len(idx)), index=idx)),
                          ('全程红利低波', n_div, pd.Series(np.ones(len(idx)), index=idx))]:
            p = B.perf(s, h > 0)
            print(f'{lab} {pn} {tag:16s} 总 {(s.iloc[-1]-1)*100:7.1f}%  年化 {p["cagr"]*100:5.2f}%  '
                  f'回撤 {p["mdd"]*100:6.2f}%  SR {p["sharpe"]:.2f}  Calmar {p["cagr"]/abs(p["mdd"]):.2f}')
        p = B.perf(n_bh, pd.Series(np.ones(len(idx)), index=idx) > 0)
        print(f'{lab} {pn} {"买入持有ETF":16s} 总 {(n_bh.iloc[-1]-1)*100:7.1f}%  年化 {p["cagr"]*100:5.2f}%  '
              f'回撤 {p["mdd"]*100:6.2f}%  SR {p["sharpe"]:.2f}')
        # 空仓期红利低波的表现
        hs = pd.Series(held, index=idx).astype(bool)
        flat = ~hs
        rbf = pd.Series(rb, index=idx)
        print(f'   空仓天数 {flat.sum()}（{flat.mean()*100:.0f}%），空仓期红利低波日均 {rbf[flat].mean()*100:+.3f}%'
              f'（折年 {(np.prod(1+rbf[flat])**(240/flat.sum())-1)*100:+.1f}%），持仓期日均 {rbf[hs].mean()*100:+.3f}%')
        print()
