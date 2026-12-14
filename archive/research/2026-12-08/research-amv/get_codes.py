import urllib.request, json, time
import _research_paths as paths
def get(u):
    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'})
    return urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')

# all A shares: SZ main(m:0+t:6), SZ ChiNext(m:0+t:80), SH main(m:1+t:2), SH STAR(m:1+t:23)
fs = 'm:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23'
rows = []
for pn in range(1, 80):
    u = (f'https://push2.eastmoney.com/api/qt/clist/get?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2'
         f'&fid=f12&fs={fs}&fields=f12,f13,f14')
    d = json.loads(get(u))
    dd = d.get('data')
    if not dd or not dd.get('diff'):
        break
    diff = dd['diff']
    if isinstance(diff, dict):
        diff = list(diff.values())
    for x in diff:
        rows.append((x['f12'], x['f13'], x['f14']))
    if len(diff) < 100:
        break
    time.sleep(0.05)
print('total', len(rows))
codes = sorted(set(r[0] for r in rows))
print('unique', len(codes))
print('prefixes', {p: sum(1 for c in codes if c.startswith(p)) for p in ['60', '68', '00', '30', '002']})
print(rows[:3], rows[-3:])
json.dump([{'code': r[0], 'mkt': r[1], 'name': r[2]} for r in rows], open(paths.artifact_path('codes.json'), 'w', encoding='utf-8'), ensure_ascii=False)
