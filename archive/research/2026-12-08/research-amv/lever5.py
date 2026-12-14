# -*- coding: utf-8 -*-
"""统一止损口径：1.5x（本金 100% + 融资 50%），不分层去杠杆；
   -2.3% 那条改成 14:30 盘中判定、当日直接止损（用收盘价代理 14:30 成交）。
"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
from lever3 import simulate

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def line(tag, nav, ex, blow=0, extra=''):
    p = B.perf(nav, ex)
    cal = p['cagr'] / abs(p['mdd']) if p['mdd'] else np.nan
    print(f'{tag:28s} tot {p["total"]*100:9.1f}%  cagr {p["cagr"]*100:6.2f}%  mdd {p["mdd"]*100:7.1f}%  '
          f'sharpe {p["sharpe"]:5.2f}  calmar {cal:5.2f}  敞口 {ex.mean()*100:5.1f}%  {extra}')
    return dict(tag=tag, tot=p['total'] * 100, cagr=p['cagr'] * 100, mdd=p['mdd'] * 100,
                sharpe=p['sharpe'], calmar=cal, expo=ex.mean() * 100, blow=blow)


def main():
    amv = B.load_amv(); px = B.load_px('etf512100_qfq')
    base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start='2016-11-04')

    navN, heldN, trN = run(px, amv, **base)                    # 次日开盘出场
    navS, heldS, trS = run(px, amv, x_same_day=True, **base)    # 14:30 当日出场（收盘代理）
    print(f'笔数：次日开盘版 {len(trN)}；14:30 当日版 {len(trS)}')
    print(f'出场原因（14:30 版）：{trS["exit_why"].value_counts().to_dict()}')

    rows = []
    print('\n--- A. 统一止损，三种杠杆 ---')
    for L in (1.0, 1.5, 2.0):
        n1, e1, _, _ = simulate(px, trN, L=L)
        rows.append(line(f'{L}x 次日开盘出场', n1, e1))
        n2, e2, _, _ = simulate(px, trS, L=L)
        rows.append(line(f'{L}x 14:30 当日出场', n2, e2))

    print('\n--- B. 融资利率敏感性（1.5x，14:30 出场）---')
    for r in (0.03, 0.05, 0.08):
        n3, e3, _, _ = simulate(px, trS, L=1.5, rate=r)
        line(f'1.5x 利率{r*100:.0f}%', n3, e3)

    print('\n--- C. 14:30 出场对单笔的影响（1.5x）---')
    tr = trS.copy()
    print(f'  平均持有 {((tr["exit_date"]-tr["entry_date"]).dt.days).mean():.1f} 天；'
          f'单笔均值（出场口径）{tr["ret"].mean()*100:.2f}%，最差 {tr["ret"].min()*100:.2f}%')

    print('\n--- D. 分段：2016-11~2018-10 最大回撤那段 ---')
    for tag, tr_ in [('次日开盘', trN), ('14:30 当日', trS)]:
        n4, e4, _, _ = simulate(px, tr_, L=1.5)
        seg = n4.loc['2016-11-22':'2018-10-29']
        dd = (seg / seg.cummax() - 1).min() * 100
        print(f'  {tag:10s} 区间收益 {(seg.iloc[-1]/seg.iloc[0]-1)*100:7.1f}%   区间回撤 {dd:6.1f}%')

    pd.DataFrame(rows).to_csv(os.path.join(DATA, 'lever5.csv'), index=False, encoding='utf-8-sig')

    # 存净值供画图
    n15s, e15s, _, _ = simulate(px, trS, L=1.5)
    n15n, e15n, _, _ = simulate(px, trN, L=1.5)
    n10s, e10s, _, _ = simulate(px, trS, L=1.0)
    pd.DataFrame({'1.0x_1430': n10s, '1.5x_次日': n15n, '1.5x_1430': n15s}).to_csv(
        os.path.join(DATA, 'nav_15x.csv'), encoding='utf-8-sig')


if __name__ == '__main__':
    main()
