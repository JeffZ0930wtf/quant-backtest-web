# -*- coding: utf-8 -*-
"""两层止损的诊断：去杠杆到底救了多少、又砍掉了多少。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
from lever3 import simulate

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def trade_pnl(px, trades, L=2.0, delev=None, L_after=1.0, rate=0.05, cost_bps=2.0):
    """逐笔重放，返回每笔在'权益口径'下的收益与是否去杠杆。"""
    idx = px.index
    o = px['open'].values.astype(float); c = px['close'].values.astype(float)
    n = len(idx)
    dl = set()
    if delev is not None:
        for d in delev[delev.fillna(False).astype(bool)].index:
            try:
                j = idx.get_loc(pd.Timestamp(d))
            except KeyError:
                continue
            if j + 1 < n:
                dl.add(idx[j + 1])
    cost = cost_bps / 1e4
    out = []
    for _, r in trades.iterrows():
        d0 = pd.Timestamp(r['entry_date']); d1 = pd.Timestamp(r['exit_date'])
        p0 = r['entry_px']; p1 = r['exit_px']
        j0 = idx.get_loc(d0); j1 = idx.get_loc(d1)
        cash = 1.0; sh = 0.0; hit = False; eq_at_delev = None
        for t in range(j0, j1 + 1):
            d = idx[t]
            if t == j0:
                sh = cash / p0; cash = 0.0
                if L > 1:
                    extra = (L - 1) * sh
                    sh += extra; cash -= extra * p0 * (1 + cost)
            elif d in dl and sh > 0 and L > 1 and cash < 0:
                E_open = cash + sh * o[t]
                dsh = L_after * E_open / o[t] - sh
                sh += dsh; cash -= dsh * o[t] + abs(dsh) * o[t] * cost
                hit = True; eq_at_delev = E_open
            cash -= max(0.0, -cash) * rate / 252.0
        cash += sh * p1
        out.append(dict(entry=d0.date(), exit=d1.date(), ret=float(cash / 1.0 - 1.0),
                        delev=hit, eq_delev=(eq_at_delev or np.nan)))
    return pd.DataFrame(out)


def main():
    amv = B.load_amv(); px = B.load_px('etf512100_qfq')
    pct = amv.pct_change() * 100
    base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start='2016-11-04')
    nav1, held1, tr1 = run(px, amv, x_same_day=True, **base)

    t2 = trade_pnl(px, tr1, L=2.0)
    t2d = trade_pnl(px, tr1, L=2.0, delev=(pct <= -1.5))
    m = t2.merge(t2d, on=['entry', 'exit'], suffixes=('_2x', '_2xd'))
    print('--- 逐笔（权益口径，2x）---')
    print(f'最差单笔：不去杠杆 {m["ret_2x"].min()*100:6.2f}%   去杠杆 {m["ret_2xd"].min()*100:6.2f}%')
    print(f'平均单笔：不去杠杆 {m["ret_2x"].mean()*100:6.2f}%   去杠杆 {m["ret_2xd"].mean()*100:6.2f}%')
    print(f'胜率    ：不去杠杆 {(m["ret_2x"]>0).mean()*100:6.1f}%   去杠杆 {(m["ret_2xd"]>0).mean()*100:6.1f}%')
    print(f'去杠杆触发 {int(m["delev_2xd"].sum())} 笔 / 共 {len(m)} 笔')
    sub = m[m['delev_2xd']]
    print(f'\n触发去杠杆的 {len(sub)} 笔：去杠杆时权益 {sub["eq_delev_2xd"].mean()*100:6.2f}%，'
          f'最终 {sub["ret_2xd"].mean()*100:6.2f}%（不去杠杆会是 {sub["ret_2x"].mean()*100:6.2f}%）')
    print(f'去杠杆的净效果：{ (sub["ret_2xd"]-sub["ret_2x"]).sum()*100:6.2f} 个百分点（合计）')

    print('\n--- 2016-11-22 ~ 2018-10-29 那段最大回撤 ---')
    for tag, delev in [('2x 不去杠杆', None), ('2x +0AMV1.5%去杠杆', pct <= -1.5)]:
        nav, ex, b, k = simulate(px, tr1, L=2.0, delev=delev)
        seg = nav.loc['2016-11-22':'2018-10-29']
        dd = (seg / seg.cummax() - 1).min() * 100
        print(f'  {tag:22s} 区间收益 {(seg.iloc[-1]/seg.iloc[0]-1)*100:7.1f}%   区间回撤 {dd:6.1f}%')

    print('\n--- 若 1.5% 去杠杆改成「当日收盘就减」（无隔夜等待，不可实现，仅上界）---')
    # 用当日收盘价近似的上界：把 delev 提前一天
    idx = px.index
    dl_series = (pct <= -1.5)
    print('  （略：见报告中的定性讨论）')

    print('\n--- 亏损交易分布（2x 不去杠杆）---')
    neg = m[m['ret_2x'] < 0].sort_values('ret_2x')
    print(neg[['entry', 'exit', 'ret_2x', 'ret_2xd']].head(8).to_string(index=False,
          float_format=lambda v: f'{v*100:7.2f}%'))


if __name__ == '__main__':
    main()
