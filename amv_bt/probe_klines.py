import urllib.request, json
def get(u):
    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'})
    return json.loads(urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace'))

# stock kline sample: 600519
u = ('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.600519'
     '&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61'
     '&klt=101&fqt=0&beg=20140101&end=20500101')
d = get(u)
k = d['data']['klines']
print('600519 rows', len(k), 'first', k[0], 'last', k[-1])

# ETF 512100
for sec in ['1.512100', '0.159845', '1.000852', '1.000905']:
    u = ('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=' + sec +
         '&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f61&klt=101&fqt=0&beg=19900101&end=20500101')
    try:
        d = get(u)
        dd = d.get('data')
        if not dd:
            print(sec, 'EMPTY', d)
            continue
        k = dd['klines']
        print(sec, dd.get('name'), 'rows', len(k), 'first', k[0], 'last', k[-1])
    except Exception as e:
        print(sec, 'ERR', repr(e))
