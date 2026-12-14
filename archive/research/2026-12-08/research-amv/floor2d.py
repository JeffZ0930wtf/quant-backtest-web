# -*- coding: utf-8 -*-
"""floor2d.py：两日累计 ≥4% 加一个「当日最低涨幅」门槛。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
CASES = [('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]
FLOORS = [-99, 0.0, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5]
PERIODS = [('2016-11-04', '2026-11-30', '全期'), ('2021-12-01', '2026-11-30', '近5年')]


def main():
    amv = B.load_amv()
    pct = amv.pct_change() * 100.0
    two = pct + pct.shift(1)

    rows = []
    for name, label in CASES:
        px = B.load_px(name)
        for start, end, pname in PERIODS:
            base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                        x_same_day=True, cost_bps=2.0, start=start, end=end)
            # 基准：单日 或 两日（现行）
            nav, held, tr = run(px, amv, e1=4.0, e2=4.0, **base)
            p = B.perf(nav, held)
            rows.append(dict(标的=label, 期间=pname, 口径='现行：单日或两日', cagr=p['cagr'] * 100,
                             mdd=p['mdd'] * 100, sharpe=p['sharpe'], calmar=p['cagr'] / abs(p['mdd']),
                             n=len(tr), expo=held.mean() * 100, avg=tr['ret'].mean() * 100,
                             win=(tr['ret'] > 0).mean() * 100))
            # 仅单日
            nav, held, tr = run(px, amv, e1=4.0, e2=99.0, **base)
            p = B.perf(nav, held)
            rows.append(dict(标的=label, 期间=pname, 口径='仅单日', cagr=p['cagr'] * 100,
                             mdd=p['mdd'] * 100, sharpe=p['sharpe'], calmar=p['cagr'] / abs(p['mdd']),
                             n=len(tr), expo=held.mean() * 100, avg=tr['ret'].mean() * 100,
                             win=(tr['ret'] > 0).mean() * 100))
            # 单日 + (两日 且 当日 ≥ floor)
            for f in FLOORS:
                extra = (two.reindex(amv.index) >= 4.0) & (pct.reindex(amv.index) >= f) if f > -90 else None
                nav, held, tr = run(px, amv, e1=4.0, e2=99.0, ent_extra=extra, **base)
                p = B.perf(nav, held)
                tag = '两日+当日≥%.1f%%' % f if f > -90 else '两日（无当日门槛）'
                rows.append(dict(标的=label, 期间=pname, 口径=tag, cagr=p['cagr'] * 100,
                                 mdd=p['mdd'] * 100, sharpe=p['sharpe'],
                                 calmar=p['cagr'] / abs(p['mdd']), n=len(tr),
                                 expo=held.mean() * 100, avg=tr['ret'].mean() * 100,
                                 win=(tr['ret'] > 0).mean() * 100))
    df = pd.DataFrame(rows)
    for pname in ['全期', '近5年']:
        print(f'\n===== {pname} =====')
        sub = df[df['期间'] == pname]
        print(sub.to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
    df.to_csv(os.path.join(DATA, 'floor2d.csv'), index=False, encoding='utf-8-sig')


if __name__ == '__main__':
    main()
