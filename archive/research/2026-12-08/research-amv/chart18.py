# -*- coding: utf-8 -*-
"""chart18.py：均线止损 MA8~MA13 逐档（当前最优配置）。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2
W, H = 1500, 720
BG = (15, 20, 32)
TXT = (232, 236, 244)
DIM = (140, 150, 168)
GRID = (30, 38, 54)
COLS = {'中证500': (150, 160, 178), '中证1000': (91, 155, 213), '中证2000': (76, 175, 120)}
FONT = 'C:/Windows/Fonts/msyh.ttc'


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


df = pd.read_csv(os.path.join(DATA, 'ma_sweep2.csv'))
img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)


def px(x):
    return int(x * S)


def py(y):
    return int(y * S)


def text(x, y, s, sz=11, col=TXT, anchor='la'):
    d.text((px(x), py(y)), s, font=F(sz), fill=col, anchor=anchor)


def panel(box, title, sub, col_name, pn, ylim=None, fmt='{:.1f}%'):
    x0, y0, x1, y1 = box
    sub_df = df[df['期间'] == pn]
    vals = sub_df[col_name]
    lo, hi = (ylim if ylim else (np.floor(vals.min() * 2) / 2 - 0.5, np.ceil(vals.max() * 2) / 2 + 0.5))
    text(x0, y0 - 46, title, 15, TXT)
    text(x0, y0 - 26, sub, 10, DIM)
    step = 2.0 if hi - lo > 5 else 1.0
    ticks = np.arange(np.ceil(lo / step) * step, hi + 0.01, step)
    for t in ticks:
        yy = y1 - (t - lo) / (hi - lo) * (y1 - y0)
        d.line([(px(x0), py(yy)), (px(x1), py(yy))], fill=GRID, width=S)
        text(x0 - 10, yy, fmt.format(t), 10, DIM, 'rm')
    mas = sorted(sub_df['MA'].unique())
    xs = {m: x0 + (x1 - x0) * (i + 0.5) / len(mas) for i, m in enumerate(mas)}
    # 参考线：MA13（当前）与 MA10（最优）
    for m, col, lab in [(13, (110, 90, 60), 'MA13'), (10, (70, 110, 80), 'MA10')]:
        d.line([(px(xs[m]), py(y0)), (px(xs[m]), py(y1))], fill=col, width=S)
    for lab, series in COLS.items():
        s = sub_df[sub_df['标的'] == lab].set_index('MA')[col_name]
        pts = [(xs[m], y1 - (s[m] - lo) / (hi - lo) * (y1 - y0)) for m in mas]
        d.line([(px(a), py(b)) for a, b in pts], fill=series, width=int(2.2 * S), joint='curve')
        for a, b in pts:
            d.ellipse([px(a) - 2 * S, py(b) - 2 * S, px(a) + 2 * S, py(b) + 2 * S], fill=series)
    for m in mas:
        text(xs[m], y1 + 10, f'MA{m}', 10, DIM, 'ma')


text(44, 40, '均线清仓标准：MA8 ~ MA13 逐档', 24, TXT)
text(44, 82, '当前最优配置（两日累计≥4% 且当日≥2% 入场 · 持仓峰值回撤 4% · 0AMV −2.3% 于 14:30 出场 · 1x · 2bp）；绿线＝MA10，黄线＝MA13', 12, (150, 160, 180))

panel((90, 175, 720, 400), '年化收益（10 年）', '2016-11-04 ~ 2026-11-30', '年化', '10年')
panel((820, 175, 1450, 400), '年化收益（近 5 年）', '2021-12-01 ~ 2026-11-30', '年化', '近5年')
panel((90, 500, 720, 660), '最大回撤（10 年）', '越低越好；MA8 太紧、MA13 偏松', '回撤', '10年', ylim=(-18, -8), fmt='{:.0f}%')
panel((820, 500, 1450, 660), '最大回撤（近 5 年）', '', '回撤', '近5年', ylim=(-11, -7), fmt='{:.0f}%')

for i, (lab, c) in enumerate(COLS.items()):
    lx = 90 + i * 150
    d.line([(px(lx), py(438)), (px(lx + 22), py(438))], fill=c, width=int(2.5 * S))
    text(lx + 28, 438, lab, 11, c, 'lm')

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_ma.png'))
img.save(out)
print('saved', out)
