# -*- coding: utf-8 -*-
"""chart9.py -> chart_15x.png：1.5x（本金+50%融资）统一止损，-2.3% 于 14:30 当日止损。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run
from lever3 import simulate

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2; W, H = 1500, 700
BG = (15, 20, 32); GRID = (34, 42, 60); TXT = (226, 232, 240); DIM = (128, 140, 158)
ORANGE = (247, 178, 103); GREEN = (126, 217, 165); BLUE = (120, 170, 240); RED = (233, 106, 106)

img = Image.new('RGB', (W * S, H * S), BG); d = ImageDraw.Draw(img)
def F(sz, b=False):
    return ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc' if b else r'C:\Windows\Fonts\msyh.ttc', int(sz * S))
def px_(x): return int(round(x * S))
def py_(y): return int(round(y * S))

d.text((px_(56), py_(28)), '1.5x（本金 + 50% 融资）· 统一止损 · 14:30 盘中 −2.3% 当日平仓', font=F(25, True), fill=TXT)
d.text((px_(56), py_(64)), 'V4 入场与出场规则不变，只把 −2.3% 那条从「次日开盘」改成「14:30 盘中触发、当日收盘价成交」；不分层去杠杆，一次性清仓',
       font=F(12), fill=DIM)

amv = B.load_amv(); px_df = B.load_px('etf512100_qfq')
kw = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start='2016-11-04')
navN, heldN, trN = run(px_df, amv, **kw)
navS, heldS, trS = run(px_df, amv, x_same_day=True, **kw)

CFG = []
for L in (1.0, 1.5, 2.0):
    nav, ex, _, _ = simulate(px_df, trS, L=L)
    p = B.perf(nav, ex)
    CFG.append((f'{L:g}x', p['cagr'] * 100, p['mdd'] * 100, p['sharpe'], nav,
                BLUE if L == 1.0 else (ORANGE if L == 1.5 else GREEN)))

# ---- left: nav ----
x0, y0, x1, y1 = 70, 200, 720, 560
allv = np.concatenate([c[4].values / c[4].values[0] for c in CFG])
lo, hi = np.log10(allv.min()), np.log10(allv.max())
def yl(v): return y1 - (np.log10(v) - lo) / (hi - lo) * (y1 - y0)
for tick in [1, 1.5, 2, 3, 5, 8]:
    if lo <= np.log10(tick) <= hi:
        d.line([(px_(x0), py_(yl(tick))), (px_(x1), py_(yl(tick)))], fill=GRID, width=S)
        d.text((px_(x0 - 10), py_(yl(tick))), f'{tick:g}', font=F(10), fill=DIM, anchor='rm')
yrs = pd.Series(navS.index.year)
for y in sorted(set(yrs)):
    j = np.where(yrs.values == y)[0][0]
    xx = x0 + (x1 - x0) * j / (len(navS) - 1)
    d.line([(px_(xx), py_(y0)), (px_(xx), py_(y1))], fill=(26, 32, 46), width=S)
    if xx - x0 > 26 and x1 - xx > 26:
        d.text((px_(xx), py_(y1 + 10)), str(y), font=F(10), fill=DIM, anchor='ma')
for tag, cagr, mdd, sh, nav, col in CFG:
    v = nav.values / nav.values[0]
    pts = [(px_(x0 + (x1 - x0) * i / (len(v) - 1)), py_(yl(v[i]))) for i in range(len(v))]
    d.line(pts, fill=col, width=int(2.4 * S), joint='curve')
d.text((px_(x0), py_(y0 - 34)), '净值（对数轴，14:30 统一止损口径）', font=F(15), fill=TXT)
for i, (tag, cagr, mdd, sh, nav, col) in enumerate(CFG):
    d.text((px_(x0 + 16), py_(y0 + 16 + 22 * i)), f'{tag}   年化 {cagr:.1f}%   回撤 {mdd:.1f}%   Sharpe {sh:.2f}',
           font=F(11), fill=col)

# ---- right: bars ----
bx0, by0, bx1, by1 = 800, 210, 1440, 560
vmax = 30.0
def yv(v): return by1 - (v / vmax) * (by1 - by0)
for v in range(0, 31, 10):
    d.line([(px_(bx0), py_(yv(v))), (px_(bx1), py_(yv(v)))], fill=GRID, width=S)
    d.text((px_(bx0 - 10), py_(yv(v))), f'{v}%', font=F(11), fill=DIM, anchor='rm')
slot = (bx1 - bx0) / len(CFG)
for i, (tag, cagr, mdd, sh, nav, col) in enumerate(CFG):
    cx = bx0 + slot * (i + 0.5)
    for k, (val, cc) in enumerate([(cagr, col), (abs(mdd), RED)]):
        xa = cx - 46 + k * 48
        ya, yb = sorted((yv(0), yv(val)))
        d.rectangle([px_(xa), py_(ya), px_(xa + 38), py_(yb)], fill=cc)
        d.text((px_(xa + 19), py_(ya - 8)), f'{val:.1f}', font=F(12), fill=cc, anchor='mb')
    d.text((px_(cx), py_(by1 + 16)), tag, font=F(13), fill=TXT, anchor='ma')
    d.text((px_(cx), py_(by1 + 36)), f'Calmar {cagr/abs(mdd):.2f}', font=F(10), fill=DIM, anchor='ma')
d.text((px_(bx0), py_(by0 - 34)), '年化（配色）与最大回撤（红）', font=F(15), fill=TXT)

d.text((px_(56), py_(628)), '1.5x + 14:30 止损：年化 18.8%、回撤 −26.5%、Sharpe 1.01、平均敞口 42%，85 笔、平均持有 11.8 天、单笔均值 +1.61%。',
       font=F(12), fill=(200, 180, 140))
d.text((px_(56), py_(654)), '出场原因：峰值 4% 止损 44 笔、破 MA13 32 笔、0AMV −2.3% 仅 8 笔、到期 1 笔——在 4% 峰值止损之下，−2.3% 这条基本被抢跑了。',
       font=F(12), fill=DIM)

img.resize((W, H), Image.LANCZOS).save(str(paths.artifact_path('chart_15x.png')))
print('saved', str(paths.artifact_path('chart_15x.png')))
