# -*- coding: utf-8 -*-
"""diag9.py：0AMV 单日涨跌对后市的预测力（决定「减仓」这条规则有没有信号）。"""
import os
import numpy as np, pandas as pd
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
pct = (amv.pct_change() * 100).dropna()

for name, lab in [('etf512100_qfq', '中证1000ETF'), ('idx2000', '中证2000指数'), ('etf510500', '中证500ETF')]:
    px = B.load_px(name)
    r = px['close'].pct_change()
    idx = pct.index.intersection(px.index)
    x = pct.reindex(idx)
    fwd1 = (px['close'].shift(-1) / px['close'] - 1).reindex(idx) * 100
    fwd5 = (px['close'].shift(-5) / px['close'] - 1).reindex(idx) * 100
    fwd10 = (px['close'].shift(-10) / px['close'] - 1).reindex(idx) * 100
    print(f'\n=== {lab}（{idx[0].date()} ~ {idx[-1].date()}，{len(idx)} 天）===')
    bins = [-99, -2, -1, 0, 1, 2, 4, 99]
    lbl = ['<-2%', '-2~-1%', '-1~0%', '0~1%', '1~2%', '2~4%', '>4%']
    g = pd.cut(x, bins=bins, labels=lbl)
    tab = pd.DataFrame({'天数': x.groupby(g, observed=False).size(),
                        '后1日': fwd1.groupby(g, observed=False).mean(),
                        '后5日': fwd5.groupby(g, observed=False).mean(),
                        '后10日': fwd10.groupby(g, observed=False).mean(),
                        '后5日胜率': (fwd5 > 0).groupby(g, observed=False).mean() * 100})
    print(tab.round(2).to_string())
    print(f'  全样本：后1日 {fwd1.mean():+.3f}%  后5日 {fwd5.mean():+.3f}%  后10日 {fwd10.mean():+.3f}%')
    print(f'  相关系数：corr(pct, 后5日) = {x.corr(fwd5):+.3f}；corr(pct, 后1日) = {x.corr(fwd1):+.3f}')
