"""同一 0AMV 信号，换成不同标的，看择时效果是否普适（含长窗口指数版）。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()

CFG = {
    'V0 原始': dict(use_ma=False, intraday=None, same_day=False),
    'V1 +MA13': dict(use_ma=True, intraday=None, same_day=False),
    'V4 峰值4%': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False),
}

ASSETS = [
    ('上证50 ETF', 'etf510050', '2014-10-20'),
    ('沪深300 ETF', 'etf510300', '2014-10-20'),
    ('中证500 ETF', 'etf510500', '2014-10-20'),
    ('中证2000指数', 'idx2000', '2014-10-20'),
    ('中证1000 ETF', 'etf512100_qfq', '2016-11-04'),
    ('中证2000 ETF', 'etf563300', '2023-09-14'),
]

rows = []
for name, key, start in ASSETS:
    px = B.load_px(key).loc[start:]
    bh = px['close']
    yrs = (bh.index[-1] - bh.index[0]).days / 365.25
    bhr = bh.iloc[-1] / bh.iloc[0] - 1
    bh_cagr = (1 + bhr) ** (1 / yrs) - 1
    bh_mdd = (bh / bh.cummax() - 1).min()
    r = bh.pct_change().dropna()
    bh_sharpe = r.mean() / r.std() * np.sqrt(252) if r.std() > 0 else np.nan
    rows.append(dict(asset=name, cfg='买入持有', start=start, yrs=yrs, cagr=bh_cagr * 100,
                     mdd=bh_mdd * 100, sharpe=bh_sharpe, n=0, expo=100.0, total=bhr * 100))
    for cn, kw in CFG.items():
        nav, held, tr = run(px, amv, start=start, **kw)
        pf = B.perf(nav, held)
        rows.append(dict(asset=name, cfg=cn, start=start, yrs=yrs, cagr=pf['cagr'] * 100,
                         mdd=pf['mdd'] * 100, sharpe=pf['sharpe'], n=len(tr),
                         expo=pf['exposure'] * 100, total=pf['total'] * 100))
df = pd.DataFrame(rows)
df.to_csv(os.path.join(DATA, 'multi_etf.csv'), index=False, encoding='utf-8-sig')

for name, key, start in ASSETS:
    s = df[df['asset'] == name]
    print(f'\n=== {name}  {start} ~ 2026-11-30  ({s["yrs"].iloc[0]:.1f}年) ===')
    for _, r in s.iterrows():
        ex = '' if r['cfg'] == '买入持有' else f"  超额 {r['cagr']-s[s['cfg']=='买入持有']['cagr'].iloc[0]:+5.1f}pp"
        print(f"  {r['cfg']:<8s} 年化 {r['cagr']:6.2f}%  总收益 {r['total']:+7.1f}%  回撤 {r['mdd']:6.1f}%  "
              f"Sharpe {r['sharpe']:5.2f}  持仓 {r['expo']:3.0f}%  笔数 {int(r['n']):3d}{ex}")

print('\n=== 超额的「市值阶梯」：V4 年化 - 买入持有年化 ===')
for name, key, start in ASSETS:
    s = df[df['asset'] == name]
    bh = s[s['cfg'] == '买入持有']['cagr'].iloc[0]
    for cn in ['V0 原始', 'V1 +MA13', 'V4 峰值4%']:
        pass
    v0 = s[s['cfg'] == 'V0 原始']['cagr'].iloc[0]
    v1 = s[s['cfg'] == 'V1 +MA13']['cagr'].iloc[0]
    v4 = s[s['cfg'] == 'V4 峰值4%']['cagr'].iloc[0]
    print(f'{name:<12s} 基准 {bh:5.2f}%  V0 {v0-bh:+6.1f}pp  V1 {v1-bh:+6.1f}pp  V4 {v4-bh:+6.1f}pp')
