# -*- coding: utf-8 -*-
"""fetch_div3.py：中证红利低波动全收益指数（H20269）+ 价格指数（H30269）。"""
import os, json, urllib.request, time

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://www.csindex.com.cn/'}

for code, name in [('H20269', 'divlow_tr'), ('H30269', 'divlow_px')]:
    u = (f'https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode={code}'
         f'&startDate=20140101&endDate=20261231')
    for attempt in range(3):
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40).read().decode('utf-8', 'replace')
            d = json.loads(r).get('data') or []
            break
        except Exception as e:
            print(name, 'retry', type(e).__name__)
            d = []
            time.sleep(1.5)
    if not d:
        print(name, '无数据')
        continue
    print(f'{name} ({code}) {len(d)} 条  {d[0]["tradeDate"]} ~ {d[-1]["tradeDate"]}  '
          f'{d[0]["close"]} -> {d[-1]["close"]}')
    with open(os.path.join(DATA, name + '.csv'), 'w', encoding='utf-8') as f:
        f.write('date,open,close,high,low\n')
        for r0 in d:
            t = r0['tradeDate']
            f.write(f'{t[:4]}-{t[4:6]}-{t[6:8]},{r0["open"]},{r0["close"]},{r0["high"]},{r0["low"]}\n')
