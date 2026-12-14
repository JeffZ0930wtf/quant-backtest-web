# -*- coding: utf-8 -*-
"""backtest3.py：支持分仓（1.0 → 0.75 → 1.0）的引擎。

新增规则（相对 V4）：
  1. 入场/加仓后的第 1 个交易日收盘，若 0AMV 当日 < 0，则减仓 1/4（reduce_mode='by_quarter'）
     或减到 1/4（'to_quarter'）；
  2. 持仓未满时，再出现入场信号 → 补回满仓；
  3. 其余出场（峰值回撤 / 破 MA13 / 0AMV -2.3%）一律清仓，不分仓。
所有价格参数都是「未计成本的原始价」，成本在函数内部加。
"""
import os
import numpy as np, pandas as pd
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def prep(amv, ma=13):
    pct = amv.pct_change() * 100.0
    two = pct + pct.shift(1)
    return pct, two, amv.rolling(ma).mean()


def run(px, amv, e1=4.0, e2=4.0, ent_extra=None, x_amv=-2.3, ma=13, use_ma=True,
        intraday=4.0, intraday_ref='pos_peak', same_day=True, x_same_day=True,
        cost_bps=2.0, start=None, end=None,
        check_pos=1, check_window=1, check_exec='next_open', check_mode='once', reduce_mode='by_quarter',
        reduce_frac=0.25):
    df = px
    if start:
        df = df[df.index >= pd.Timestamp(start)]
    if end:
        df = df[df.index <= pd.Timestamp(end)]
    idx = df.index
    o = df['open'].values.astype(float); h = df['high'].values.astype(float)
    l = df['low'].values.astype(float); c = df['close'].values.astype(float)
    n = len(idx)

    pct, two, m13 = prep(amv, ma)
    p = pct.reindex(idx).values
    p2 = two.reindex(idx).values
    ma_v = m13.reindex(idx).values
    amv_v = amv.reindex(idx).values

    ent1 = np.nan_to_num(p, nan=-99) >= e1
    ent2 = np.nan_to_num(p2, nan=-99) >= e2
    exx = np.zeros(n, bool)
    if ent_extra is not None:
        exx = ent_extra.reindex(idx).fillna(False).values.astype(bool) & ~ent1

    cost = cost_bps / 1e4
    cash, shares = 1.0, 0.0
    nav = np.empty(n); wgt = np.zeros(n)
    trades = []; cur = None; pending = None
    peak = 0.0
    check_from, check_due = 10**9, -1

    def sig(t):
        if ent1[t]:
            return True, p[t]
        if ent2[t]:
            return True, p2[t]
        if exx[t]:
            return True, p[t]
        return False, 0.0

    def value(px_):
        return cash + shares * px_

    def buy_to_full(t, px_):
        nonlocal cash, shares, cur, peak, check_from, check_due
        if shares == 0:
            cur = dict(entry_date=idx[t], entry_px=px_, cash0=cash, cut=0, adds=0)
            peak = px_
        total = cash + shares * px_
        tgt = total / (px_ * (1 + cost))
        d_sh = tgt - shares
        if d_sh > 1e-12:
            cash -= d_sh * px_ * (1 + cost)
            shares = tgt
        check_from = t + 1 if check_pos else 10**9
        check_due = t + max(check_pos, check_window) if check_pos else -1

    def sell_frac(t, px_, f):
        nonlocal cash, shares, cur
        f = min(max(f, 0.0), 1.0)
        cash += shares * f * px_ * (1 - cost)
        shares *= (1 - f)
        if cur is not None:
            cur['cut'] = cur.get('cut', 0) + 1
        if shares < 1e-12:
            shares = 0.0

    def close_all(t, px_, why):
        nonlocal cash, shares, cur, peak, check_from, check_due
        cash += shares * px_ * (1 - cost)
        shares = 0.0; peak = 0.0; check_from = 10**9; check_due = -1
        if cur is not None:
            cur.update(exit_date=idx[t], exit_px=px_, exit_why=why)
            cur['ret'] = cash / cur['cash0'] - 1
            trades.append(cur); cur = None

    for t in range(n):
        exited_today = False
        if pending is not None:
            act = pending['act']
            if act == 'buy':
                buy_to_full(t, o[t])
            elif act == 'sell_all':
                close_all(t, o[t], pending['why'])
                exited_today = True
            elif act == 'sell_frac':
                sell_frac(t, o[t], pending['f'])
            pending = None

        if shares > 0 and intraday and intraday > 0:
            s = intraday / 100.0
            trig = h[t] * (1 - s) if intraday_ref == 'day_high' else peak * (1 - s)
            if l[t] <= trig:
                fill = trig if o[t] >= trig else o[t]
                close_all(t, fill, 'intraday')
                exited_today = True
            else:
                peak = max(peak, h[t])

        nav[t] = value(c[t])
        wgt[t] = (shares * c[t]) / nav[t] if nav[t] > 0 else 0.0

        # ---- 收盘决策 ----
        if shares > 0:
            if not exited_today:
                if x_same_day and x_amv is not None and (p[t] <= x_amv):
                    close_all(t, c[t], 'amv1450')
                    nav[t] = value(c[t]); wgt[t] = 0.0
                    exited_today = True
                elif x_amv is not None and (p[t] <= x_amv):
                    pending = dict(act='sell_all', why='amv-2.3')
                elif use_ma and ma_v[t] == ma_v[t] and amv_v[t] < ma_v[t]:
                    pending = dict(act='sell_all', why='ma13')

            if not exited_today and shares > 0 and pending is None and check_pos:
                due = (check_from <= t <= check_due) if check_mode == 'once' else True
                if due and p[t] == p[t] and p[t] < 0:
                    f = reduce_frac if reduce_mode == 'by_quarter' else (1 - reduce_frac)
                    if check_exec == 'same_close':
                        sell_frac(t, c[t], f)
                        nav[t] = value(c[t])
                        wgt[t] = (shares * c[t]) / nav[t] if nav[t] > 0 else 0.0
                        check_from, check_due = 10**9, -1
                    else:
                        pending = dict(act='sell_frac', f=f)
                        check_from, check_due = 10**9, -1

            # 补回满仓
            if not exited_today and shares > 0 and pending is None and wgt[t] < 0.99:
                hit, _ = sig(t)
                if hit:
                    if same_day:
                        buy_to_full(t, c[t])
                        wgt[t] = 1.0
                    else:
                        pending = dict(act='buy')
        else:
            hit, _ = sig(t)
            if hit:
                if same_day and not exited_today:
                    buy_to_full(t, c[t])
                    wgt[t] = 1.0
                else:
                    pending = dict(act='buy')

    if shares > 0:
        cash += shares * c[-1] * (1 - cost)
        shares = 0.0
        if cur is not None:
            cur.update(exit_date=idx[-1], exit_px=c[-1], exit_why='eod')
            cur['ret'] = cash / cur['cash0'] - 1
            trades.append(cur)

    tr = pd.DataFrame(trades) if trades else pd.DataFrame(columns=['ret', 'exit_why'])
    return nav, wgt, tr
