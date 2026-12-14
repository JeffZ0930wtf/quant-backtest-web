"""Build 0AMV (指南针活跃市值/活筹指数) replica from per-stock eastmoney klines.

Formula (per WdBlink/compass-0amv-imitate, validated to ~0.01pp daily MAE on 64d):
    q_i,t = turnover_i,t / 100                     (换手率, clipped to [0,1])
    f_i,t = q_i,t + (12/13) * (1 - q_i,t) * f_i,t-1  (活筹占流通股本比例)
    float_i,t = vol_shares_i,t / q_i,t             (由成交量和换手率反推流通股本)
    V_i,t = close_i,t * float_i,t * f_i,t
    0AMV_t = sum_i V_i,t   (停牌/无报价沿用上一笔 V)
Only close / volume / turnover are needed, so unadjusted (fqt=0) klines suffice.
"""
import json, os, sys, time, threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
os.makedirs(DATA, exist_ok=True)
LAMBDA = 12.0 / 13.0
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Referer': 'https://quote.eastmoney.com/'}

_lock = threading.Lock()


def get_json(url, tries=4):
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return json.loads(urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace'))
        except Exception as e:
            last = e
            time.sleep(0.6 + k * 1.2)
    raise last


def kline(code, mkt, beg='20140401'):
    secid = f'{1 if mkt == 1 else 0}.{code}'
    url = ('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=' + secid +
           '&fields1=f1&fields2=f51,f53,f56,f61&klt=101&fqt=0&beg=' + beg + '&end=20500101')
    d = get_json(url)
    dd = d.get('data')
    if not dd or not dd.get('klines'):
        return None
    rows = []
    for line in dd['klines']:
        p = line.split(',')
        if len(p) < 4:
            continue
        rows.append(p[:4])
    return rows


def stock_v(rows, cal_index, n):
    """Return V array on global calendar for one stock."""
    dates, close, vol, turn = [], [], [], []
    for d, c, v, t in rows:
        try:
            cv, vv, tv = float(c), float(v), float(t)
        except ValueError:
            continue
        if cv <= 0 or vv <= 0:
            continue
        dates.append(d); close.append(cv); vol.append(vv * 100.0); turn.append(tv)
    if not dates:
        return None
    close = np.asarray(close); vol = np.asarray(vol); turn = np.asarray(turn)
    q = np.clip(turn / 100.0, 0.0, 1.0)
    with np.errstate(divide='ignore', invalid='ignore'):
        flt = np.where(q > 1e-8, vol / q, np.nan)
    # forward fill float shares where turnover is missing
    last = np.nan
    for i in range(len(flt)):
        if np.isnan(flt[i]):
            flt[i] = last
        else:
            last = flt[i]
    if np.isnan(flt[0]):
        first_ok = np.argmax(~np.isnan(flt))
        if np.isnan(flt[first_ok]):
            return None
        flt[:first_ok + 1] = flt[first_ok]
    f = np.empty(len(q))
    f[0] = q[0]
    for i in range(1, len(q)):
        f[i] = q[i] + LAMBDA * (1.0 - q[i]) * f[i - 1]
    V = close * flt * f
    idx = np.array([cal_index.get(d, -1) for d in dates])
    ok = idx >= 0
    if not ok.any():
        return None
    idx = idx[ok]; V = V[ok]
    out = np.zeros(n)
    out[idx] = V
    # carry forward between first and last observation
    start, end = idx[0], idx[-1]
    # build ffill on the window
    seg = out[start:end + 1]
    lastv = 0.0
    for i in range(len(seg)):
        if seg[i] > 0:
            lastv = seg[i]
        elif lastv > 0 and idx_has(seg, i):
            seg[i] = lastv
    out[start:end + 1] = seg
    return out


def idx_has(seg, i):
    # helper placeholder (kept simple: always carry)
    return True


def main():
    codes = json.load(open(paths.artifact_path('codes.json'), encoding='utf-8'))
    # calendar from CSI1000 index (covers all SSE/SZSE trading days)
    cal_path = os.path.join(DATA, 'calendar.json')
    if os.path.exists(cal_path):
        cal = json.load(open(cal_path))
    else:
        d = get_json('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.000852'
                     '&fields1=f1&fields2=f51&klt=101&fqt=0&beg=20140401&end=20500101')
        cal = [x.split(',')[0] for x in d['data']['klines']]
        json.dump(cal, open(cal_path, 'w'))
    cal_index = {d: i for i, d in enumerate(cal)}
    n = len(cal)
    print('calendar', cal[0], '->', cal[-1], n, flush=True)

    state_path = os.path.join(DATA, 'state.json')
    part_path = os.path.join(DATA, 'amv_partial.npy')
    if os.path.exists(state_path):
        st = json.load(open(state_path))
        done = set(st['done'])
        amv = np.load(part_path)
        print('resume, done', len(done), flush=True)
    else:
        done, amv = set(), np.zeros(n)
    todo = [c for c in codes if c['code'] not in done]
    print('todo', len(todo), flush=True)

    cnt = 0
    t0 = time.time()
    lock2 = threading.Lock()

    def work(c):
        try:
            rows = kline(c['code'], c['mkt'])
            if not rows:
                return c['code'], None, 'empty'
            return c['code'], stock_v(rows, cal_index, n), None
        except Exception as e:
            return c['code'], None, repr(e)

    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(work, c): c for c in todo}
        for fu in as_completed(futs):
            code, v, err = fu.result()
            with lock2:
                cnt += 1
                if v is not None:
                    amv += v
                    done.add(code)
                else:
                    done.add(code)  # don't retry empties
                if cnt % 300 == 0:
                    np.save(part_path, amv)
                    json.dump({'done': sorted(done)}, open(state_path, 'w'))
                    el = time.time() - t0
                    print(f'{cnt}/{len(todo)} elapsed {el:.0f}s eta {el/cnt*(len(todo)-cnt):.0f}s', flush=True)
    np.save(part_path, amv)
    json.dump({'done': sorted(done)}, open(state_path, 'w'))
    print('done', len(done), 'total', n, 'elapsed', round(time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
