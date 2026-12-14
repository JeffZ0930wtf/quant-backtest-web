"""杠杆方案：常开杠杆 vs MACD 信号加杠杆，含入场分支与融资成本。"""
import os
import numpy as np, pandas as pd
import backtest as B
from backtest2 import run
from lever import macd_events

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def simulate(px, trades, lev_dates, L, rate, mode='signal', cost_bps=2.0, force=1.3):
    """mode='signal'：持仓中遇信号，次日开盘把仓位放大到 L。
    mode='always'：入场时就按 L 倍买入（融资买入后不再调仓，杠杆随价格漂移）。
    """
    idx = px.index
    o = px['open'].values.astype(float); c = px['close'].values.astype(float)
    n = len(idx)
    ent = {pd.Timestamp(r['entry_date']): r['entry_px'] for _, r in trades.iterrows()}
    ext = {pd.Timestamp(r['exit_date']): r['exit_px'] for _, r in trades.iterrows()}
    lev = {}
    if mode == 'signal':
        for d in lev_dates:
            if d in ent or d in ext:
                continue
            try:
                j = idx.get_loc(d)
            except KeyError:
                continue
            if j + 1 < n:
                lev[idx[j + 1]] = True
    cost = cost_bps / 1e4
    cash, sh = 1.0, 0.0
    nav = np.empty(n); ex = np.empty(n); ratio = np.full(n, np.inf); blow = 0
    for t in range(n):
        d = idx[t]
        if d in ent:
            p0 = ent[d]
            sh = cash / p0; cash = 0.0
            if mode == 'always' and L > 1:
                extra = (L - 1) * sh
                sh += extra
                cash -= extra * p0 * (1 + cost)
        if mode == 'signal' and lev.get(d) and sh > 0 and L > 1:
            E_open = cash + sh * o[t]
            dsh = L * E_open / o[t] - sh
            sh += dsh
            cash -= dsh * o[t] + abs(dsh) * o[t] * cost
        if d in ext:
            cash = cash + sh * ext[d]; sh = 0.0
        debt = max(0.0, -cash)
        cash -= debt * rate / 252.0
        E = cash + sh * c[t]
        nav[t] = E
        ex[t] = (sh * c[t]) / E if E > 1e-12 else 0.0
        if debt > 0:
            ratio[t] = (sh * c[t]) / debt
            if ratio[t] < force:
                blow += 1
                cash += sh * c[t] * (1 - cost); sh = 0.0
                nav[t] = cash
    return pd.Series(nav, index=idx), pd.Series(ex, index=idx), blow, pd.Series(ratio, index=idx)


def line(tag, nav, ex, blow=0):
    p = B.perf(nav, ex)
    cal = p['cagr'] / abs(p['mdd']) if p['mdd'] else np.nan
    print(f'{tag:34s} tot {p["total"]*100:8.1f}%  cagr {p["cagr"]*100:6.2f}%  mdd {p["mdd"]*100:7.1f}%  '
          f'sharpe {p["sharpe"]:5.2f}  calmar {cal:5.2f}  强平 {blow}')
    return dict(tag=tag, cagr=p['cagr'] * 100, mdd=p['mdd'] * 100, sharpe=p['sharpe'],
                calmar=cal, tot=p['total'] * 100, blow=blow)


def main():
    amv = B.load_amv()
    px = B.load_px('etf512100_qfq')
    S = '2016-11-04'
    up, water, ph = macd_events(amv)
    g2 = up & water & (ph == 2)
    gany = up & water
    print('MACD 信号：水上二次金叉 %d 次（回测期内 %d），水上任意金叉 %d 次（回测期内 %d）'
          % (int(g2.sum()), int(g2[g2.index >= pd.Timestamp(S)].sum()), int(gany.sum()),
             int(gany[gany.index >= pd.Timestamp(S)].sum())))

    base_kw = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start=S)
    rows = []
    print('\n--- A. 信号本身能否当入场信号（空仓时）---')
    for tag, sig in [('V4 基准（无 MACD 入场）', None), ('+ 二次金叉入场', g2), ('+ 水上任意金叉入场', gany)]:
        kw = dict(base_kw)
        if sig is not None:
            kw['extra_entry'] = sig
        nav, held, tr = run(px, amv, **kw)
        rows.append(line(tag, nav, held))
        if sig is not None:
            print(f'    ↑ 该版本共 {len(tr)} 笔，其中 MACD 入场 '
                  f'{int((tr["entry_why"] == "macd").sum())} 笔')
    nav_base, held_base, tr_base = run(px, amv, **base_kw)

    print('\n--- B. 常开杠杆（入场即融资买入，持有期内不调仓，利率 5%）---')
    for L in (1.5, 2.0, 2.5, 3.0):
        nav, ex, blow, ratio = simulate(px, tr_base, set(), L, 0.05, mode='always')
        rows.append(line(f'常开 {L}x', nav, ex, blow))

    print('\n--- C. 信号加杠杆（持仓中遇信号才放大，利率 5%）---')
    for L in (1.5, 2.0, 2.5, 3.0):
        for nm, s in [('水上任意金叉', gany), ('二次金叉', g2)]:
            nav, ex, blow, ratio = simulate(px, tr_base, set(s[s].index), L, 0.05, mode='signal')
            rows.append(line(f'{nm} {L}x', nav, ex, blow))

    print('\n--- D. 融资利率敏感性（常开 2x）---')
    for rate in (0.03, 0.05, 0.08, 0.10):
        nav, ex, blow, ratio = simulate(px, tr_base, set(), 2.0, rate, mode='always')
        line(f'常开 2x 利率 {rate*100:.0f}%', nav, ex, blow)

    pd.DataFrame(rows).to_csv(os.path.join(DATA, 'lever2.csv'), index=False, encoding='utf-8-sig')

    print('\n--- E. 强平线压力测试（130% 维持担保比例）---')
    for L in (1.5, 2.0, 2.5, 3.0):
        th = 1 - 1.3 * (L - 1) / L
        nav, ex, blow, ratio = simulate(px, tr_base, set(), L, 0.05, mode='always')
        print(f'  {L}x: 强平线=标的单笔回撤 {th*100:5.1f}%，回测内最低担保比例 '
              f'{ratio.replace(np.inf, np.nan).min():5.2f}，触发强平 {blow} 次')

    print('\n--- F. 若 2018 年那种行情下满仓 2 倍（压力：-18.5% 回撤变多少）---')
    for L in (1.0, 2.0, 3.0):
        nav, ex, blow, ratio = simulate(px, tr_base, set(), L, 0.05, mode='always')
        seg = nav.loc['2016-11-22':'2018-10-29']
        dd = (seg / seg.cummax() - 1).min() * 100
        print(f'  {L}x: 同一段行情回撤 {dd:6.1f}%')


if __name__ == '__main__':
    main()
