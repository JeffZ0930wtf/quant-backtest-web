"""熊市段配图：逐段 指数 vs V4，以及跨标的熊市表现。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
o = pd.read_csv(os.path.join(DATA, 'bear.csv'))
o = o.reset_index(drop=True)   # 从上到下按时间（旧→新）

FONTS = ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf']
FONT = next((f for f in FONTS if os.path.exists(f)), None)
S = 2
W, H = 1500, 760
BG = (15, 20, 32); GRID = (38, 46, 64); TXT = (200, 210, 224); DIM = (130, 142, 160)
ORANGE = (245, 158, 66); GRAY = (150, 160, 178); BLUE = (95, 143, 214)
GREEN = (108, 196, 140); RED = (232, 92, 92)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


def px_(v):
    return int(v * S)


img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)
d.text((px_(40), px_(20)), '熊市段单独回测：策略几乎全身而退', font=F(25), fill=TXT)
d.text((px_(40), px_(58)), '熊市段=事后分类（未来60日跌幅≥10%并向后扩展），中证1000ETF；13 段首尾相接', font=F(13), fill=DIM)

# ---- 左：逐段横向条形 ----
x0, x1 = 190, 860
y0, y1 = 150, 690
lo, hi = -40, 25
def xv(v):
    return x0 + (v - lo) / (hi - lo) * (x1 - x0)
for v in [-40, -30, -20, -10, 0, 10, 20]:
    d.line([(px_(xv(v)), px_(y0 - 6)), (px_(xv(v)), px_(y1))], fill=GRID, width=S)
    d.text((px_(xv(v)), px_(y0 - 14)), f'{v:+d}%', font=F(10), fill=DIM, anchor='mb')
d.line([(px_(xv(0)), px_(y0 - 6)), (px_(xv(0)), px_(y1))], fill=(90, 100, 120), width=S)

rh = (y1 - y0) / len(o)
for i, r in o.iterrows():
    yy = y0 + rh * i
    lab = r['span'].replace('-', '.').split('~')
    lab = f'{lab[0][2:]}~{lab[1][2:]}'
    d.text((px_(x0 - 12), px_(yy + rh / 2)), lab, font=F(11), fill=DIM, anchor='rm')
    hbar = rh * 0.34
    d.rectangle([px_(xv(min(0, r['bh']))), px_(yy + rh * 0.12), px_(xv(max(0, r['bh']))), px_(yy + rh * 0.12 + hbar)],
                fill=GRAY)
    d.rectangle([px_(xv(min(0, r['V4 峰值4%']))), px_(yy + rh * 0.12 + hbar + 2), px_(xv(max(0, r['V4 峰值4%']))),
                 px_(yy + rh * 0.12 + 2 * hbar + 2)], fill=GREEN)
    ex = r['V4 峰值4%'] - r['bh']
    d.text((px_(x1 + 6), px_(yy + rh / 2)), f"{ex:+.0f}pp" if abs(ex) >= 0.5 else "0pp", font=F(10), fill=DIM, anchor='lm')
d.text((px_(x0), px_(y0 - 58)), '逐段：指数（灰）vs V4（绿），右侧数字为超额', font=F(14), fill=TXT)
d.text((px_(x1 + 4), px_(y0 - 58)), '超额', font=F(11), fill=DIM)

# ---- 右：跨标的 ----
rx0, rx1 = 1050, 1450
ry0, ry1 = 150, 560
d.text((px_(rx0), px_(ry0 - 40)), '同一批熊市段，换标的', font=F(14), fill=TXT)
cross = [('上证50', -36.1, -18.6), ('沪深300', -62.1, -12.3), ('中证500', -83.6, -5.1),
         ('中证1000', -89.4, -4.0), ('中证2000', -88.1, 26.5)]
ylo, yhi = -100, 40
def yv_(v):
    return ry1 - (v - ylo) / (yhi - ylo) * (ry1 - ry0)
for v in [-100, -75, -50, -25, 0, 25]:
    d.line([(px_(rx0), px_(yv_(v))), (px_(rx1), px_(yv_(v)))], fill=GRID, width=S)
    d.text((px_(rx0 - 8), px_(yv_(v))), f'{v}%', font=F(10), fill=DIM, anchor='rm')
d.line([(px_(rx0), px_(yv_(0))), (px_(rx1), px_(yv_(0)))], fill=(90, 100, 120), width=S)
cw = (rx1 - rx0) / len(cross)
for i, (nm, bi, st) in enumerate(cross):
    cx = rx0 + cw * i + cw * 0.5
    for xa, xb, val, col in ((cx - 26, cx - 4, bi, GRAY), (cx + 4, cx + 26, st, GREEN if st >= 0 else ORANGE)):
        ya, yb = sorted((yv_(0), yv_(val)))
        d.rectangle([px_(xa), px_(ya), px_(xb), px_(yb)], fill=col)
    d.text((px_(cx), px_(ry1 + 8)), nm, font=F(11), fill=TXT, anchor='ma')
    d.text((px_(cx - 15), px_(yv_(bi) + 6)), f'{bi:.0f}', font=F(9), fill=DIM, anchor='ma')
    d.text((px_(cx + 15), px_(yv_(st) - 6 if st >= 0 else yv_(st) + 16)), f'{st:+.0f}', font=F(10),
           fill=GREEN if st >= 0 else ORANGE, anchor='mb' if st >= 0 else 'ma')

# ---- 底部结论 ----
d.text((px_(40), px_(706)), '13 段里有 12 段跑赢、1 段打平：2018 年 +5%（指数 -36%）、2022 上半年 +5%（-20%）、2024 下半年 -6%（-21%）',
       font=F(12), fill=DIM)
d.text((px_(40), px_(730)), '代价：熊市里平均只有 21% 的时间在场，牛市里同样只有 30%，所以它「抗跌但不追涨」——收益来自少亏，不来自多赚。',
       font=F(12), fill=DIM)
out = str(paths.artifact_path('chart_bear.png'))
img.resize((W, H), Image.LANCZOS).save(out)
print('saved', out)
