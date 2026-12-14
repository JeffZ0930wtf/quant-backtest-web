"""v2 engine: + MA13 exit, + intraday (from day-high or from position peak) stop, + 14:50 same-day entry."""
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


def run(px, amv, e1=4.0, e2=4.0, e3=4.0, use3=False, x_amv=-2.3, ma=13, use_ma=True,
        intraday=2.3, path='high_first', intraday_ref='day_high', same_day=True,
        same_day_2d=True, cost_bps=2.0, start=None, end=None, reentry_ma=False,
        breakeven=None, dyn_k=0.0, dyn_lo=1.5, dyn_hi=9.0, extra_entry=None,
        x_same_day=False, ent_extra=None, x_extra=None):
    """Long-only all-in state machine.

    Orders derived from the close of t normally fill at the open of t+1.
    same_day: 0AMV close-pct >= e1 (proxy for the 14:50 reading) -> buy at the close of t.
    intraday: stop when price falls `intraday`% below the running day high (day_high)
              or below the highest price since entry (pos_peak).
    """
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
    p3 = (pct + pct.shift(1) + pct.shift(2)).reindex(idx).values
    ent3 = (np.nan_to_num(p3, nan=-99) >= e3) if use3 else np.zeros(n, bool)
    if use3:
        ent3 = ent3 & ~ent1 & ~ent2          # only the incremental signal of the 3-day window

    ex = np.zeros(n, bool)
    if ent_extra is not None:
        ex = ent_extra.reindex(idx).fillna(False).values.astype(bool)
        ex = ex & ~ent1

    # 0AMV crosses back above its MA (used only when reentry_ma=True)
    above = np.nan_to_num(amv_v - ma_v, nan=0.0) > 0
    cross_up = above & np.r_[False, above[:-1]]

    cost = cost_bps / 1e4
    cash, shares, pos = 1.0, 0.0, 0
    nav = np.empty(n); held = np.zeros(n, bool)
    trades = []; cur = None; pending = None; pending_reason = None
    pending_strength = 0.0
    peak = 0.0

    def sig(t):
        """(fired, strength) for the entry rules, priority 1d > 2d > 3d."""
        if ent1[t]:
            return True, p[t]
        if ent2[t]:
            return True, p2[t]
        if ex[t]:
            return True, p[t]
        if ent3[t]:
            return True, p3[t]
        return False, 0.0

    def stop_for(strength):
        if not intraday:
            return 0.0
        sv = intraday + dyn_k * (strength - 4.0) if dyn_k else intraday
        return float(np.clip(sv, dyn_lo, dyn_hi)) / 100.0

    def open_position(t, px_, why, strength, cash0):
        nonlocal cash, shares, pos, cur, peak
        shares = cash0 / px_
        cash = 0.0; pos = 1; peak = px_ / (1 + cost)
        cur = dict(entry_date=idx[t], entry_px=px_, entry_why=why, cash0=cash0,
                   str=strength, stop=stop_for(strength))

    def close_trade(t, px_, why):
        nonlocal cash, shares, pos, cur, peak
        cash = shares * px_
        shares = 0.0; pos = 0
        cur.update(exit_date=idx[t], exit_px=px_, exit_why=why)
        cur['ret'] = cash / cur['cash0'] - 1
        trades.append(cur); cur = None; peak = 0.0

    x_ex = (x_extra.reindex(idx).fillna(False).values.astype(bool)
            if x_extra is not None else np.zeros(len(idx), dtype=bool))

    for t in range(n):
        exited_today = False
        # --- 1. open fills from yesterday's close decision ---
        if pending is not None:
            if pending == 'buy' and pos == 0:
                cash0 = cash
                open_position(t, o[t] * (1 + cost), pending_reason, pending_strength, cash0)
            elif pending == 'sell' and pos == 1:
                close_trade(t, o[t] * (1 - cost), pending_reason)
                exited_today = True
            pending = None; pending_reason = None; pending_strength = 0.0

        # --- 2. intraday stop ---
        if pos == 1 and cur['stop'] > 0:
            s = cur['stop']
            if intraday_ref == 'day_high':
                trig = h[t] * (1 - s)
            else:  # trailing from the highest price since entry
                trig = peak * (1 - s)
            if breakeven == 'intraday':
                trig = max(trig, cur['entry_px'])
            if l[t] <= trig:
                fill = trig if o[t] >= trig else o[t]
                why = 'breakeven' if (breakeven == 'intraday' and trig == cur['entry_px']) else 'intraday'
                close_trade(t, fill * (1 - cost), why)
                exited_today = True
            else:
                peak = max(peak, h[t])

        nav[t] = cash + shares * c[t]
        held[t] = pos == 1

        # --- 3. close-time decisions ---
        if pos == 1:
            if not exited_today:
                if x_same_day and x_amv is not None and (p[t] <= x_amv):
                    close_trade(t, c[t] * (1 - cost), 'amv1450')
                    nav[t] = cash
                    exited_today = True
                elif breakeven == 'eod' and c[t] < cur['entry_px']:
                    pending, pending_reason = 'sell', 'breakeven'
                elif x_amv is not None and (p[t] <= x_amv):
                    pending, pending_reason = 'sell', 'amv-2.3'
                elif x_extra is not None and bool(x_ex[t]):
                    pending, pending_reason = 'sell', 'macd'
                elif use_ma and ma_v[t] == ma_v[t] and amv_v[t] < ma_v[t]:
                    pending, pending_reason = 'sell', 'ma13'
        elif True:
            hit, strength = sig(t)
            can_same = same_day and hit and not exited_today
            if can_same:
                cash0 = cash
                open_position(t, c[t] * (1 + cost), '1450', strength, cash0)
            elif hit:
                pending, pending_reason, pending_strength = 'buy', 'next-open', strength
            elif extra_entry is not None and bool(extra_entry.reindex(idx).fillna(False).values[t]):
                pending, pending_reason, pending_strength = 'buy', 'macd', 4.0
            elif reentry_ma and cross_up[t]:
                pending, pending_reason = 'buy', 'reentry'

    if pos == 1:
        px_ = c[-1] * (1 - cost)
        cur.update(exit_date=idx[-1], exit_px=px_, exit_why='eod')
        cur['ret'] = (shares * px_) / cur['cash0'] - 1
        trades.append(cur)

    return pd.Series(nav, index=idx), pd.Series(held, index=idx), pd.DataFrame(trades)


def show(tag, res, extra=''):
    nav, held, tr = res
    pf = B.perf(nav, held)
    ts = B.trade_stats(tr, nav)
    why = tr['exit_why'].value_counts().to_dict() if len(tr) else {}
    print(f'{tag:28s} tot {pf["total"]*100:7.1f}%  cagr {pf["cagr"]*100:5.2f}%  mdd {pf["mdd"]*100:6.1f}%  '
          f'sharpe {pf["sharpe"]:5.2f}  expo {pf["exposure"]*100:4.0f}%  n {ts.get("n_trades",0):3d}  '
          f'win {ts.get("win",0)*100:4.0f}%  avg {ts.get("avg",0)*100:5.2f}%  {why} {extra}')
    return pf, ts


if __name__ == '__main__':
    amv = B.load_amv()
    px = B.load_px('etf512100_qfq')
    S = '2016-11-04'

    print('--- incremental build-up (ETF 2016-11-04 ~ 2026-11-30, 2bp per side) ---')
    show('V0 baseline', run(px, amv, use_ma=False, intraday=None, same_day=False, start=S))
    show('V1 +MA13 exit', run(px, amv, use_ma=True, intraday=None, same_day=False, start=S))
    show('V2 +day-high stop 2.3%', run(px, amv, use_ma=True, intraday=2.3, same_day=False, start=S))
    show('V2b +pos-peak stop 2.3%', run(px, amv, use_ma=True, intraday=2.3, intraday_ref='pos_peak', same_day=False, start=S))
    show('V3 V1+14:50(1d)', run(px, amv, use_ma=True, intraday=None, same_day=True, same_day_2d=False, start=S))
    show('V4 V1+14:50(1d+2d)', run(px, amv, use_ma=True, intraday=None, same_day=True, same_day_2d=True, start=S))
    show('V5 all-as-asked', run(px, amv, use_ma=True, intraday=2.3, same_day=True, same_day_2d=True, start=S))
    show('V5b all + pos-peak', run(px, amv, use_ma=True, intraday=2.3, intraday_ref='pos_peak', same_day=True, same_day_2d=True, start=S))
