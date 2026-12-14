import urllib.request, json, os
import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
os.makedirs(DATA, exist_ok=True)
UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'}

def get_json(u):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30).read().decode('utf-8', 'replace'))

SECS = {
    'csi1000': ('1.000852', 0), 'csi1000_qfq': ('1.000852', 1),
    'etf512100': ('1.512100', 0), 'etf512100_qfq': ('1.512100', 1),
    'csi500': ('1.000905', 0), 'csi300': ('1.000300', 0), 'allA': ('1.000985', 0),
    'shcomp': ('1.000001', 0),
}
for name, (sec, fq) in SECS.items():
    u = (f'https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={sec}'
         f'&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f59&klt=101&fqt={fq}&beg=19900101&end=20500101')
    d = get_json(u); dd = d['data']
    rows = [x.split(',') for x in dd['klines']]
    with open(os.path.join(DATA, f'{name}.csv'), 'w', encoding='utf-8') as f:
        f.write('date,open,close,high,low,volume,amount,pct\n')
        for r in rows:
            f.write(','.join(r[:8]) + '\n')
    print(name, dd.get('name'), len(rows), rows[0][0], '->', rows[-1][0])
