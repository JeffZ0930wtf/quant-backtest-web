import urllib.request, json
def get(u):
    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'})
    return urllib.request.urlopen(req, timeout=25).read().decode('utf-8', 'replace')

for u in ['https://api.github.com/repos/WdBlink/compass-0amv-imitate',
          'https://api.github.com/repos/WdBlink/compass-0amv-imitate/git/trees/main?recursive=1']:
    try:
        t = get(u)
        if 'trees' in u:
            j = json.loads(t)
            for x in j['tree']:
                print(x['path'], x.get('size'))
        else:
            j = json.loads(t)
            print(j.get('full_name'), '|', j.get('description'), '|', j.get('default_branch'), '|', j.get('pushed_at'))
    except Exception as e:
        print('ERR', u, repr(e))
