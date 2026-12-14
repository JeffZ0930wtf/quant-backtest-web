# -*- coding: utf-8 -*-
"""win_compare.py：单日4% vs 两日累计4% 在中证1000 / 中证2000 上的净值对比。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
START = '2016-11-04'

CASES = [('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]
WINS = [(1, '仅单日≥4%'), (2, '仅两日累计≥4%')]


def main():
    out = {}
    rows = []
    for name, label in CASES:
        px = B.load_px(name)
        px = px[px.index >= START]
        amv = B.load_amv()
        # 买入持有
        bh = (px['close'] / px['close'].iloc[0]).values
        base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                    x_same_day=True, cost_bps=2.0, start=START)
        for W, wlab in WINS:
            kw = dict(base)
            if W == 1:
                kw.update(e1=4.0, e2=99.0)
            else:
                kw.update(e1=99.0, e2=4.0)
            nav, held, tr = run(px, amv, **kw)
            p = B.perf(nav, held)
            out[(label, wlab)] = nav
            rows.append(dict(标的=label, 口径=wlab, 年化=p['cagr'] * 100, 回撤=p['mdd'] * 100,
                             sharpe=p['sharpe'], calmar=p['cagr'] / abs(p['mdd']),
                             笔数=len(tr), 敞口=held.mean() * 100, 总收益=p['total'] * 100,
                             单笔均值=tr['ret'].mean() * 100,
                             胜率=(tr['ret'] > 0).mean() * 100))
        bh_s = pd.Series(bh, index=px.index)
        n = len(px) / 252
        rows.append(dict(标的=label, 口径='买入持有', 年化=(bh_s.iloc[-1] ** (1 / n) - 1) * 100,
                         回撤=float((bh_s / bh_s.cummax() - 1).min() * 100),
                         sharpe=np.nan, calmar=np.nan, 笔数=1, 敞口=100.0,
                         总收益=(bh_s.iloc[-1] - 1) * 100, 单笔均值=np.nan, 胜率=np.nan))
        out[(label, '买入持有')] = bh_s

    df = pd.DataFrame(rows)
    print(df.to_string(index=False, float_format=lambda v: f'{v:7.2f}'))

    navdf = pd.DataFrame(out)
    navdf.to_csv(os.path.join(DATA, 'nav_win_compare.csv'), encoding='utf-8-sig')
    df.to_csv(os.path.join(DATA, 'win_compare.csv'), index=False, encoding='utf-8-sig')


if __name__ == '__main__':
    main()
