# -*- coding: utf-8 -*-
"""chart8.py -> chart_two.png：两层止损 + 满仓满杠杆 的结果对比。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run
from lever3 import simulate

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2
W, H = 1500, 720
BG = (15, 20, 32); GRID = (34, 42, 60); TXT = (226, 232, 240); DIM = (128, 140, 158)
ORANGE = (247, 178, 103); GREEN = (126, 217, 165); BLUE = (120, 170, 240)
RED = (233, 106, 106); GRAY = (150, 158, 172); PURPLE = (196, 148, 240)

img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)


def F(sz, bold=False):
    p = r'C:\Windows\Fonts\msyhbd.ttc' if bold else r'C:\Windows\Fonts\msyh.ttc'
    return ImageFont.truetype(p, int(sz * S))


def px_(x): return int(round(x * S))
def py_(y): return int(round(y * S))


d.text((px_(56), py_(30)), '满仓满杠杆 + 两层止损：杠杆放大收益，去杠杆只减收益不减回撤', font=F(26, True), fill=TXT)
d.text((px_(56), py_(66)), 'V4 入场规则；2x 融资买入；0AMV 单日跌幅 ≥1.5% 收盘确认 → 次日开盘降回 1x；本金层按 14:50 −2.3% 当日收盘清仓',
       font=F(12), fill=DIM)

# ---------- data ----------
amv = B.load_amv(); px_df = B.load_px('etf512100_qfq')
pct = amv.pct_change() * 100
base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start='2016-11-04')
nav0, held0, tr0 = run(px_df, amv, **base)
nav1, held1, tr1 = run(px_df, amv, x_same_day=True, **base)

CFG = []
def add(tag, nav, ex, col):
    p = B.perf(nav, ex)
    CFG.append((tag, p['cagr'] * 100, p['mdd'] * 100, p['sharpe'], col, nav))

add('1x V4', nav0, held0, BLUE)
add('1x+14:50', nav1, held1, BLUE)
n2, e2, _, _ = simulate(px_df, tr1, L=2.0); add('2x', n2, e2, ORANGE)
n3, e3, _, _ = simulate(px_df, tr1, L=2.0, delev=(pct <= -1.5)); add('2x+去杠杆', n3, e3, PURPLE)
n4, e4, _, _ = simulate(px_df, tr1, L=2.0, delev=(px_df['close'].pct_change() * 100 <= -1.5)); add('2x+ETF去杠杆', n4, e4, GREEN)

# ---------- left: grouped bars ----------
x0, y0, x1, y1 = 70, 190, 700, 600
vmax = 30.0
def yv(v): return y1 - (v / vmax) * (y1 - y0)
for v in range(0, 31, 10):
    d.line([(px_(x0), py_(yv(v))), (px_(x1), py_(yv(v)))], fill=GRID, width=S)
    d.text((px_(x0 - 10), py_(yv(v))), f'{v}%', font=F(11), fill=DIM, anchor='rm')

n = len(CFG)
slot = (x1 - x0) / n
for i, (tag, cagr, mdd, sh, col, _) in enumerate(CFG):
    cx = x0 + slot * (i + 0.5)
    for k, (val, cc) in enumerate([(cagr, col), (abs(mdd), RED)]):
        bx = cx - 34 + k * 36
        xa, xb = bx, bx + 28
        ya, yb = sorted((yv(0), yv(val)))
        d.rectangle([px_(xa), py_(ya), px_(xb), py_(yb)], fill=cc)
        d.text((px_((xa + xb) / 2), py_(ya - 8)), f'{val:.1f}', font=F(11), fill=cc, anchor='mb')
    d.text((px_(cx), py_(y1 + 14)), tag, font=F(11), fill=TXT, anchor='ma')
    d.text((px_(cx), py_(y1 + 32)), f'SR {sh:.2f}', font=F(10), fill=DIM, anchor='ma')

d.text((px_(x0), py_(y0 - 34)), '年化收益（按序列配色）与最大回撤（红）', font=F(15), fill=TXT)

# ---------- right: nav curves ----------
rx0, ry0, rx1, ry1 = 760, 200, 1450, 600
curves = [('1x V4', nav0, BLUE), ('2x', n2, ORANGE), ('2x+0AMV1.5%去杠杆', n3, PURPLE)]
allv = np.concatenate([c.values / c.values[0] for _, c, _ in curves])
lo, hi = np.log10(allv.min()), np.log10(allv.max())
def yl(v): return ry1 - (np.log10(v) - lo) / (hi - lo) * (ry1 - ry0)
for tick in [1, 1.5, 2, 3, 5, 8]:
    if lo <= np.log10(tick) <= hi:
        d.line([(px_(rx0), py_(yl(tick))), (px_(rx1), py_(yl(tick)))], fill=GRID, width=S)
        d.text((px_(rx0 - 10), py_(yl(tick))), f'{tick:g}', font=F(10), fill=DIM, anchor='rm')
yrs = pd.Series(nav0.index.year)
for y in sorted(set(yrs)):
    j = np.where(yrs.values == y)[0][0]
    xx = rx0 + (rx1 - rx0) * j / (len(nav0) - 1)
    d.line([(px_(xx), py_(ry0)), (px_(xx), py_(ry1))], fill=(26, 32, 46), width=S)
    if xx - rx0 > 26 and rx1 - xx > 26:
        d.text((px_(xx), py_(ry1 + 10)), str(y), font=F(10), fill=DIM, anchor='ma')
for tag, nav, col in curves:
    v = nav.values / nav.values[0]
    pts = [(px_(rx0 + (rx1 - rx0) * i / (len(v) - 1)), py_(yl(v[i]))) for i in range(len(v))]
    d.line(pts, fill=col, width=int(2.4 * S), joint='curve')
    p = B.perf(nav, np.ones(len(nav)))
    ly = ry0 + 14 + 22 * curves.index((tag, nav, col))
    d.text((px_(rx0 + 16), py_(ly)), f'{tag}  年化 {p["cagr"]*100:.1f}%  回撤 {p["mdd"]*100:.1f}%',
           font=F(11), fill=col)
d.text((px_(rx0), py_(ry0 - 34)), '净值（对数轴）', font=F(15), fill=TXT)

d.text((px_(56), py_(648)), '30/85 笔交易触发了去杠杆，合计少赚 12.7 个百分点；2018 年那段回撤只从 −16.9% 降到 −15.5%，却少赚 2.7 个百分点。',
       font=F(12), fill=(200, 160, 120))
d.text((px_(56), py_(672)), '原因：0AMV 收盘跌 1.5% 时，2 倍仓位当天已经亏了约 3%，去杠杆只能等到次日开盘——总是在最差的价位减仓。',
       font=F(12), fill=DIM)

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_two.png'))
img.save(out)
print('saved', out)
