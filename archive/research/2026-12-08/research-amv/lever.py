"""杠杆版：在 V4 的持仓区间内，按 0AMV 的 MACD 信号把仓位放大到 L 倍。

信号与止损时点完全沿用 backtest2（价格触发，与仓位大小无关），
杠杆只改变持仓规模与融资成本，另加 130% 维持担保比例强平压力测试。
"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def macd_events(amv, fast=12, slow=26, sig=9):
    dif = amv.ewm(span=fast, adjust=False).mean() - amv.ewm(span=slow, adjust=False).mean()
    dea = dif.ewm(span=sig, adjust=False).mean()
    up = (dif > dea) & (dif.shift(1) <= dea.shift(1))
    water = (dif > 0) & (dea > 0)
    ph = np.zeros(len(dif), int)
    c, cur = 0, 0
    upv = (dif > 0).values
    for i in range(len(dif)):
        if upv[i]:
            if cur == 0:
                c = 0
            cur = 1
        else:
            cur = 0
        if up.values[i]:
            c += 1
        ph[i] = c if cur else 0
    ph = pd.Series(ph, index=dif.index)
    return up, water, ph


def simulate(px, trades, lev_dates, L, rate, cost_bps=2.0, force=1.3):
    """按 backtest2 的实际成交价重放，只在持仓期内按信号把仓位放大到 L。

    入场/出场用 trades 里记录的真实成交价（含成本），日内止损的成交价不会丢；
    加杠杆在信号次日开盘执行，单独计成本与融资利息。
    """
    idx = px.index
    o = px['open'].values.astype(float); c = px['close'].values.astype(float)
    n = len(idx)
    mask = idx.isin(trades['entry_date']) | idx.isin(trades['exit_date'])
    ent = {pd.Timestamp(r['entry_date']): r['entry_px'] for _, r in trades.iterrows()}
    ext = {pd.Timestamp(r['exit_date']): r['exit_px'] for _, r in trades.iterrows()}
    lev = {}
    for d in lev_dates:
        if d in ent or d in ext:
            continue
        try:
            j = idx.get_loc(d)
        except KeyError:
            continue
        lev[idx[j + 1]] = True
    cost = cost_bps / 1e4
    cash, sh = 1.0, 0.0
    nav = np.empty(n); ex = np.empty(n); ratio = np.full(n, np.inf); blow = 0
    L_cur = 1.0
    for t in range(n):
        d = idx[t]
        if d in ent:                       # 用引擎的真实入场价
            sh = cash / ent[d]; cash = 0.0; L_cur = 1.0
        if lev.get(d) and sh > 0 and L > 1:  # 开盘加杠杆
            E_open = cash + sh * o[t]
            dsh = L * E_open / o[t] - sh
            sh += dsh
            cash -= dsh * o[t] + abs(dsh) * o[t] * cost
            L_cur = L
        if d in ext:                       # 用引擎的真实出场价（含日内止损成交价）
            cash = cash + sh * ext[d]; sh = 0.0; L_cur = 1.0
        debt = max(0.0, -cash)
        cash -= debt * rate / 252.0
        E = cash + sh * c[t]
        nav[t] = E
        ex[t] = (sh * c[t]) / E if E > 1e-12 else 0.0
        if debt > 0:
            ratio[t] = (sh * c[t]) / debt
            if ratio[t] < force:           # 强平：卖到无负债
                blow += 1
                cash += sh * c[t] * (1 - cost); sh = 0.0
                nav[t] = cash
    return pd.Series(nav, index=idx), pd.Series(ex, index=idx), blow, pd.Series(ratio, index=idx)


def main():
    amv = B.load_amv()
    px = B.load_px('etf512100_qfq')
    S = '2016-11-04'
    nav0, held, tr = run(px, amv, use_ma=True, intraday=4.0, intraday_ref='pos_peak',
                         same_day=False, start=S)
    p0 = B.perf(nav0, held)
    print(f'V4 基准(1x): cagr {p0["cagr"]*100:5.2f}%  mdd {p0["mdd"]*100:6.1f}%  sharpe {p0["sharpe"]:5.2f}  '
          f'tot {p0["total"]*100:6.1f}%  n {len(tr)}')

    up12, water12, ph12 = macd_events(amv)
    up8, water8, ph8 = macd_events(amv, 8, 17, 9)
    trig = {
        '二次金叉(12/26/9)': set(up12[up12 & water12 & (ph12 == 2)].index),
        '水上任意金叉': set(up12[up12 & water12].index),
        '二次金叉(8/17/9)': set(up8[up8 & water8 & (ph8 == 2)].index),
    }
    for k, v in trig.items():
        inside = [d for d in v if (tr['entry_date'].min() <= d <= tr['exit_date'].max())]
        print(f'  {k}: 全历史 {len(v)} 次，回测区间内 {len(inside)} 次')

    print('\n--- 杠杆方案对比（杠杆仅在持仓期生效，融资利率 5%）---')
    rows = []
    lev_dates = [set(), set(), set()]
    for name, L in [('1x 基准', 1.0), ('1.5x', 1.5), ('2x', 2.0), ('2.5x', 2.5), ('3x', 3.0)]:
        for tname in ['(无触发)', '二次金叉(12/26/9)', '水上任意金叉', '二次金叉(8/17/9)']:
            ld = trig.get(tname, set())
            nav, ex, blow, ratio = simulate(px, tr, ld, L, 0.05)
            p = B.perf(nav, ex)
            rows.append(dict(lev=L, trig=tname, cagr=p['cagr'] * 100, mdd=p['mdd'] * 100,
                             sharpe=p['sharpe'], calmar=p['calmar'], tot=p['total'] * 100,
                             expo=p['exposure'] * 100, avg_ex=ex.mean() * 100,
                             min_ratio=(ratio.replace(np.inf, np.nan).min()), blow=blow))
    d = pd.DataFrame(rows)
    d['calmar'] = d['cagr'] / d['mdd'].abs()
    print(d.round(2).to_string(index=False))
    d.to_csv(os.path.join(DATA, 'lever.csv'), index=False, encoding='utf-8-sig')

    print('\n--- 融资利率敏感性（2x，无触发=常开杠杆）---')
    for rate in (0.03, 0.05, 0.08, 0.10):
        nav, ex, blow, ratio = simulate(px, tr, set(), 2.0, rate)
        p = B.perf(nav, ex)
        print(f'  利率 {rate*100:4.1f}%: cagr {p["cagr"]*100:5.2f}%  mdd {p["mdd"]*100:6.1f}%  '
              f'sharpe {p["sharpe"]:5.2f}  tot {p["total"]*100:7.1f}%')

    print('\n--- 极端情形：若杠杆 3 倍且遇到 2015 式急跌（压力测试）---')
    for L in (2.0, 2.5, 3.0):
        thresh = 1 - 1.3 * (L - 1) / L
        print(f'  {L}x 的强平线：标的单笔回撤 {thresh*100:5.1f}%（V4 历史最差单笔约 -8%）')


if __name__ == '__main__':
    main()
