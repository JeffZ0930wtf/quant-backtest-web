# -*- coding: utf-8 -*-
"""ts_amv.py：用 tushare daily_basic 重建 0AMV（含退市股，消除生存偏差）。

公式与 build_amv.py 一致：
  q = turnover_rate/100 (clip 0~1)
  f_t = q_t + (12/13)(1-q_t) f_{t-1}
  V_t = close_t * float_share_t(万股→股) * f_t
  0AMV_t = Σ V_t（停牌沿用上一笔 V）
差别：float_share 直接用官方值，不再用 volume/turnover 反推；且退市股在其存续期内计入。
"""
import json, os, time
import numpy as np
import pandas as pd
from ts_api import frame

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
PROG = os.path.join(DATA, 'amv_ts_progress.csv')
STATE = os.path.join(DATA, 'amv_ts_state.pkl')

K = 12.0 / 13.0
START, END = '20140401', '20261130'


def calendar():
    d = frame('trade_cal', {'exchange': 'SSE', 'start_date': START, 'end_date': END})
    d = d[d['is_open'] == 1]['cal_date'].astype(str).sort_values()
    return [f'{x[:4]}-{x[4:6]}-{x[6:]}' for x in d]


def main():
    days = calendar()
    done = {}
    if os.path.exists(PROG):
        old = pd.read_csv(PROG)
        done = dict(zip(old['date'], old['amv']))
    f_state = {}
    v_state = {}
    if os.path.exists(STATE):
        st = pd.read_pickle(STATE)
        f_state, v_state = st['f'], st['v']
    print(f'日历 {len(days)} 天，已完成 {len(done)} 天', flush=True)

    for i, d in enumerate(days):
        if d in done:
            continue
        td = d.replace('-', '')
        for attempt in range(6):
            try:
                df = frame('daily_basic', {'trade_date': td})
                break
            except Exception as e:
                msg = str(e)
                wait = 25 if ('每分钟' in msg or '频率' in msg or 'limit' in msg.lower()) else 3
                time.sleep(wait)
                df = None
        if df is None or not len(df):
            print('skip', d, flush=True)
            continue
        df = df.dropna(subset=['turnover_rate', 'float_share', 'close'])
        df = df[(df['float_share'].astype(float) > 0) & (df['close'].astype(float) > 0)]
        if not len(df):
            print('empty', d, flush=True)
            continue
        q = (df['turnover_rate'].astype(float) / 100.0).clip(0, 1)
        f = q + K * (1 - q) * df['ts_code'].map(f_state).fillna(0.0)
        fs = df['float_share'].astype(float) * 1e4
        v = df['close'].astype(float) * fs * f
        for code, fv, vv in zip(df['ts_code'], f, v):
            if np.isfinite(fv) and np.isfinite(vv):
                f_state[code] = float(fv)
                v_state[code] = float(vv)
        total = float(np.nansum([x for x in v_state.values() if np.isfinite(x)]))
        done[d] = total
        if i % 100 == 0 or i == len(days) - 1:
            pd.DataFrame({'date': list(done), 'amv': list(done.values())}).sort_values('date').to_csv(
                PROG, index=False)
            pd.to_pickle({'f': f_state, 'v': v_state}, STATE)
            print(f'  {d} 第{i}天 股票数 {len(df)} 0AMV {total/1e12:.3f} 万亿', flush=True)

    pd.DataFrame({'date': list(done), 'amv': list(done.values())}).sort_values('date').to_csv(PROG, index=False)
    pd.to_pickle({'f': f_state, 'v': v_state}, STATE)
    s = pd.DataFrame({'date': list(done), 'amv': list(done.values())}).sort_values('date')
    s.to_csv(os.path.join(DATA, 'amv_ts.csv'), index=False)
    print('完成', len(s), '天', s['date'].iloc[0], '~', s['date'].iloc[-1], flush=True)


if __name__ == '__main__':
    main()
