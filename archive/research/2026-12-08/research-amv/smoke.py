import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _research_paths as paths
import build_amv as B
import numpy as np

codes = json.load(open(paths.artifact_path('codes.json'), encoding='utf-8'))[:20]
d = B.get_json('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.000852'
               '&fields1=f1&fields2=f51&klt=101&fqt=0&beg=20140401&end=20500101')
cal = [x.split(',')[0] for x in d['data']['klines']]
ci = {x: i for i, x in enumerate(cal)}
t0 = time.time()
amv = np.zeros(len(cal))
ok = 0
for c in codes:
    rows = B.kline(c['code'], c['mkt'])
    if not rows:
        print('empty', c['code']); continue
    v = B.stock_v(rows, ci, len(cal))
    if v is not None:
        amv += v; ok += 1
print('stocks ok', ok, 'elapsed', round(time.time() - t0, 2))
nz = np.nonzero(amv)[0]
print('first nz', cal[nz[0]], 'last', cal[nz[-1]], 'level last', amv[-1])
pct = np.diff(np.log(amv[nz[0]:])) * 100
print('recent pct', np.round(pct[-10:], 2))
print('rows per stock', [len(B.kline(c['code'], c['mkt'])) for c in codes[:3]])
