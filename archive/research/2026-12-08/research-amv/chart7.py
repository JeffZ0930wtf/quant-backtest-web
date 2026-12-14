"""杠杆配图：净值曲线 + 年化/回撤随杠杆倍数的变化。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run
from lever2 import simulate

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
S = '2016-11-04'
nav1, held, tr = run(px, amv, use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False, start=S)
curve = {1.0: nav1}
for L in (1.5, 2.0, 2.5, 3.0):
    nav, ex, blow, ratio = simulate(px, tr, set(), L, 0.05, mode='always')
    curve[L] = nav
stat = {}
for L, nav in curve.items():
    p = B.perf(nav, held if L == 1.0 else (nav / nav.shift(1) - 1).notna() * 1.0)
    stat[L] = p

FONTS = ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf']
FONT = next((f for f in FONTS if os.path.exists(f)), None)
S2 = 2
W, H = 1500, 700
BG = (15, 20, 32); GRID = (38, 46, 64); TXT = (200, 210, 224); DIM = (130, 142, 160)
COLS = {1.0: (150, 160, 178), 1.5: (95, 143, 214), 2.0: (245, 158, 66), 2.5: (232, 92, 92), 3.0: (200, 90, 200)}
GREEN = (108, 196, 140)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S2))


def p_(v):
    return int(v * S2)


img = Image.new('RGB', (W * S2, H * S2), BG)
d = ImageDraw.Draw(img)
d.text((p_(40), p_(18)), '加杠杆：收益与回撤同比放大，风险调整后不变差也不变好', font=F(24), fill=TXT)
d.text((p_(40), p_(56)), 'V4 规则不变，只在持仓期内按倍数融资买入；融资利率 5%/年，双边成本 2bp', font=F(13), fill=DIM)

# --- 左：净值曲线（对数） ---
x0, x1, y0, y1 = 90, 830, 150, 600
allv = np.concatenate([v.values for v in curve.values()])
lo, hi = np.log10(max(allv.min(), 0.7)), np.log10(allv.max() * 1.05)
def yv(v):
    return y1 - (np.log10(max(v, 1e-3)) - lo) / (hi - lo) * (y1 - y0)
for tick in [1, 1.5, 2, 3, 5, 8, 12, 18]:
    if lo <= np.log10(tick) <= hi:
        d.line([(p_(x0), p_(yv(tick))), (p_(x1), p_(yv(tick)))], fill=GRID, width=S2)
        d.text((p_(x0 - 8), p_(yv(tick))), f'{tick:g}', font=F(10), fill=DIM, anchor='rm')
dates = nav1.index
yrs = [dates[0].year + (dates[0].dayofyear / 365)] + [y + 0.0 for y in range(dates[0].year + 1, dates[-1].year + 1)]
for yr in range(2017, 2027):
    t = pd.Timestamp(f'{yr}-01-01')
    if t < dates[0] or t > dates[-1]:
        continue
    j = dates.get_indexer([t], method='nearest')[0]
    d.line([(p_(x0 + (x1 - x0) * j / (len(dates) - 1)), p_(y0)), (p_(x0 + (x1 - x0) * j / (len(dates) - 1)), p_(y1))], fill=GRID, width=1)
    d.text((p_(x0 + (x1 - x0) * j / (len(dates) - 1)), p_(y1 + 8)), str(yr), font=F(10), fill=DIM, anchor='ma')
for L in (1.0, 2.0, 3.0):
    nav = curve[L]
    pts = [(p_(x0 + (x1 - x0) * i / (len(nav) - 1)), p_(yv(v))) for i, v in enumerate(nav.values)]
    d.line(pts, fill=COLS[L], width=int(2.2 * S2))
d.text((p_(x0), p_(y0 - 26)), '净值（对数轴）', font=F(13), fill=TXT)
lx = x0 + 6
for L, c in [(1.0, COLS[1.0]), (2.0, COLS[2.0]), (3.0, COLS[3.0])]:
    p = stat[L]
    d.rectangle([p_(lx), p_(y0 + 8), p_(lx + 12), p_(y0 + 16)], fill=c)
    d.text((p_(lx + 18), p_(y0 + 6)), f'{L:g}x  年化 {p["cagr"]*100:.1f}%  回撤 {p["mdd"]*100:.0f}%', font=F(11), fill=c)
    lx += 250

# --- 右：年化 vs 回撤 ---
rx0, rx1, ry0, ry1 = 930, 1460, 150, 600
levs = [1.0, 1.5, 2.0, 2.5, 3.0]
d.text((p_(rx0), p_(ry0 - 26)), '杠杆倍数 → 年化收益（橙）与最大回撤（红）', font=F(13), fill=TXT)
vh = 20
for k, L in enumerate(levs):
    cx = rx0 + 55 + k * ((rx1 - rx0 - 90) / len(levs))
    cagr = stat[L]['cagr'] * 100
    mdd = abs(stat[L]['mdd']) * 100
    scale = (ry1 - ry0 - 30) / 50.0
    d.rectangle([p_(cx - 22), p_(ry1 - cagr * scale), p_(cx - 4), p_(ry1)], fill=(245, 158, 66))
    d.rectangle([p_(cx + 4), p_(ry1 - mdd * scale), p_(cx + 22), p_(ry1)], fill=(200, 80, 80))
    d.text((p_(cx - 13), p_(ry1 - cagr * scale - 6)), f'{cagr:.0f}', font=F(10), fill=(245, 190, 120), anchor='mb')
    d.text((p_(cx + 13), p_(ry1 - mdd * scale - 6)), f'{mdd:.0f}', font=F(10), fill=(220, 130, 130), anchor='mb')
    d.text((p_(cx), p_(ry1 + 8)), f'{L:g}x', font=F(12), fill=TXT, anchor='ma')
for v in (0, 10, 20, 30, 40, 50):
    yy = ry1 - v * ((ry1 - ry0 - 30) / 50.0)
    d.line([(p_(rx0 - 10), p_(yy)), (p_(rx1), p_(yy))], fill=GRID, width=1)
    d.text((p_(rx0 - 16), p_(yy)), f'{v}%', font=F(10), fill=DIM, anchor='rm')

d.text((p_(40), p_(640)), '1x: 13.4% / -18.5% / Sharpe 1.04      2x: 23.7% / -33.7% / 0.98      3x: 32.5% / -46.0% / 0.96      Calmar 始终在 0.70 附近',
       font=F(12), fill=DIM)
d.text((p_(40), p_(666)), '结论：杠杆只放大下注，不改善风险调整收益；MACD 水上二次金叉 12 年只出现 3 次（回测期内 2 次），作为加杠杆触发器几乎不生效。',
       font=F(12), fill=(170, 150, 100))
out = str(paths.artifact_path('chart_lever.png'))
img.resize((W, H), Image.LANCZOS).save(out)
print('saved', out)
for L in levs:
    p = stat[L]
    print(f'{L:g}x  cagr {p["cagr"]*100:6.2f}%  mdd {p["mdd"]*100:7.1f}%  sharpe {p["sharpe"]:5.2f}')
