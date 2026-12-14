import urllib.request, json, os
import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
os.makedirs(DATA, exist_ok=True)
UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'}

def get_json(u):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30).read().decode('utf-8', 'replace'))

SECS = {
    'etf510300': ('1.510300', 1), 'idx300': ('1.000300', 0),
    'etf510050': ('1.510050', 1), 'idx50': ('1.000016', 0),
    'etf510500': ('1.510500', 1), 'idx500': ('1.000905', 0),
    'etf563300': ('1.563300', 1), 'etf159531': ('0.159531', 1), 'idx2000': ('1.932000', 0),
    'etf159915': ('0.159915', 1), 'idxcyb': ('0.399006', 0),
}
for name, (sec, fq) in SECS.items():
    u = (f'https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={sec}'
         f'&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f59&klt=101&fqt={fq}&beg=19900101&end=20500101')
    try:
        d = get_json(u); dd = d['data']
        rows = [x.split(',') for x in dd['klines']]
        with open(os.path.join(DATA, f'{name}.csv'), 'w', encoding='utf-8') as f:
            f.write('date,open,close,high,low,volume,amount,pct\n')
            for r in rows:
                f.write(','.join(r[:8]) + '\n')
        print(name, dd.get('name'), len(rows), rows[0][0], '->', rows[-1][0])
    except Exception as e:
        print(name, 'FAIL', e)
