# -*- coding: utf-8 -*-
"""chart15.py：三个标的 × 门槛（现行/仅单日/1.5/2/2.5/3）× 10年与近5年。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2
W, H = 1500, 660
BG = (15, 20, 32); TXT = (226, 232, 240); DIM = (128, 140, 162); GRID = (30, 38, 54)
C500 = (168, 152, 255); C1000 = (94, 168, 255); C2000 = (72, 199, 142)
FONT = 'C:/Windows/Fonts/msyh.ttc'
_fc = {}
img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)


def F(sz):
    k = int(sz * S)
    if k not in _fc:
        _fc[k] = ImageFont.truetype(FONT, k)
    return _fc[k]


def px_(v):
    return v * S


def py_(v):
    return v * S


df = pd.read_csv(os.path.join(DATA, 'floor500.csv'))
ORDER = ['现行', '仅单日', '两日+1.5%', '两日+2%', '两日+2.5%', '两日+3%']
LAB = ['现行', '仅单日', '门槛1.5%', '门槛2.0%', '门槛2.5%', '门槛3.0%']
SERIES = [('中证500ETF', C500, '中证500'), ('中证1000ETF', C1000, '中证1000'), ('中证2000指数', C2000, '中证2000')]

d.text((px_(44), py_(32)), '门槛搬到中证500：方向一样，但幅度小得多', font=F(24), fill=TXT)
d.text((px_(44), py_(68)), '两日累计 ≥4% 再要求当日 0AMV 涨幅 ≥ 门槛；其余规则同 V4（峰值回撤 4% / 破 MA13 / −2.3% 于 14:30 出场），2bp，1x',
       font=F(11), fill=DIM)


def panel(box, title, sub, lo, hi, ticks):
    x0, y0, x1, y1 = box
    d.text((px_(x0), py_(y0 - 40)), title, font=F(15), fill=TXT)
    d.text((px_(x0), py_(y0 - 22)), sub, font=F(10), fill=DIM)
    for t in ticks:
        yy = y1 - (t - lo) / (hi - lo) * (y1 - y0)
        d.line([(px_(x0), py_(yy)), (px_(x1), py_(yy))], fill=GRID, width=S)
        d.text((px_(x0 - 8), py_(yy)), f'{t:g}%', font=F(10), fill=DIM, anchor='rm')
    d.line([(px_(x0), py_(y1)), (px_(x1), py_(y1))], fill=(52, 62, 84), width=S)
    n = len(ORDER)
    for i in range(n):
        cx = x0 + (i + 0.5) * (x1 - x0) / n
        d.line([(px_(cx), py_(y0)), (px_(cx), py_(y1))], fill=(22, 28, 40), width=S)
        d.text((px_(cx), py_(y1 + 10)), LAB[i], font=F(10), fill=DIM, anchor='ma')
    return lambda i: x0 + (i + 0.5) * (x1 - x0) / n, lambda v: y1 - (v - lo) / (hi - lo) * (y1 - y0)


for box, pn, drange in [((80, 150, 730, 500), '10 年（2016-11-04 ~ 2026-11-30）', 'x'),
                        ((790, 150, 1450, 500), '近 5 年（2021-12-01 ~ 2026-11-30）', 'x')]:
    sub = df[df['期间'] == ('10年' if pn.startswith('10') else '近5年')]
    lo = np.floor((sub['年化'].min() - 0.8) * 2) / 2
    hi = np.ceil((sub['年化'].max() + 1.0) * 2) / 2
    ticks = [t for t in np.arange(np.ceil(lo / 2) * 2, hi + 0.01, 2.0)]
    X, Y = panel(box, pn, '', lo, hi, ticks)
    for name, col, lab in SERIES:
        s = sub[sub['标的'] == name].set_index('口径')
        pts = [(X(i), Y(s.loc[o, '年化'])) for i, o in enumerate(ORDER)]
        d.line([(px_(a), py_(b)) for a, b in pts], fill=col, width=2 * S)
        for a, b in pts:
            d.ellipse([px_(a - 3), py_(b - 3), px_(a + 3), py_(b + 3)], fill=col)
    # 图例
    for j, (name, col, lab) in enumerate(SERIES):
        lx = box[0] + 6
        ly = box[1] + 10 + j * 18
        d.line([(px_(lx), py_(ly)), (px_(lx + 20), py_(ly))], fill=col, width=2 * S)
        d.text((px_(lx + 26), py_(ly)), lab, font=F(10), fill=col)

d.text((px_(44), py_(560)), '中证500 上「两日+门槛」只多赚 0.1~1.2pp（现行 14.6% → 门槛 2% 的 14.7%），最优门槛在 1.5%~2%；'
                            '1000/2000 上是 +1.9~3.2pp。', font=F(11), fill=DIM)
d.text((px_(44), py_(584)), '原因：500 的两日信号成色本来就比小盘好（现行口径在 500 上的单笔均值 +1.76%、1000 是 +1.63%），'
                            '「凑数信号」占比更低，门槛能剔的东西少。', font=F(11), fill=DIM)
d.text((px_(44), py_(608)), '但方向上没有任何一处变差：三个标的、两个时段，门槛 1.5%~2.0% 都 ≥ 现行。', font=F(11), fill=(150, 160, 180))

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_floor500.png'))
img.save(out)
print('saved', out)
