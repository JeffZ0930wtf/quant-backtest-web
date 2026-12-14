import io, re, os
import _research_paths as paths

base = os.path.join(str(paths.ARTIFACTS_DIR), 'qbw_src', 'quant-backtest-web-main')
h = io.open(os.path.join(base, 'app/web/static/index.html'), encoding='utf-8').read()
print('--- data-page / views ---')
print(sorted(set(re.findall(r'data-page="([^"]+)"', h))))
print(sorted(set(re.findall(r'data-view="([^"]+)"', h))))
print('--- section ids ---')
print(re.findall(r'<section[^>]*(?:id="([^"]+)")?', h)[:0] or re.findall(r'id="([^"]+)"', h)[:80])
print('\n--- requirements-dev ---')
print(io.open(os.path.join(base, 'requirements-dev.txt'), encoding='utf-8').read())
print('--- config example ---')
print(io.open(os.path.join(base, 'config/settings.example.toml'), encoding='utf-8').read())
print('--- env example ---')
print(io.open(os.path.join(base, '.env.example'), encoding='utf-8').read())
print('--- ruff/mypy/ci present? ---')
for name in ['pyproject.toml', 'setup.cfg', '.ruff.toml', 'mypy.ini', '.pre-commit-config.yaml',
             '.github/workflows', 'Makefile', 'Dockerfile', 'README.md']:
    print(f'{name:32s}', os.path.exists(os.path.join(base, name)))
