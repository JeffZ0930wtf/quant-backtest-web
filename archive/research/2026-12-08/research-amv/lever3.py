# -*- coding: utf-8 -*-
"""两层止损 + 满仓满杠杆：
   入场 2x；0AMV 单日跌幅 >=1.5%（收盘）-> 次日开盘把杠杆降回 1x；
   本金层仍按原规则出场（-2.3% 可 14:50 当日收盘清仓）。
"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def simulate(px, trades, L=2.0, delev=None, L_after=1.0, rate=0.05, cost_bps=2.0, force=1.3):
    idx = px.index
    o = px['open'].values.astype(float); c = px['close'].values.astype(float)
    n = len(idx)
    ent = {pd.Timestamp(r['entry_date']): r['entry_px'] for _, r in trades.iterrows()}
    ext = {pd.Timestamp(r['exit_date']): r['exit_px'] for _, r in trades.iterrows()}
    # delev: Series(bool) 收盘信号 -> 次日开盘执行
    dl = set()
    if delev is not None:
        dl_idx = delev[delev.fillna(False).astype(bool)].index
        for d in dl_idx:
            try:
                j = idx.get_loc(pd.Timestamp(d))
            except KeyError:
                continue
            if j + 1 < n:
                dl.add(idx[j + 1])

    cost = cost_bps / 1e4
    cash, sh = 1.0, 0.0
    nav = np.empty(n); ex = np.empty(n); ratio = np.full(n, np.inf); blow = 0
    ndelev = 0
    for t in range(n):
        d = idx[t]
        if d in ent:
            p0 = ent[d]
            sh = cash / p0; cash = 0.0
            if L > 1:
                extra = (L - 1) * sh
                sh += extra
                cash -= extra * p0 * (1 + cost)
        elif d in dl and sh > 0 and L > 1:
            E_open = cash + sh * o[t]
            if cash < 0:                      # 仍有负债才需要去杠杆
                dsh = L_after * E_open / o[t] - sh
                sh += dsh
                cash -= dsh * o[t] + abs(dsh) * o[t] * cost
                ndelev += 1
        if d in ext:
            cash = cash + sh * ext[d]; sh = 0.0
        debt = max(0.0, -cash)
        cash -= debt * rate / 252.0
        E = cash + sh * c[t]
        nav[t] = E
        ex[t] = (sh * c[t]) / E if E > 1e-12 else 0.0
        if debt > 0:
            ratio[t] = (sh * c[t]) / debt
            if ratio[t] < force:
                blow += 1
                cash += sh * c[t] * (1 - cost); sh = 0.0
                nav[t] = cash
    return pd.Series(nav, index=idx), pd.Series(ex, index=idx), blow, ndelev


def line(tag, nav, ex, blow=0, ndelev=0, extra=''):
    p = B.perf(nav, ex)
    cal = p['cagr'] / abs(p['mdd']) if p['mdd'] else np.nan
    print(f'{tag:30s} tot {p["total"]*100:9.1f}%  cagr {p["cagr"]*100:6.2f}%  mdd {p["mdd"]*100:7.1f}%  '
          f'sharpe {p["sharpe"]:5.2f}  calmar {cal:5.2f}  敞口 {ex.mean()*100:5.1f}%  去杠杆 {ndelev:3d}  {extra}')
    return dict(tag=tag, tot=p['total'] * 100, cagr=p['cagr'] * 100, mdd=p['mdd'] * 100,
                sharpe=p['sharpe'], calmar=cal, expo=ex.mean() * 100, ndelev=ndelev, blow=blow)


def main():
    amv = B.load_amv()
    px = B.load_px('etf512100_qfq')
    S = '2016-11-04'
    pct = (amv.pct_change() * 100)
    base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start=S)
    etf_pct = px['close'].pct_change() * 100

    nav0, held0, tr0 = run(px, amv, **base)
    nav1, held1, tr1 = run(px, amv, x_same_day=True, **base)
    print(f'交易笔数：次日开盘出 -2.3% 版 {len(tr0)} 笔；14:50 当日清仓版 {len(tr1)} 笔')

    d_amv = (pct <= -1.5)
    d_etf = (etf_pct <= -1.5)
    rows = []
    print('\n--- A. 基准：不加杠杆 ---')
    rows.append(line('1x 次日开盘出场', nav0, held0))
    rows.append(line('1x + 14:50 当日清仓', nav1, held1))

    print('\n--- B. 入场 2x（满仓满杠杆），两层止损 ---')
    for tag, tr, nav_ in [('2x 次日开盘出场', tr0, nav0), ('2x + 14:50 清仓', tr1, nav1)]:
        n2, e2, b2, k2 = simulate(px, tr, L=2.0)
        rows.append(line(tag, n2, e2, b2, k2))
        n3, e3, b3, k3 = simulate(px, tr, L=2.0, delev=d_amv)
        rows.append(line(tag + ' +0AMV1.5%去杠杆', n3, e3, b3, k3))
        n4, e4, b4, k4 = simulate(px, tr, L=2.0, delev=d_etf)
        rows.append(line(tag + ' +ETF1.5%去杠杆', n4, e4, b4, k4))

    print('\n--- C. 去杠杆阈值敏感性（14:50 清仓版，2x）---')
    for thr in (1.0, 1.5, 2.0, 2.5):
        n5, e5, b5, k5 = simulate(px, tr1, L=2.0, delev=(pct <= -thr))
        rows.append(line(f'2x 0AMV-{thr}% 去杠杆', n5, e5, b5, k5))

    print('\n--- D. 杠杆倍数（0AMV1.5% 去杠杆 + 14:50 清仓）---')
    for L in (1.5, 2.0, 2.5, 3.0):
        n6, e6, b6, k6 = simulate(px, tr1, L=L, delev=d_amv)
        rows.append(line(f'L={L}x 两层止损', n6, e6, b6, k6))

    print('\n--- E. 去杠杆后是否还有效（只看 1x 层被降杠杆那些交易）---')
    if len(tr1):
        dd_ = tr1[tr1['ret'] < 0]
        print(f'  亏损交易 {len(dd_)} 笔，平均 {dd_["ret"].mean()*100:.2f}%')
        print(f'  全体 {len(tr1)} 笔，平均 {tr1["ret"].mean()*100:.2f}%')

    pd.DataFrame(rows).to_csv(os.path.join(DATA, 'lever3.csv'), index=False, encoding='utf-8-sig')


if __name__ == '__main__':
    main()
