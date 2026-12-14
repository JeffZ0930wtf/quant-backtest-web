# -*- coding: utf-8 -*-
"""chart11.py -> chart_entrygrid.png：入场阈值 × 窗口网格（当天 14:30 买入）。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2; W, H = 1500, 640
BG = (15, 20, 32); GRID = (34, 42, 60); TXT = (226, 232, 240); DIM = (128, 140, 158)
ORANGE = (247, 178, 103); GREEN = (126, 217, 165); BLUE = (120, 170, 240); RED = (233, 106, 106)

df = pd.read_csv(os.path.join(DATA, 'entry_grid.csv'))
img = Image.new('RGB', (W * S, H * S), BG); d = ImageDraw.Draw(img)
def F(sz, b=False):
    return ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc' if b else r'C:\Windows\Fonts\msyh.ttc', int(sz * S))
def px_(x): return int(round(x * S))
def py_(y): return int(round(y * S))

d.text((px_(56), py_(26)), '入场阈值 × 累计窗口：4.0% 就是最优点，三个口径在这一带同时见顶', font=F(23, True), fill=TXT)
d.text((px_(56), py_(60)), '买入统一改为「信号当日 14:30 后出现即当天收盘价买入」；出场固定为峰值回撤 4% + 破 MA13 + 0AMV −2.3%（14:30 当日）；2bp。横轴 = 入场阈值，竖线 = 当前 4.0%',
       font=F(12), fill=DIM)

series = [(1, '仅单日涨幅', BLUE), (2, '仅两日累计', ORANGE), (0, '单日 或 两日累计（现行）', GREEN)]


def panel(box, key, title, lo, hi, fmt, ticks):
    x0, y0, x1, y1 = box
    def xv(t): return x0 + (t - 3.5) / (5.0 - 3.5) * (x1 - x0)
    def yv(v): return y1 - (v - lo) / (hi - lo) * (y1 - y0)
    for v in ticks:
        d.line([(px_(x0), py_(yv(v))), (px_(x1), py_(yv(v)))], fill=GRID, width=S)
        d.text((px_(x0 - 10), py_(yv(v))), fmt(v), font=F(10), fill=DIM, anchor='rm')
    d.line([(px_(xv(4.0)), py_(y0)), (px_(xv(4.0)), py_(y1))], fill=(70, 80, 100), width=S)
    for t in (3.5, 4.0, 4.5, 5.0):
        d.text((px_(xv(t)), py_(y1 + 10)), f'{t:.1f}%', font=F(10), fill=DIM, anchor='ma')
    for win, lab, col in series:
        s = df[df.win == win].sort_values('thr')
        pts = [(px_(xv(t)), py_(yv(v))) for t, v in zip(s['thr'], s[key])]
        d.line(pts, fill=col, width=int(2.4 * S), joint='curve')
        for x_, y_ in pts:
            d.ellipse([x_ - 2.4 * S, y_ - 2.4 * S, x_ + 2.4 * S, y_ + 2.4 * S], fill=col)
    d.text((px_(x0), py_(y0 - 34)), title, font=F(15), fill=TXT)


panel((90, 150, 720, 500), 'cagr', '年化收益', 9.0, 14.5, lambda v: f'{v:.0f}%', [9, 10, 11, 12, 13, 14])
panel((820, 150, 1450, 500), 'mdd', '最大回撤', -22.5, -10.0, lambda v: f'{v:.0f}%', [-10, -13, -16, -19, -22])

for i, (win, lab, col) in enumerate(series):
    d.rectangle([px_(90 + i * 260), py_(528), px_(102 + i * 260), py_(538)], fill=col)
    d.text((px_(108 + i * 260), py_(533)), lab, font=F(11), fill=col, anchor='lm')

best = df[(df.win == 0) & (df.thr == 4.0)].iloc[0]
only1 = df[(df.win == 1) & (df.thr == 4.0)].iloc[0]
d.text((px_(56), py_(570)), f'4.0% 三口径：现行 OR 年化 {best["cagr"]:.1f}%、回撤 {best["mdd"]:.1f}%、Calmar {best["calmar"]:.2f}、{int(best["n"])} 笔；'
       f'仅单日 {only1["cagr"]:.1f}%、回撤 {only1["mdd"]:.1f}%、Calmar {only1["calmar"]:.2f}、{int(only1["n"])} 笔。', font=F(12), fill=(200, 180, 140))
d.text((px_(56), py_(598)), '两日累计单独使用全线更差（10.0%~11.7%、回撤更深）：它把「两天凑够 4%」的温吞行情也算了进来。阈值 >4.5% 后三个口径一起衰减（交易次数掉到 36~68 笔）。',
       font=F(12), fill=DIM)

img.resize((W, H), Image.LANCZOS).save(str(paths.artifact_path('chart_entrygrid.png')))
print('saved')
