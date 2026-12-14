# -*- coding: utf-8 -*-
"""chart19.py：出场端加 MACD 死叉，到底加不加分。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2
W, H = 1500, 700
BG = (15, 20, 32)
TXT = (232, 236, 244)
DIM = (140, 150, 168)
GRID = (30, 38, 54)
BLUE = (91, 155, 213)
ORANGE = (242, 153, 74)
RED = (214, 74, 74)
FONT = 'C:/Windows/Fonts/msyh.ttc'


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


df = pd.read_csv(os.path.join(DATA, 'macd_exit.csv'))
img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)


def px(x):
    return int(x * S)


def py(y):
    return int(y * S)


def text(x, y, s, sz=11, col=TXT, anchor='la'):
    d.text((px(x), py(y)), s, font=F(sz), fill=col, anchor=anchor)


text(44, 40, '出场端再加一个 MACD 死叉：加不加分', 24, TXT)
text(44, 82, '基准＝MA10 均线止损（其余：两日≥4%且当日≥2% 入场 · 峰值回撤 4% · 0AMV −2.3% 于 14:30 出场 · 1x · 2bp）；柱＝相对基准的年化收益差', 12, (150, 160, 180))

INSTS = ['中证500', '中证1000', '中证2000']
CFGS = [('+ 0AMV 死叉', 'MA{m} + 0AMV死叉', BLUE),
        ('+ 价格死叉', 'MA{m} + 价格死叉', ORANGE),
        ('只用死叉（不要均线）', '只靠 {w}死叉', RED)]


def panel(box, pn, title):
    x0, y0, x1, y1 = box
    text(x0, y0 - 40, title, 15, TXT)
    sub = df[df['期间'] == pn]
    base = {i: sub[(sub['标的'] == i) & (sub['配置'] == 'MA10')]['年化'].iloc[0] for i in INSTS}
    lo, hi = -5.0, 0.8
    for t in [-5, -4, -3, -2, -1, 0]:
        yy = y1 - (t - lo) / (hi - lo) * (y1 - y0)
        d.line([(px(x0 - 8), py(yy)), (px(x1), py(yy))], fill=(70, 82, 104) if t == 0 else GRID,
               width=int(S * (1.4 if t == 0 else 1)))
        text(x0 - 14, yy, f'{t:+d}' if t else '0', 10, DIM, 'rm')
    step = (x1 - x0) / len(INSTS)
    for gi, inst in enumerate(INSTS):
        cx = x0 + step * (gi + 0.5)
        for ci, (lab, key, col) in enumerate(CFGS):
            k = key.format(m=10, w='0AMV') if 'w' in key else key.format(m=10)
            v = sub[(sub['标的'] == inst) & (sub['配置'] == k)]['年化'].iloc[0] - base[inst]
            xx = cx - 54 + ci * 36
            y0_ = y1 - (min(v, 0) - lo) / (hi - lo) * (y1 - y0)
            y1_ = y1 - (max(v, 0) - lo) / (hi - lo) * (y1 - y0)
            ya, yb = sorted((y0_, y1_))
            d.rectangle([px(xx), py(ya), px(xx + 30), py(yb)], fill=col)
            text(xx + 15, y0_ + 4 if v < 0 else y0_ - 3, f'{v:+.2f}', 9, col,
                 'ma' if v < 0 else 'mb')
        text(cx, y1 + 10, inst, 11, DIM, 'ma')


panel((110, 180, 730, 430), '10年', '10 年（2016-11 ~ 2026-11）')
panel((820, 180, 1440, 430), '近5年', '近 5 年（2021-12 ~ 2026-11）')

for ci, (lab, key, col) in enumerate(CFGS):
    lx = 110 + ci * 220
    d.rectangle([px(lx), py(468), px(lx + 12), py(476)], fill=col)
    text(lx + 18, 472, lab, 11, col, 'lm')

text(44, 510, '诊断（中证1000ETF，全样本）：0AMV MACD 死叉 60 次，其后 5 日 −0.60%（胜率 45%）、10 日 −0.28%、20 日 −0.51%；', 12, TXT)
text(44, 534, '对照全样本 5 日 +0.04%——信号是有的，但很弱；ETF 价格死叉 97 次，其后 5 日只有 −0.19%，更弱。', 12, TXT)
text(44, 566, '为什么信号有用、做成规则却没用：① 死叉滞后，等它出来时 4% 峰值止损或破 MA10 基本已经先出场了（死叉出场只分到 4~14 笔）；', 12, (150, 160, 180))
text(44, 590, '② 剩下的那些，多是跌完之后横盘、随后又反弹的形态，多减一次等于卖在坑里；③ 三个标的、两个期间，'+'+0AMV死叉 的差值落在 −1.4 ~ +0.3pp，均值约 −0.3pp。', 12, (150, 160, 180))
text(44, 622, '结论：不加。均线（MA10）已经是更快的那个「死叉」，MACD 只会在它之后补一刀，代价是错过反弹。', 12, (200, 170, 110))

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_macd.png'))
img.save(out)
print('saved', out)
