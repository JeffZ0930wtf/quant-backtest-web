# -*- coding: utf-8 -*-
"""roll5.py：真正的滚动 5 年期（每月末为终点，起点 = 终点 − 5 年）。"""
import os
import numpy as np, pandas as pd

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
nav = pd.read_csv(os.path.join(DATA, 'nav_win_compare.csv'), header=[0, 1], index_col=0)
nav.index = pd.to_datetime(nav.index)
nav.columns = [f'{a}|{b}' for a, b in nav.columns]

rows = []
for bt in ['中证1000ETF', '中证2000指数']:
    a = nav[f'{bt}|仅单日≥4%'].dropna()
    b = nav[f'{bt}|仅两日累计≥4%'].dropna()
    ends = pd.date_range('2021-11-30', '2026-11-30', freq='ME')
    for e in ends:
        ia = a.index.searchsorted(e, side='right') - 1
        ib = b.index.searchsorted(e, side='right') - 1
        if ia < 0 or ib < 0:
            continue
        sa = a.index.searchsorted(e - pd.DateOffset(years=5))
        sb = b.index.searchsorted(e - pd.DateOffset(years=5))
        if sa >= ia or sb >= ib:
            continue
        yrs = (a.index[ia] - a.index[sa]).days / 365.25
        ca = (a.iloc[ia] / a.iloc[sa]) ** (1 / yrs) - 1
        cb = (b.iloc[ib] / b.iloc[sb]) ** (1 / yrs) - 1
        rows.append(dict(标的=bt, 终点=a.index[ia].date(), 起点=a.index[sa].date(),
                         单日=ca * 100, 两日=cb * 100, 差=(ca - cb) * 100))
d = pd.DataFrame(rows)
print(d.groupby('标的')['差'].agg(窗口数='size', 单日胜出=lambda s: int((s > 0).sum()),
                                 平均='mean', 最小='min', 最大='max')
      .to_string(float_format=lambda v: f'{v:6.2f}'))
print()
print(d[d['终点'].astype(str).str.startswith(('2021', '2022', '2023', '2024', '2025', '2026'))]
      .iloc[::6].to_string(index=False, float_format=lambda v: f'{v:6.2f}'))
d.to_csv(os.path.join(DATA, 'roll5.csv'), index=False, encoding='utf-8-sig')
