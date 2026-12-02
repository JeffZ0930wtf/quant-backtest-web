import json, urllib.request as u, urllib.parse

UA = {'User-Agent': 'Mozilla/5.0'}


def get(url):
    try:
        r = u.urlopen(u.Request(url, headers=UA), timeout=40)
        return r.status, r.read()
    except Exception as e:
        return getattr(e, 'code', None), str(e)[:200]


for q in ['quant-backtest-web', 'quant backtest web', 'user:JeffZ0930wtf']:
    url = 'https://api.github.com/search/repositories?q=' + urllib.parse.quote(q) + '&per_page=5'
    s, b = get(url)
    print(f'--- {q} -> {s}')
    if s == 200:
        for it in json.loads(b).get('items', [])[:5]:
            print('   ', it['full_name'], '|', it['html_url'], '| stars', it['stargazers_count'], '|', (it['description'] or '')[:50])
    else:
        print('   ', b)
# also try a few name variants of the same owner
for name in ['quant-backtest-web', 'quant_backtest_web', 'quant-backtest', 'quantbacktest', 'backtest-web']:
    s, b = get(f'https://api.github.com/repos/JeffZ0930wtf/{name}')
    print(f'{name:22s} -> {s}')
