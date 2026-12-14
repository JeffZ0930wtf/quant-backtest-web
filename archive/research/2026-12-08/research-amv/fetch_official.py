import urllib.request, json
import _research_paths as paths
def get(u):
    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'})
    return urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')

for p in ['research/autoresearch/compare_64d.csv', 'research/autoresearch/compare_64d.md']:
    u = 'https://raw.githubusercontent.com/WdBlink/compass-0amv-imitate/main/' + p
    try:
        t = get(u)
        fn = paths.artifact_path(p.split('/')[-1])
        open(fn, 'w', encoding='utf-8').write(t)
        print('OK', p, len(t))
    except Exception as e:
        print('ERR', p, repr(e))
