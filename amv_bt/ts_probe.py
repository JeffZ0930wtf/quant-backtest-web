# -*- coding: utf-8 -*-
"""ts_probe.py：不装 SDK，直接打 tushare HTTP 接口，探测账号权限。"""
import json, urllib.request

TOKEN = '868bda1dbd4bd8be209388455392f4cd9e844b162747011620c4e48b'
URL = 'http://api.tushare.pro'


def call(api, params=None, fields=''):
    body = json.dumps({'api_name': api, 'token': TOKEN, 'params': params or {}, 'fields': fields}).encode()
    req = urllib.request.Request(URL, data=body, headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(req, timeout=40).read().decode('utf-8'))


for api, p in [('trade_cal', {'exchange': 'SSE', 'start_date': '20261101', 'end_date': '20261110'}),
               ('fund_basic', {'market': 'E'}),
               ('fund_daily', {'ts_code': '512890.SH', 'start_date': '20261101', 'end_date': '20261128'}),
               ('fund_adj', {'ts_code': '512890.SH', 'start_date': '20240101', 'end_date': '20261128'}),
               ('index_daily', {'ts_code': '000852.SH', 'start_date': '20261101', 'end_date': '20261128'}),
               ('daily', {'ts_code': '512100.SH', 'start_date': '20261101', 'end_date': '20261128'})]:
    try:
        j = call(api, p)
        if j.get('code') == 0:
            d = j['data']
            print(f'{api:12s} OK  fields={len(d["fields"])} rows={len(d["items"])}  '
                  f'{[f for f in d["fields"]][:6]}  first={d["items"][0] if d["items"] else None}')
        else:
            print(f'{api:12s} FAIL code={j.get("code")} msg={j.get("msg")}')
    except Exception as e:
        print(f'{api:12s} ERR {type(e).__name__} {str(e)[:100]}')
