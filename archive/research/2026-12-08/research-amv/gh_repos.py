import json, urllib.request as u

UA = {'User-Agent': 'Mozilla/5.0'}
s, b = None, None
try:
    r = u.urlopen(u.Request('https://api.github.com/users/JeffZ0930wtf/repos?per_page=100&sort=updated', headers=UA), timeout=40)
    s, b = r.status, r.read()
except Exception as e:
    s, b = getattr(e, 'code', None), str(e)[:300]
print('status', s)
if s == 200:
    for r in json.loads(b):
        desc = (r['description'] or '')[:60]
        print(f"{r['name']:38s} priv={r['private']} lang={str(r['language']):12s} size={r['size']:6d} upd={r['updated_at']} | {desc}")
