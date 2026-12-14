import urllib.request
import _research_paths as paths
def get(u):
    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'})
    return urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')

for branch in ['main', 'master']:
    u = f'https://raw.githubusercontent.com/WdBlink/compass-0amv-imitate/{branch}/README.md'
    try:
        t = get(u)
        print('OK', branch, len(t))
        open(paths.artifact_path('repo_README.md'), 'w', encoding='utf-8').write(t)
        print(t[:4000])
        break
    except Exception as e:
        print('ERR', branch, repr(e))
