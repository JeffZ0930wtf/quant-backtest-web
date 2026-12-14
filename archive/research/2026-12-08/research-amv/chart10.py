# -*- coding: utf-8 -*-
"""chart10.py -> chart_peaksweep.png：峰值回撤止损 2%~10% 扫描。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2; W, H = 1500, 660
BG = (15, 20, 32); GRID = (34, 42, 60); TXT = (226, 232, 240); DIM = (128, 140, 158)
ORANGE = (247, 178, 103); GREEN = (126, 217, 165); BLUE = (120, 170, 240)
RED = (233, 106, 106); GRAY = (150, 158, 172); PURPLE = (196, 148, 240)

df = pd.read_csv(os.path.join(DATA, 'peak_sweep.csv'))
img = Image.new('RGB', (W * S, H * S), BG); d = ImageDraw.Draw(img)
def F(sz, b=False):
    return ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc' if b else r'C:\Windows\Fonts\msyh.ttc', int(sz * S))
def px_(x): return int(round(x * S))
def py_(y): return int(round(y * S))

d.text((px_(56), py_(26)), '峰值回撤止损 2%~10%：4%~6% 是一段平顶，别把 4.5% 当成精确最优点', font=F(24, True), fill=TXT)
d.text((px_(56), py_(62)), '中证1000ETF 512100，2016-11-04~2026-11-30；−2.3% 于 14:30 当日止损；其余规则固定（+4% 进场、破 MA13 出场）',
       font=F(12), fill=DIM)

# ---------- panel 1 ----------
x0, y0, x1, y1 = 80, 190, 900, 520
smin, smax = 1.8, 10.2
def xv(s): return x0 + (s - smin) / (smax - smin) * (x1 - x0)
cmin, cmax = 8.0, 21.0
def yc(v): return y1 - (v - cmin) / (cmax - cmin) * (y1 - y0)
dmax = 26.0
def yd(v): return y1 - v / dmax * (y1 - y0)

for v in range(8, 22, 2):
    d.line([(px_(x0), py_(yc(v))), (px_(x1), py_(yc(v)))], fill=GRID, width=S)
    d.text((px_(x0 - 10), py_(yc(v))), f'{v}%', font=F(10), fill=BLUE, anchor='rm')
for s in df['stop']:
    d.line([(px_(xv(s)), py_(y1)), (px_(xv(s)), py_(y1 + 5))], fill=DIM, width=S)
    if s in (2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0):
        d.text((px_(xv(s)), py_(y1 + 10)), f'{s:g}%', font=F(11), fill=DIM, anchor='ma')

# MDD line (1x), right scale
pts_dd = [(px_(xv(r['stop'])), py_(yd(abs(r['mdd'])))) for _, r in df.iterrows()]
d.line(pts_dd, fill=(150, 88, 88), width=int(2.0 * S), joint='curve')
for x_, y_ in pts_dd:
    d.ellipse([x_ - 2 * S, y_ - 2 * S, x_ + 2 * S, y_ + 2 * S], fill=(150, 88, 88))
for v in (5, 10, 15, 20):
    d.text((px_(x1 + 10), py_(yd(v))), f'-{v}%', font=F(10), fill=(150, 88, 88), anchor='lm')

for col, key, lab in [(BLUE, 'cagr', '1x 年化'), (ORANGE, 'cagr15', '1.5x 年化')]:
    pts = [(px_(xv(r['stop'])), py_(yc(r[key]))) for _, r in df.iterrows()]
    d.line(pts, fill=col, width=int(2.6 * S), joint='curve')
    for (x_, y_), (_, r) in zip(pts, df.iterrows()):
        d.ellipse([x_ - 3 * S, y_ - 3 * S, x_ + 3 * S, y_ + 3 * S], fill=col)

best = df.loc[df['cagr'].idxmax()]
d.line([(px_(xv(4.0)), py_(y0 + 6)), (px_(xv(4.0)), py_(y1))], fill=(60, 70, 90), width=S)
d.text((px_(xv(4.0) + 6), py_(y1 - 16)), '你现在用的 4%', font=F(11), fill=(150, 165, 190), anchor='la')

d.text((px_(x0), py_(y0 - 40)), '年化收益（线，左轴）与最大回撤（红线，右轴）', font=F(15), fill=TXT)
d.text((px_(x0), py_(y1 + 30)), '峰值回撤止损幅度', font=F(11), fill=DIM, anchor='ma')

# ---------- panel 2 ----------
bx0, by0, bx1, by1 = 1020, 210, 1450, 500
tot = (df['why_intraday'] + df['why_ma'] + df['why_amv']).max()
def yb(v): return by1 - v / tot * (by1 - by0)
for v in range(0, int(tot) + 1, 20):
    d.line([(px_(bx0), py_(yb(v))), (px_(bx1), py_(yb(v)))], fill=GRID, width=S)
    d.text((px_(bx0 - 8), py_(yb(v))), str(v), font=F(10), fill=DIM, anchor='rm')
step = (bx1 - bx0) / len(df)
for i, (_, r) in enumerate(df.iterrows()):
    cx = bx0 + step * (i + 0.5)
    base = 0
    for val, col in ((r['why_ma'], BLUE), (r['why_amv'], PURPLE), (r['why_intraday'], ORANGE)):
        ya, yb2 = sorted((py_(yb(base)), py_(yb(base + val))))
        d.rectangle([px_(cx - step * 0.32), ya, px_(cx + step * 0.32), yb2], fill=col)
        base += val
    if i % 2 == 0:
        d.text((px_(cx), py_(by1 + 8)), f'{r["stop"]:g}', font=F(9), fill=DIM, anchor='ma')
d.text((px_(bx0), py_(by1 + 26)), '止损幅度 %', font=F(10), fill=DIM, anchor='ma')
d.text((px_(bx0), py_(by0 - 44)), '出场原因构成（笔数）', font=F(14), fill=TXT)
for i, (lab, col) in enumerate([('峰值止损', ORANGE), ('破 MA13', BLUE), ('0AMV −2.3%', PURPLE)]):
    lx = bx0 + 4 + i * 130
    d.rectangle([px_(lx), py_(by1 + 46), px_(lx + 12), py_(by1 + 56)], fill=col)
    d.text((px_(lx + 17), py_(by1 + 51)), lab, font=F(10), fill=col, anchor='lm')

d.text((px_(56), py_(590)), '平顶：4.0%~6.0% 的年化都在 12.9%~14.1%，最优点 4.5%（14.05%、Sharpe 1.05）与 4% 只差 0.58pp，属样本内噪声。',
       font=F(12), fill=(200, 180, 140))
d.text((px_(56), py_(616)), '两端都差：2% 太紧（121 笔、平均只持 4.6 天、被反复打脸，年化掉到 9.0%）；≥8% 退化成「只靠 MA13」（11.5%）。想压回撤选 6%（-14.2%、Calmar 0.93）。',
       font=F(12), fill=DIM)

img.resize((W, H), Image.LANCZOS).save(str(paths.artifact_path('chart_peaksweep.png')))
print('saved')
