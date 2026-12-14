# -*- coding: utf-8 -*-
"""chart21.py：终版策略净值曲线解剖。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
FONT = 'C:/Windows/Fonts/msyh.ttc'
S = 2
BG = (13, 17, 26)
TXT = (226, 232, 240)
DIM = (120, 130, 148)
GRID = (30, 36, 50)
BLUE, ORANGE, GREEN, GRAY, RED = (90, 150, 240), (245, 165, 65), (80, 200, 140), (150, 158, 172), (235, 100, 110)

W, H = 1500, 780
img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


def px(x):
    return int(round(x * S))


def py(y):
    return int(round(y * S))


amv = B.load_amv()
pct = amv.pct_change() * 100
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)
K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
         intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)
pxd = B.load_px('etf512100_qfq')
st, en = '2016-11-04', '2026-11-30'
nav, held, tr = run(pxd, amv, start=st, end=en, **K)
ix = pxd.loc[st:en].index
n = pd.Series(nav, index=ix)
bh = pxd['close'].loc[st:en]
bh = bh / bh.iloc[0]

# ============ 面板 A：净值 ============
ax0, ay0, ax1, ay1 = 72, 96, 1440, 452
lo, hi = np.log10(0.45), np.log10(max(n.max(), 1.6) * 1.15)


def ay(v):
    return ay1 - (np.log10(v) - lo) / (hi - lo) * (ay1 - ay0)


d.text((px(ax0), py(40)), '终版策略的净值曲线：十年 4.4 倍，靠 5 波行情赚出来', font=F(19), fill=TXT)
d.text((px(ax0), py(68)), '中证1000ETF 512100，2016-11-04~2026-11-30，1x，2bp；橙线=策略，灰线=买入持有（对数轴）',
       font=F(11), fill=DIM)

for v in [0.5, 0.7, 1, 1.5, 2, 3, 5]:
    if lo <= np.log10(v) <= hi:
        d.line([(px(ax0), py(ay(v))), (px(ax1), py(ay(v)))], fill=GRID, width=S)
        d.text((px(ax0 - 8), py(ay(v))), f'{v:g}', font=F(10), fill=DIM, anchor='rm')


def xx(t):
    return ax0 + (ax1 - ax0) * (ix.get_loc(t) if False else 0)


def xpos(dt):
    i = ix.searchsorted(pd.Timestamp(dt))
    return ax0 + (ax1 - ax0) * min(i, len(ix) - 1) / (len(ix) - 1)


# 深层回撤阴影
d.rectangle([px(xpos('2020-07-13')), py(ay0), px(xpos('2022-06-27')), py(ay1)], fill=(34, 22, 26))

for ser, col, wd in [(bh, GRAY, 1.6), (n, ORANGE, 2.2)]:
    pts = [(px(ax0 + (ax1 - ax0) * i / (len(ser) - 1)), py(ay(v))) for i, v in enumerate(ser.values)]
    d.line(pts, fill=col, width=int(wd * S), joint='curve')

ann = [
    ('2016-11', '2018-12', '2016-12-01', '三年原地踏步 +1.4%（买入持有 −45%）', 0.60, 'lm'),
    ('2019-01', '2019-04', '2019-02-25', '2019 Q1 +24%', 1.62, 'lm'),
    ('2020-02', '2020-08', '2020-02-03', '2020 全年 +42.7%', 2.45, 'lm'),
    ('2021-02', '2021-12', '2021-12-20', '2021 −2.3%（唯一像样的亏损年）', 0.62, 'rm'),
    ('2024-09', '2024-10', '2024-09-20', '2024-09 一个月 +35%', 1.95, 'lm'),
    ('2025-06', '2026-11', '2025-08-15', '2025 +20.4% / 2026 +18.8%', 2.52, 'lm'),
]
for a, b, at, txt, yv, anc in ann:
    xa, xb = xpos(a), xpos(b)
    d.line([(px(xa), py(ay(yv))), (px(xb), py(ay(yv)))], fill=(70, 78, 95), width=S)
    tx = xa if anc == 'lm' else xb
    d.text((px(tx + 4), py(ay(yv) - 4)), txt, font=F(10), fill=(160, 170, 186),
           anchor=('lb' if anc == 'lm' else 'rb'))

d.text((px(xpos('2020-08-20')), py(ay0 + 14)), '最深回撤 −14.8%（2020-07-13 → 2021-07-26），714 天才修复', font=F(10), fill=(200, 140, 150))

for y in range(2017, 2027):
    xg = xpos(f'{y}-01-01')
    d.line([(px(xg), py(ay1)), (px(xg), py(ay1 + 5))], fill=(60, 68, 82), width=S)
    d.text((px(xg), py(ay1 + 8)), str(y), font=F(10), fill=DIM, anchor='ma')

# ============ 面板 B：逐年 ============
bx0, by0, bx1, by1 = 72, 545, 1440, 700
d.text((px(bx0), py(by0 - 34)), '逐年收益：11 年只有 2 年小亏，2020/2024 两年贡献了大部分涨幅', font=F(14), fill=TXT)
yrs = list(range(2017, 2027))
sr, br = [], []
for y in yrs:
    s = n[n.index.year == y]
    prev = n[n.index < s.index[0]]
    base = prev.iloc[-1] if len(prev) else 1.0
    sr.append((s.iloc[-1] / base - 1) * 100)
    b = bh[bh.index.year == y]
    pb = bh[bh.index < b.index[0]]
    bbase = pb.iloc[-1] if len(pb) else 1.0
    br.append((b.iloc[-1] / bbase - 1) * 100)

gmax = max(max(sr), max(br))
gmin = min(min(sr), min(br), -20) - 8
zero = by1 - (by1 - by0) * (-gmin) / (gmax - gmin)


def byv(v):
    return by1 - (v - gmin) / (gmax - gmin) * (by1 - by0)


for t in [-40, -20, 0, 20, 40]:
    if gmin <= t <= gmax:
        d.line([(px(bx0), py(byv(t))), (px(bx1), py(byv(t)))], fill=GRID, width=S)
        d.text((px(bx0 - 8), py(byv(t))), f'{t}%', font=F(10), fill=DIM, anchor='rm')
d.text((px(bx0 + 4), py(byv(0) - 6)), '', font=F(10))
step = (bx1 - bx0) / len(yrs)
for i, y in enumerate(yrs):
    cx = bx0 + step * i + step / 2
    w = 26
    for j, (v, col) in enumerate([(sr[i], ORANGE), (br[i], GRAY)]):
        x = cx - w - 3 + j * (w + 6)
        ya, yb = sorted((byv(0), byv(v)))
        d.rectangle([px(x), py(ya), px(x + w), py(yb)], fill=col)
        d.text((px(x + w / 2), py(byv(v) - (10 if v >= 0 else -10))), f'{v:+.0f}',
               font=F(9), fill=col, anchor=('mb' if v >= 0 else 'ma'))
    d.text((px(cx), py(by1 + 20)), str(y), font=F(10), fill=DIM, anchor='ma')

for i, (lab, col) in enumerate([('策略', ORANGE), ('买入持有', GRAY)]):
    lx = bx0 + 980 + i * 110
    d.rectangle([px(lx), py(by0 - 30), px(lx + 14), py(by0 - 22)], fill=col)
    d.text((px(lx + 19), py(by0 - 26)), lab, font=F(10), fill=col, anchor='lm')

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_profile.png'))
img.save(out)
print('saved', out)
print('策略', [round(v, 1) for v in sr])
print('持有', [round(v, 1) for v in br])
