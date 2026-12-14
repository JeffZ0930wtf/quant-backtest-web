# -*- coding: utf-8 -*-
"""入场网格：阈值 3.5%~5.0% × 窗口 1日/2日，买入统一为信号当日 14:30 收盘价。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def main():
    amv = B.load_amv(); px = B.load_px('etf512100_qfq')
    base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                x_same_day=True, cost_bps=2.0, start='2016-11-04')

    rows = []
    for W in (1, 2, 0):
        for T in np.round(np.arange(3.5, 5.01, 0.1), 2):
            kw = dict(base)
            if W == 1:
                kw.update(e1=float(T), e2=99.0)
            elif W == 2:
                kw.update(e1=99.0, e2=float(T))
            else:                      # 0 = OR：单日 或 两日累计
                kw.update(e1=float(T), e2=float(T))
            nav, held, tr = run(px, amv, **kw)
            p = B.perf(nav, held)
            row = dict(win=W, thr=float(T), cagr=p['cagr'] * 100, mdd=p['mdd'] * 100,
                       sharpe=p['sharpe'], calmar=p['cagr'] / abs(p['mdd']),
                       n=len(tr), expo=held.mean() * 100, tot=p['total'] * 100,
                       avgret=tr['ret'].mean() * 100 if len(tr) else np.nan,
                       win_rate=(tr['ret'] > 0).mean() * 100 if len(tr) else np.nan,
                       hold=(pd.to_datetime(tr['exit_date']) - pd.to_datetime(tr['entry_date'])).dt.days.mean())
            rows.append(row)
    df = pd.DataFrame(rows)

    # 参考：现行 OR 规则
    ref = {}
    for tag, kw2 in [('OR规则·次日开盘买', dict(same_day=False, x_same_day=True)),
                     ('OR规则·14:30当天买', dict(same_day=True, x_same_day=True))]:
        kw = dict(base); kw.update(kw2); kw.update(e1=4.0, e2=4.0)
        nav, held, tr = run(px, amv, **kw)
        p = B.perf(nav, held)
        ref[tag] = dict(cagr=p['cagr'] * 100, mdd=p['mdd'] * 100, sharpe=p['sharpe'],
                        calmar=p['cagr'] / abs(p['mdd']), n=len(tr), expo=held.mean() * 100)

    print('=== 窗口=1日 ===')
    print(df[df.win == 1][['thr', 'cagr', 'mdd', 'sharpe', 'n', 'expo', 'avgret', 'win_rate']]
          .to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
    print('\n=== 窗口=2日累计（纯累计，不含单日 OR）===')
    print(df[df.win == 2][['thr', 'cagr', 'mdd', 'sharpe', 'n', 'expo', 'avgret', 'win_rate']]
          .to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
    print('\n=== 窗口=OR（单日 或 两日累计）===')
    print(df[df.win == 0][['thr', 'cagr', 'mdd', 'sharpe', 'n', 'expo', 'avgret', 'win_rate']]
          .to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
    print('\n=== 参考：现行 OR 规则 ===')
    for k, v in ref.items():
        print(f'{k:20s} cagr {v["cagr"]:6.2f}%  mdd {v["mdd"]:6.1f}%  SR {v["sharpe"]:4.2f}  '
              f'Calmar {v["calmar"]:4.2f}  笔数 {v["n"]:3d}  敞口 {v["expo"]:4.1f}%')

    print('\n=== 各窗口最优 ===')
    for W in (1, 2, 0):
        s = df[df.win == W]
        b = s.loc[s['cagr'].idxmax()]
        print(f'  {W}日窗口 最优阈值 {b["thr"]:.1f}%  年化 {b["cagr"]:.2f}%  回撤 {b["mdd"]:.1f}%  '
              f'Sharpe {b["sharpe"]:.2f}  Calmar {b["calmar"]:.2f}  笔数 {int(b["n"])}')

    df.to_csv(os.path.join(DATA, 'entry_grid.csv'), index=False, encoding='utf-8-sig')
    pd.DataFrame([dict(tag=k, **v) for k, v in ref.items()]).to_csv(
        os.path.join(DATA, 'entry_grid_ref.csv'), index=False, encoding='utf-8-sig')


if __name__ == '__main__':
    main()
