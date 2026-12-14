import io, os
import _research_paths as paths

root = os.path.join(str(paths.ARTIFACTS_DIR), 'qbw_src', 'quant-backtest-web-main')
os.chdir(root)
tot = {}
for base, dirs, files in os.walk('.'):
    if '.git' in base:
        continue
    for f in files:
        ext = os.path.splitext(f)[1] or '(none)'
        n = sum(1 for _ in io.open(os.path.join(base, f), encoding='utf-8', errors='ignore'))
        c, m = tot.get(ext, (0, 0))
        tot[ext] = (c + 1, m + n)
for ext, (c, n) in sorted(tot.items(), key=lambda x: -x[1][1]):
    print(f'{ext:8s} files={c:4d} lines={n:7d}')

print()
for d in ['app', 'tests', 'docs']:
    c = n = 0
    for base, dirs, files in os.walk(d):
        for f in files:
            if os.path.splitext(f)[1] not in ('.py', '.js', '.html', '.css', '.md'):
                continue
            c += 1
            n += sum(1 for _ in io.open(os.path.join(base, f), encoding='utf-8', errors='ignore'))
    print(f'{d:8s} files={c:4d} lines={n:7d}')

js = io.open(paths.PROJECT_ROOT / 'app' / 'web' / 'static' / 'app.js', encoding='utf-8').read()
print('\napp.js functions:', js.count('function '), '| addEventListener:', js.count('addEventListener'),
      '| fetch(:', js.count('fetch('), '| TODO:', js.count('TODO'))
