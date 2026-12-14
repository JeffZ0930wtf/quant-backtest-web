"""统一窗口（2016-11-04 ~ 2026-11-30）下，同一信号换标的：表格 + 配图。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
S0 = '2016-11-04'

CFG = {
    'V0 原始': dict(use_ma=False, intraday=None, same_day=False),
    'V1 +MA13': dict(use_ma=True, intraday=None, same_day=False),
    'V4 峰值4%': dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False),
}
ASSETS = [('上证50', 'etf510050'), ('沪深300', 'etf510300'), ('中证500', 'etf510500'),
          ('中证1000', 'etf512100_qfq'), ('中证2000', 'idx2000')]

res = {}
for name, key in ASSETS:
    px = B.load_px(key).loc[S0:]
    bh = px['close']
    yrs = (bh.index[-1] - bh.index[0]).days / 365.25
    r = bh.pct_change().dropna()
    d = {'买入持有': dict(cagr=((bh.iloc[-1] / bh.iloc[0]) ** (1 / yrs) - 1) * 100,
                       mdd=(bh / bh.cummax() - 1).min() * 100,
                       sharpe=r.mean() / r.std() * np.sqrt(252), expo=100.0, n=0)}
    for cn, kw in CFG.items():
        nav, held, tr = run(px, amv, start=S0, **kw)
        pf = B.perf(nav, held)
        d[cn] = dict(cagr=pf['cagr'] * 100, mdd=pf['mdd'] * 100, sharpe=pf['sharpe'],
                     expo=pf['exposure'] * 100, n=len(tr))
    res[name] = d

print(f'统一窗口 {S0} ~ 2026-11-30（10.07 年）')
for name, _ in ASSETS:
    print(f'\n{name}')
    for k, v in res[name].items():
        print(f'  {k:<8s} 年化 {v["cagr"]:6.2f}%  回撤 {v["mdd"]:6.1f}%  Sharpe {v["sharpe"]:5.2f}  持仓 {v["expo"]:3.0f}%  笔数 {v["n"]:3d}')

# ---------------- 画图 ----------------
FONTS = ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf']
FONT = next((f for f in FONTS if os.path.exists(f)), None)
S = 2
W, H = 1500, 620
BG = (15, 20, 32); GRID = (38, 46, 64); TXT = (200, 210, 224); DIM = (130, 142, 160)
ORANGE = (245, 158, 66); GRAY = (150, 160, 178); BLUE = (95, 143, 214)
GREEN = (108, 196, 140); RED = (232, 92, 92)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


def px_(v):
    return int(v * S)


img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)
d.text((px_(40), px_(22)), '同一个 0AMV 信号，换不同标的：越下沉越好用', font=F(25), fill=TXT)
d.text((px_(40), px_(60)), '统一窗口 2016-11-04 ~ 2026-11-30（10.07 年，中证2000 为指数）；V4 = +4% 进场 + MA13 + 持仓峰值回撤 4%',
       font=F(13), fill=DIM)

x0, y0, x1, y1 = 80, 165, 800, 545
d.text((px_(x0), px_(y0 - 34)), '年化收益（柱）与最大回撤（灰字）', font=F(15), fill=TXT)
gmin, gmax = -4.0, 20.0
yv_ = lambda v: y1 - (v - gmin) / (gmax - gmin) * (y1 - y0)
for v in [0, 5, 10, 15, 20]:
    d.line([(px_(x0), px_(yv_(v))), (px_(x1), px_(yv_(v)))], fill=GRID, width=S)
    d.text((px_(x0 - 8), px_(yv_(v))), f'{v}%', font=F(11), fill=DIM, anchor='rm')
d.line([(px_(x0), px_(yv_(0))), (px_(x1), px_(yv_(0)))], fill=(90, 100, 120), width=S)
yb = yv_(0)
cw = (x1 - x0) / len(ASSETS)
order = ['买入持有', 'V0 原始', 'V1 +MA13', 'V4 峰值4%']
cols = [GRAY, BLUE, ORANGE, GREEN]
bw = cw / (len(order) + 1)
for i, (name, _) in enumerate(ASSETS):
    for j, k in enumerate(order):
        v = res[name][k]
        xx = x0 + cw * i + bw * (j + 0.5)
        yv = yv_(v['cagr'])
        d.rectangle([px_(xx), px_(min(yv, yb)), px_(xx + bw * 0.86), px_(max(yv, yb))],
                    fill=cols[j] if v['cagr'] > 0 else RED)
        d.text((px_(xx + bw * 0.43), px_(yv - 4 if v['cagr'] > 0 else yv + 4)), f'{v["cagr"]:.1f}',
               font=F(10), fill=cols[j] if v['cagr'] > 0 else RED, anchor='mb' if v['cagr'] > 0 else 'ma')
        if j == 3:
            d.text((px_(xx + bw * 0.43), px_(yb - 14)), f'{v["mdd"]:.0f}%', font=F(9), fill=(120, 130, 148), anchor='ma')
    d.text((px_(x0 + cw * i + cw / 2), px_(y1 + 10)), name, font=F(13), fill=TXT, anchor='ma')
for j, k in enumerate(order):
    lx = x0 + 300 + j * 118
    d.rectangle([px_(lx), px_(y0 - 30), px_(lx + 10), px_(y0 - 22)], fill=cols[j])
    d.text((px_(lx + 15), px_(y0 - 24)), k, font=F(11), fill=cols[j], anchor='lm')
print()

# 右：超额阶梯
rx0, ry0, rx1, ry1 = 880, 165, 1440, 545
d.text((px_(rx0), px_(ry0 - 34)), 'V4 相对买入持有的年化超额', font=F(15), fill=TXT)
ex = [(n, res[n]['V4 峰值4%']['cagr'] - res[n]['买入持有']['cagr']) for n, _ in ASSETS]
lo, hi = -6, 20
for v in [-5, 0, 5, 10, 15, 20]:
    y = ry1 - (v - lo) / (hi - lo) * (ry1 - ry0)
    d.line([(px_(rx0), px_(y)), (px_(rx1), px_(y))], fill=GRID, width=S)
    d.text((px_(rx0 - 8), px_(y)), f'{v:+d}%', font=F(11), fill=DIM, anchor='rm')
yz = ry1 - (0 - lo) / (hi - lo) * (ry1 - ry0)
d.line([(px_(rx0), px_(yz)), (px_(rx1), px_(yz))], fill=(90, 100, 120), width=S)
cw2 = (rx1 - rx0) / len(ex)
for i, (name, v) in enumerate(ex):
    xx = rx0 + cw2 * i + cw2 * 0.25
    yv = ry1 - (v - lo) / (hi - lo) * (ry1 - ry0)
    d.rectangle([px_(xx), px_(min(yv, yz)), px_(xx + cw2 * 0.5), px_(max(yv, yz))],
                fill=GREEN if v > 0 else RED)
    d.text((px_(xx + cw2 * 0.25), px_(yv - 6 if v > 0 else yv + 6)), f'{v:+.1f}pp', font=F(12),
           fill=GREEN if v > 0 else RED, anchor='mb' if v > 0 else 'ma')
    d.text((px_(rx0 + cw2 * i + cw2 / 2), px_(ry1 + 10)), name, font=F(12), fill=TXT, anchor='ma')

d.text((px_(80), px_(578)), '注：中证2000 用指数（2023-09 前无 ETF）；上证50/沪深300 是价值大盘，0AMV 是「全市场活跃度」，本来就不同源。',
       font=F(12), fill=DIM)
out = str(paths.artifact_path('chart_etf.png'))
img.resize((W, H), Image.LANCZOS).save(out)
print('saved', out)
