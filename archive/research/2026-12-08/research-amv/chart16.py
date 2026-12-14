# -*- coding: utf-8 -*-
"""chart16.py：单边牛 / 单边熊 / 震荡 三种环境下的相对表现。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2
W, H = 1500, 640
BG = (15, 20, 32); TXT = (226, 232, 240); DIM = (128, 140, 162); GRID = (30, 38, 54)
CGRAY = (128, 140, 162); CGREEN = (72, 199, 142)
RED = (233, 96, 96); AMBER = (245, 166, 66)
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


df = pd.read_csv(os.path.join(DATA, 'regime.csv'))
INST = ['中证500ETF', '中证1000ETF', '中证2000指数']
SHORT = {'中证500ETF': '500', '中证1000ETF': '1000', '中证2000指数': '2000'}
REGS = ['单边牛', '单边熊', '震荡']

d.text((px_(44), py_(30)), '三种环境下的相对表现：牛市少赚、熊市大赚、震荡小赚', font=F(24), fill=TXT)
d.text((px_(44), py_(66)), '柱子 = 策略日均收益 − 指数日均收益（bp/日）；环境按标的自身 trailing 60 日涨跌幅切：≥+10% 单边牛、≤−10% 单边熊、其余震荡',
       font=F(11), fill=DIM)


def panel(box, pn):
    x0, y0, x1, y1 = box
    sub = df[df['期间'] == pn]
    lo = -12.0
    hi = 40.0
    for t in [-10, 0, 10, 20, 30, 40]:
        xx = x0 + (t - lo) / (hi - lo) * (x1 - x0)
        d.line([(px_(xx), py_(y0)), (px_(xx), py_(y1))], fill=GRID if t else (70, 80, 100), width=S)
        d.text((px_(xx), py_(y1 + 10)), f'{t:+g}' if t else '0', font=F(10), fill=DIM, anchor='ma')
    n = len(INST) * len(REGS)
    rowh = (y1 - y0) / n
    for i, (inst, reg) in enumerate([(i, r) for r in REGS for i in INST]):
        cy = y0 + (i + 0.5) * rowh
        for j, (cfg, col) in enumerate([('现行', CGRAY), ('两日+2%', CGREEN)]):
            v = sub[(sub['标的'] == inst) & (sub['环境'] == reg) & (sub['口径'] == cfg)]['差额bp']
            if not len(v):
                continue
            v = float(v.iloc[0])
            bh = rowh * 0.34
            ya, yb = (cy - bh, cy) if j == 0 else (cy, cy + bh)
            xa = x0 + (min(v, 0) - lo) / (hi - lo) * (x1 - x0)
            xb = x0 + (max(v, 0) - lo) / (hi - lo) * (x1 - x0)
            d.rectangle([px_(xa), py_(ya + 1), px_(xb), py_(yb - 1)], fill=col)
            d.text((px_(xb + 5) if v >= 0 else px_(xa - 5), py_((ya + yb) / 2)),
                   f'{v:+.0f}', font=F(9), fill=col, anchor='lm' if v >= 0 else 'rm')
        d.text((px_(x0 - 8), py_(cy)), f'{SHORT[inst]} · {reg}', font=F(10), fill=DIM, anchor='rm')
    # 分组分隔
    for k in range(1, len(REGS)):
        yy = y0 + k * len(INST) * rowh
        d.line([(px_(x0), py_(yy)), (px_(x1), py_(yy))], fill=(44, 52, 70), width=S)
    d.text((px_(x0), py_(y0 - 20)), pn, font=F(15), fill=TXT)


panel((210, 150, 720, 470), '10年')
panel((900, 150, 1410, 470), '近5年')

for j, (cfg, col) in enumerate([('现行', CGRAY), ('两日+2%', CGREEN)]):
    lx = 210 + j * 150
    ly = 512
    d.rectangle([px_(lx), py_(ly - 4), px_(lx + 26), py_(ly + 4)], fill=col)
    d.text((px_(lx + 32), py_(ly)), cfg, font=F(11), fill=col, anchor='lm')

d.text((px_(44), py_(556)), '单边牛里日均少赚 1~9bp（500 最少，只有 0.5~2.5bp；1000/2000 是 6~9bp）——这是策略的结构性代价。',
       font=F(11), fill=(150, 160, 180))
d.text((px_(44), py_(580)), '单边熊里日均多赚 15~36bp，震荡里多赚 1~5bp——alpha 几乎全部来自「熊市里不在场」。'
                            '持仓占比：熊 18%~25% / 震荡 24%~31% / 牛 34%~42%。', font=F(11), fill=(150, 160, 180))

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_regime.png'))
img.save(out)
print('saved', out)
