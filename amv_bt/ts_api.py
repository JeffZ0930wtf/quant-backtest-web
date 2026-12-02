# -*- coding: utf-8 -*-
"""ts_api.py：tushare HTTP 封装（不装 SDK）。

token 读取顺序：环境变量 TUSHARE_TOKEN → 同目录 .ts_token 文件。
不要把 token 写进任何会被分享/提交的文件。
"""
import json, os, time, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
URL = 'http://api.tushare.pro'


def _token():
    t = os.environ.get('TUSHARE_TOKEN', '').strip()
    if t:
        return t
    p = os.path.join(BASE, '.ts_token')
    if os.path.exists(p):
        with open(p, 'r', encoding='utf-8') as f:
            return f.read().strip()
    raise RuntimeError('未找到 tushare token：设置环境变量 TUSHARE_TOKEN 或写入 amv_bt/.ts_token')


def call(api, params=None, fields='', retries=3):
    body = json.dumps({'api_name': api, 'token': _token(), 'params': params or {}, 'fields': fields}).encode()
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(URL, data=body, headers={'Content-Type': 'application/json'})
            j = json.loads(urllib.request.urlopen(req, timeout=60).read().decode('utf-8'))
            if j.get('code') != 0:
                raise RuntimeError(f"{api}: {j.get('msg')}")
            return j['data']
        except Exception as e:
            last = e
            time.sleep(1.5)
    raise RuntimeError(f'{api} 调用失败: {last}')


def frame(api, params=None, fields=''):
    import pandas as pd
    d = call(api, params, fields)
    return pd.DataFrame(d['items'], columns=d['fields'])
