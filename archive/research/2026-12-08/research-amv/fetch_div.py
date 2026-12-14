# -*- coding: utf-8 -*-
"""fetch_div.py：拉红利低波相关标的（沿用 fetch_prices 的口径）。"""
import os, json, time, urllib.request

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'}

CAND = [('1.512890', 'etf_divlow'), ('1.515100', 'etf_divlow100'), ('1.510880', 'etf_div'),
        ('2.H30269', 'idx_divlow'), ('1.000922', 'idx_div'), ('1.930955', 'idx_955')]


def get_json(u):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30)
                      .read().decode('utf-8', 'replace'))


for sec, name in CAND:
    ok = False
    for fq in (1, 0):
        u = (f'https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={sec}'
             f'&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f59&klt=101&fqt={fq}'
             f'&beg=19900101&end=20500101')
        try:
            d = get_json(u)['data']
            rows = [x.split(',') for x in d['klines']]
        except Exception as e:
            print(f'{name} ({sec}) fqt={fq} 失败 {type(e).__name__}')
            continue
        if rows:
            print(f'{name} ({sec}) fqt={fq}: {d.get("name")} {len(rows)} 根 {rows[0][0]} ~ {rows[-1][0]}')
            with open(os.path.join(DATA, f'{name}{"_qfq" if fq else ""}.csv'), 'w', encoding='utf-8') as f:
                f.write('date,open,close,high,low,volume,amount,pct\n')
                for r in rows:
                    f.write(','.join(r[:8]) + '\n')
            ok = True
            break
        time.sleep(0.3)
    if not ok:
        print(f'{name} ({sec}) 无数据')
