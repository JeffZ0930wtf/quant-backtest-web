# -*- coding: utf-8 -*-
"""峰值回撤止损 2%~10% 全扫描（1x 与 1.5x，14:30 统一止损口径）。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
from lever5 import line

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def main():
    amv = B.load_amv(); px = B.load_px('etf512100_qfq')
    rows = []
    stops = [2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 9.0, 10.0]
    for s in stops:
        kw = dict(use_ma=True, intraday=s, intraday_ref='pos_peak', same_day=False,
                  x_same_day=True, start='2016-11-04')
        nav, held, tr = run(px, amv, **kw)
        p = B.perf(nav, held)
        why = tr['exit_why'].value_counts().to_dict()
        hold = (pd.to_datetime(tr['exit_date']) - pd.to_datetime(tr['entry_date'])).dt.days.mean()
        row = dict(stop=s, cagr=p['cagr'] * 100, mdd=p['mdd'] * 100, sharpe=p['sharpe'],
                   calmar=p['cagr'] / abs(p['mdd']), n=len(tr), hold=hold,
                   expo=held.mean() * 100, tot=p['total'] * 100,
                   why_intraday=why.get('intraday', 0), why_ma=why.get('ma13', 0),
                   why_amv=why.get('amv1450', 0) + why.get('amv-2.3', 0),
                   win=(tr['ret'] > 0).mean() * 100, avgret=tr['ret'].mean() * 100)
        # 1.5x
        n15, e15, _, _ = __import__('lever3').simulate(px, tr, L=1.5)
        q = B.perf(n15, e15)
        row.update(cagr15=q['cagr'] * 100, mdd15=q['mdd'] * 100, sharpe15=q['sharpe'],
                   calmar15=q['cagr'] / abs(q['mdd']), tot15=q['total'] * 100)
        rows.append(row)
        print(f'stop {s:4.1f}%  1x: {row["cagr"]:6.2f}% / {row["mdd"]:6.1f}% / SR {row["sharpe"]:4.2f} '
              f'| 1.5x: {row["cagr15"]:6.2f}% / {row["mdd15"]:6.1f}% / SR {row["sharpe15"]:4.2f} '
              f'| 笔数 {row["n"]:3d} 持有 {row["hold"]:4.1f}天 敞口 {row["expo"]:4.1f}% '
              f'| 出场 峰值{row["why_intraday"]:2d}/MA{row["why_ma"]:2d}/AMV{row["why_amv"]:2d}')

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(DATA, 'peak_sweep.csv'), index=False, encoding='utf-8-sig')
    print('\n最优（1x）:', df.loc[df['cagr'].idxmax(), ['stop', 'cagr', 'mdd', 'sharpe']].to_dict())
    print('最优（1.5x）:', df.loc[df['cagr15'].idxmax(), ['stop', 'cagr15', 'mdd15', 'sharpe15']].to_dict())
    print('最优 Calmar（1x）:', df.loc[df['calmar'].idxmax(), ['stop', 'calmar', 'cagr', 'mdd']].to_dict())


if __name__ == '__main__':
    main()
