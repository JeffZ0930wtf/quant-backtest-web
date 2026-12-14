# -*- coding: utf-8 -*-
"""列出回测里所有由 0AMV 触发的入场时间点。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def main():
    amv = B.load_amv(); px = B.load_px('etf512100_qfq')
    kw = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False,
              x_same_day=True, start='2016-11-04')
    nav, held, tr = run(px, amv, **kw)

    pct = (amv.pct_change() * 100).reindex(px.index)
    two = (pct + pct.shift(1))
    idx = list(px.index)
    pos = {d: i for i, d in enumerate(idx)}

    rows = []
    for k, (_, r) in enumerate(tr.iterrows(), 1):
        ed = pd.Timestamp(r['entry_date'])
        j = pos.get(ed)
        sig = idx[j - 1] if j and j > 0 else pd.NaT
        p1 = pct.get(sig, np.nan); p2 = two.get(sig, np.nan)
        typ = '单日' if (p1 is not None and p1 >= 4.0) else '两日'
        val = p1 if typ == '单日' else p2
        rows.append(dict(no=k, signal=sig.date() if pd.notna(sig) else '',
                         typ=typ, amv=round(float(val), 2),
                         entry=ed.date(), exit=pd.Timestamp(r['exit_date']).date(),
                         why=r['exit_why'], days=(pd.Timestamp(r['exit_date']) - ed).days,
                         ret=round(float(r['ret']) * 100, 2)))
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(DATA, 'entries.csv'), index=False, encoding='utf-8-sig')

    print('总入场次数：', len(df))
    print('按触发类型：\n', df['typ'].value_counts().to_string())
    print('按年：\n', pd.to_datetime(df['entry']).dt.year.value_counts().sort_index().to_string())
    print('\n--- 全部入场点 ---')
    print(df.to_string(index=False))


if __name__ == '__main__':
    main()
