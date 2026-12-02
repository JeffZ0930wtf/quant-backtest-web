import io, json, os, time, sys, zipfile, urllib.request as u

REPO = 'JeffZ0930wtf/quant-backtest-web'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'qbw_src')
UA = {'User-Agent': 'Mozilla/5.0'}
TRIES = 10
GAP = 20


def get(url, timeout=60):
    with u.urlopen(u.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


for i in range(TRIES):
    try:
        meta = json.loads(get(f'https://api.github.com/repos/{REPO}'))
        branch = meta.get('default_branch', 'main')
        print(f'[{i}] {meta["full_name"]} private={meta["private"]} branch={branch} size={meta["size"]}KB '
              f'lang={meta.get("language")} pushed={meta.get("pushed_at")}')
        break
    except Exception as e:
        print(f'[{i}] not yet: {getattr(e, "code", type(e).__name__)}')
        if i == TRIES - 1:
            sys.exit(2)
        time.sleep(GAP)

for url in [f'https://codeload.github.com/{REPO}/zip/refs/heads/{branch}',
            f'https://github.com/{REPO}/archive/refs/heads/{branch}.zip']:
    try:
        blob = get(url, timeout=120)
        print('downloaded', url, len(blob))
        break
    except Exception as e:
        print('fail', url, getattr(e, 'code', type(e).__name__))
else:
    sys.exit(3)

os.makedirs(OUT, exist_ok=True)
zf = zipfile.ZipFile(io.BytesIO(blob))
files = [n for n in zf.namelist() if not n.endswith('/')]
print('files:', len(files), ' bytes:', sum(zf.getinfo(n).file_size for n in files))
for n in sorted(files):
    print(f'{zf.getinfo(n).file_size:9d}  {n}')
zf.extractall(OUT)
print('extracted ->', OUT)
