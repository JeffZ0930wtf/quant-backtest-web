# -*- coding: utf-8 -*-
"""win5.py：最近 5 年窗口的对比 + 滚动 5 年窗口的稳定性检验。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
START5 = '2021-12-01'
END = '2026-11-30'

CASES = [('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数')]
WINS = [(1, '仅单日≥4%'), (2, '仅两日累计≥4%')]


def main():
    out, rows = {}, []
    for name, label in CASES:
        px = B.load_px(name)
        px = px[(px.index >= START5) & (px.index <= END)]
        amv = B.load_amv()
        bh = px['close'] / px['close'].iloc[0]
        base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
                    x_same_day=True, cost_bps=2.0, start=START5, end=END)
        for W, wlab in WINS:
            kw = dict(base)
            kw.update(e1=4.0, e2=99.0) if W == 1 else kw.update(e1=99.0, e2=4.0)
            nav, held, tr = run(px, amv, **kw)
            p = B.perf(nav, held)
            out[(label, wlab)] = nav
            rows.append(dict(标的=label, 口径=wlab, 年化=p['cagr'] * 100, 回撤=p['mdd'] * 100,
                             sharpe=p['sharpe'], calmar=p['cagr'] / abs(p['mdd']),
                             笔数=len(tr), 敞口=held.mean() * 100, 总收益=p['total'] * 100,
                             单笔均值=tr['ret'].mean() * 100, 胜率=(tr['ret'] > 0).mean() * 100,
                             最好=tr['ret'].max() * 100, 最差=tr['ret'].min() * 100))
        n = len(px) / 252
        out[(label, '买入持有')] = bh
        rows.append(dict(标的=label, 口径='买入持有', 年化=(bh.iloc[-1] ** (1 / n) - 1) * 100,
                         回撤=float((bh / bh.cummax() - 1).min() * 100), sharpe=np.nan, calmar=np.nan,
                         笔数=1, 敞口=100.0, 总收益=(bh.iloc[-1] - 1) * 100,
                         单笔均值=np.nan, 胜率=np.nan, 最好=np.nan, 最差=np.nan))

    df = pd.DataFrame(rows)
    print('=== 最近 5 年（2021-12-01 ~ 2026-11-30）===')
    print(df.to_string(index=False, float_format=lambda v: f'{v:7.2f}'))
    pd.DataFrame(out).to_csv(os.path.join(DATA, 'nav_win5.csv'), encoding='utf-8-sig')
    df.to_csv(os.path.join(DATA, 'win5.csv'), index=False, encoding='utf-8-sig')

    # 滚动 5 年：直接用全历史净值切片
    nav = pd.read_csv(os.path.join(DATA, 'nav_win_compare.csv'), header=[0, 1], index_col=0)
    nav.index = pd.to_datetime(nav.index)
    nav.columns = [f'{a}|{b}' for a, b in nav.columns]
    rows2 = []
    for bt in ['中证1000ETF', '中证2000指数']:
        a = nav[f'{bt}|仅单日≥4%'].dropna()
        b = nav[f'{bt}|仅两日累计≥4%'].dropna()
        starts = pd.date_range('2017-11-30', '2021-11-30', freq='6ME')
        for s in starts:
            i0 = a.index.searchsorted(s)
            i0b = b.index.searchsorted(s)
            if i0 >= len(a) - 20:
                continue
            e = a.index[-1]
            yrs = (e - a.index[i0]).days / 365.25
            ca = (a.iloc[-1] / a.iloc[i0]) ** (1 / yrs) - 1
            cb = (b.iloc[-1] / b.iloc[i0b]) ** (1 / yrs) - 1
            rows2.append(dict(标的=bt, 起点=a.index[i0].date(), 终点=e.date(), 年数=round(yrs, 2),
                              单日=ca * 100, 两日=cb * 100, 差=(ca - cb) * 100))
    d2 = pd.DataFrame(rows2)
    print('\n=== 滚动 5 年（每半年一个起点，终点固定 2026-11-30）===')
    print(d2.to_string(index=False, float_format=lambda v: f'{v:6.2f}'))
    print('\n单日胜出窗口数 / 总窗口数：')
    print(d2.groupby('标的')['差'].agg(胜出=lambda s: int((s > 0).sum()), 总数='size',
                                        平均差='mean', 最小差='min', 最大差='max')
          .to_string(float_format=lambda v: f'{v:6.2f}'))
    d2.to_csv(os.path.join(DATA, 'win5_rolling.csv'), index=False, encoding='utf-8-sig')


if __name__ == '__main__':
    main()
