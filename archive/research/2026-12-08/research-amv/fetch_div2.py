# -*- coding: utf-8 -*-
"""fetch_div2.py：改用腾讯行情接口拉日线（前复权）。"""
import os, json, urllib.request, time

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'}

CAND = [('sh512890', 'etf_divlow'), ('sh515100', 'etf_divlow100'),
        ('sh510880', 'etf_div'), ('sh000922', 'idx_div'), ('sh000300', 'idx_hs300')]


def get(u):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=30)
                      .read().decode('utf-8', 'replace'))


for sym, name in CAND:
    u = (f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,4000,qfq')
    try:
        j = get(u)
    except Exception as e:
        print(f'{name} ({sym}) 失败 {type(e).__name__}: {e}')
        continue
    d = (j.get('data') or {}).get(sym) or {}
    kl = d.get('qfqday') or d.get('day') or []
    if not kl:
        print(f'{name} ({sym}) 无数据 keys={list(d)[:6]}')
        continue
    rows = [[r[0], r[1], r[2], r[3], r[4]] for r in kl]   # date, open, close, high, low
    print(f'{name} ({sym}) {len(rows)} 根  {rows[0][0]} ~ {rows[-1][0]}  首收 {rows[0][2]}  末收 {rows[-1][2]}')
    with open(os.path.join(DATA, name + '.csv'), 'w', encoding='utf-8') as f:
        f.write('date,open,close,high,low\n')
        for r in rows:
            f.write(','.join(r) + '\n')
