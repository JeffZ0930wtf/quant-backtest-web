"""Backtest: 0AMV +4% entry / -2.3% exit on CSI1000 ETF (512100) / CSI1000 index."""
import json, os, sys
import numpy as np
import pandas as pd

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)


def load_amv():
    cal = json.load(open(os.path.join(DATA, 'calendar.json')))
    amv = np.load(os.path.join(DATA, 'amv_partial.npy'))
    s = pd.Series(amv, index=pd.to_datetime(cal))
    s = s[s > 0]
    return s


def load_px(name):
    df = pd.read_csv(os.path.join(DATA, f'{name}.csv'), parse_dates=['date'])
    for c in ['open', 'close', 'high', 'low', 'volume', 'amount', 'pct']:
        df[c] = pd.to_numeric(df[c], errors='coerce')
    return df.set_index('date').sort_index()


def signals(amv, thr_in=4.0, thr_out=-2.3, window=2):
    pct = amv.pct_change() * 100.0
    if window == 2:
        roll = pct + pct.shift(1)
    else:
        roll = pct.rolling(window).sum()
    entry = (pct >= thr_in) | (roll >= thr_in)
    exit_ = pct <= thr_out
    return pct, entry.fillna(False), exit_.fillna(False)


def backtest(px, entry, exit_, cost_bps=2.0, start=None, end=None, delay=1):
    """Signal at close of t -> trade at open of t+delay. Long-only, all-in."""
    df = px.copy()
    if start:
        df = df[df.index >= pd.Timestamp(start)]
    if end:
        df = df[df.index <= pd.Timestamp(end)]
    idx = df.index
    e = entry.reindex(idx).fillna(False).values
    x = exit_.reindex(idx).fillna(False).values
    o = df['open'].values
    c = df['close'].values
    n = len(idx)

    # state machine: signal at close of t -> order at open of t+delay
    pos = 0
    cash = 1.0
    shares = 0.0
    nav = np.empty(n)
    held = np.zeros(n, bool)
    trades = []
    entry_info = None
    cost = cost_bps / 1e4
    sig_t = -10
    for t in range(n):
        # execute pending order from signal at t-delay
        if t - delay >= 0:
            s = t - delay
            if pos == 0 and e[s]:
                cash0 = cash
                shares = cash * (1 - cost) / o[t]
                cash = 0.0
                pos = 1
                entry_info = {'entry_date': idx[t], 'entry_px': o[t], 'signal_date': idx[s],
                              'cash0': cash0}
            elif pos == 1 and x[s]:
                cash = shares * o[t] * (1 - cost)
                shares = 0.0
                pos = 0
                entry_info['exit_date'] = idx[t]
                entry_info['exit_px'] = o[t]
                entry_info['ret'] = cash / entry_info['cash0'] - 1
                trades.append(entry_info)
                entry_info = None
        nav[t] = cash + shares * c[t]
        held[t] = pos == 1
    # close out at last close for reporting
    if pos == 1 and entry_info is not None:
        entry_info['exit_date'] = idx[-1]
        entry_info['exit_px'] = c[-1]
        entry_info['ret'] = (shares * c[-1] * (1 - cost)) / entry_info['cash0'] - 1
        entry_info['open_at_end'] = True
        trades.append(entry_info)
    return pd.Series(nav, index=idx), pd.Series(held, index=idx), pd.DataFrame(trades)


def perf(nav, held=None, ann=252):
    r = nav.pct_change().dropna()
    n = len(nav)
    yrs = n / ann
    total = nav.iloc[-1] / nav.iloc[0] - 1
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1
    dd = nav / nav.cummax() - 1
    mdd = dd.min()
    sharpe = r.mean() / r.std() * np.sqrt(ann) if r.std() > 0 else np.nan
    sortino = r.mean() / r[r < 0].std() * np.sqrt(ann) if (r < 0).any() else np.nan
    calmar = cagr / abs(mdd) if mdd < 0 else np.nan
    out = dict(total=total, cagr=cagr, mdd=mdd, sharpe=sharpe, sortino=sortino, calmar=calmar,
               vol=r.std() * np.sqrt(ann), days=n, years=yrs)
    if held is not None:
        out['exposure'] = held.mean()
    return out


def trade_stats(tr, nav):
    if len(tr) == 0:
        return {}
    tr = tr.copy()
    if 'ret' not in tr.columns:
        tr['ret'] = tr['exit_px'] / tr['entry_px'] - 1
    tr['days'] = (pd.to_datetime(tr['exit_date']) - pd.to_datetime(tr['entry_date'])).dt.days
    return dict(n_trades=len(tr), win=float((tr['ret'] > 0).mean()), avg=float(tr['ret'].mean()),
                med=float(tr['ret'].median()), best=float(tr['ret'].max()), worst=float(tr['ret'].min()),
                avg_days=float(tr['days'].mean()), total_days=int(tr['days'].sum()),
                sum_ret=float((1 + tr['ret']).prod() - 1))


def fmt(d):
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()}


if __name__ == '__main__':
    amv = load_amv()
    pct, entry, exit_ = signals(amv)
    print('0AMV range', amv.index[0].date(), amv.index[-1].date(), 'n', len(amv))
    print('entry days', int(entry.sum()), 'exit days', int(exit_.sum()))
    print('entry years', entry[entry].index.year.value_counts().sort_index().to_dict())

    res = {}
    for tag, px_name, start in [
        ('idx_2014', 'csi1000', '2014-10-20'),
        ('etf_2016', 'etf512100_qfq', '2016-11-04'),
    ]:
        px = load_px(px_name)
        nav, held, tr = backtest(px, entry, exit_, start=start)
        p = perf(nav, held)
        ts = trade_stats(tr, nav)
        bh = px['close'][px.index >= pd.Timestamp(start)]
        bh_nav = bh / bh.iloc[0]
        pb = perf(bh_nav)
        res[tag] = dict(strat=fmt(p), bh=fmt(pb), trades=fmt(ts))
        print('\n==', tag, '==')
        print(' strat', fmt(p))
        print(' bh   ', fmt(pb))
        print(' trades', fmt(ts))
        nav.to_csv(os.path.join(DATA, f'nav_{tag}.csv'))
        tr.to_csv(os.path.join(DATA, f'trades_{tag}.csv'), index=False, encoding='utf-8-sig')
    json.dump(res, open(os.path.join(DATA, 'results_baseline.json'), 'w'), ensure_ascii=False, indent=1, default=str)
