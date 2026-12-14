# -*- coding: utf-8 -*-
"""chart14.py：两日累计 + 当日门槛 —— 门槛扫描与被剔除交易。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2
W, H = 1500, 700
BG = (15, 20, 32); TXT = (226, 232, 240); DIM = (128, 140, 162)
GRID = (30, 38, 54)
C10 = (94, 168, 255); C20 = (72, 199, 142); ORANGE = (245, 166, 66); RED = (233, 96, 96)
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


def dash_line(pts, fill, width=2 * S, on=7, off=5):
    for i in range(len(pts) - 1):
        (xa, ya), (xb, yb) = pts[i], pts[i + 1]
        seg = ((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5
        if seg == 0:
            continue
        ux, uy = (xb - xa) / seg, (yb - ya) / seg
        t = 0.0
        while t < seg:
            t2 = min(t + on, seg)
            d.line([(px_(xa + ux * t), py_(ya + uy * t)),
                    (px_(xa + ux * t2), py_(ya + uy * t2))], fill=fill, width=width)
            t = t2 + off


d.text((px_(44), py_(32)), '两日累计 ≥4% 再加一个「当日门槛」：2% 处四项指标同时见顶',
       font=F(24), fill=TXT)
d.text((px_(44), py_(68)), '中证1000ETF 512100 / 中证2000指数；累计阈值 4% 不变，只要求两日信号当天 0AMV 也涨够一定幅度；'
                           '其余规则同 V4（峰值回撤 4% / 破 MA13 / −2.3% 于 14:30 当日出场），2bp',
       font=F(11), fill=DIM)

df = pd.read_csv(os.path.join(DATA, 'floor2d.csv'))
df['floor'] = df['口径'].str.extract(r'≥([\d.]+)%').astype(float)
scan = df[df['floor'] >= 0].copy()

LINES = [('中证1000ETF', '全期', C10, False, '1000 全期'),
         ('中证1000ETF', '近5年', C10, True, '1000 近5年'),
         ('中证2000指数', '全期', C20, False, '2000 全期'),
         ('中证2000指数', '近5年', C20, True, '2000 近5年')]


def panel(box, title, sub, unit, lo, hi, ticks):
    x0, y0, x1, y1 = box
    d.text((px_(x0), py_(y0 - 44)), title, font=F(15), fill=TXT)
    d.text((px_(x0), py_(y0 - 26)), sub, font=F(10), fill=DIM)
    for t in ticks:
        yy = y1 - (t - lo) / (hi - lo) * (y1 - y0)
        d.line([(px_(x0), py_(yy)), (px_(x1), py_(yy))], fill=GRID, width=S)
        d.text((px_(x0 - 8), py_(yy)), f'{t:g}{unit}', font=F(10), fill=DIM, anchor='rm')
    d.line([(px_(x0), py_(y1)), (px_(x1), py_(y1))], fill=(52, 62, 84), width=S)

    def X(v):
        return x0 + v / 3.5 * (x1 - x0)

    def Y(v):
        return y1 - (v - lo) / (hi - lo) * (y1 - y0)

    for t in [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5]:
        d.text((px_(X(t)), py_(y1 + 10)), f'{t:g}%', font=F(10), fill=DIM, anchor='ma')
    d.line([(px_(X(2.0)), py_(y0)), (px_(X(2.0)), py_(y1))], fill=(84, 72, 46), width=S)
    return X, Y


for box, col, title, sub, unit, rng, ticks in [
        ((80, 160, 560, 520), 'cagr', '年化收益', '每条线在 2% 处都是最高点', '%', (11, 27),
         [12, 15, 18, 21, 24, 27]),
        ((620, 160, 1080, 520), 'mdd', '最大回撤', '负值越靠上越浅', '%', (-19, -8),
         [-9, -12, -15, -18])]:
    X, Y = panel(box, title, sub, unit, *rng, ticks)
    for label, per, c, dashed, name in LINES:
        s = scan[(scan['标的'] == label) & (scan['期间'] == per)].sort_values('floor')
        pts = [(X(f), Y(v)) for f, v in zip(s['floor'], s[col])]
        if dashed:
            dash_line(pts, c)
        else:
            d.line([(px_(a), py_(b)) for a, b in pts], fill=c, width=2 * S)
        for a, b in pts:
            d.ellipse([px_(a - 2.5), py_(b - 2.5), px_(a + 2.5), py_(b + 2.5)], fill=c)

# 图例（放在面板 A 内左上）
lx, ly = 92, 178
for i, (label, per, c, dashed, name) in enumerate(LINES):
    cx = lx + (i % 2) * 150
    cy = ly + (i // 2) * 20
    if dashed:
        dash_line([(cx, cy), (cx + 22, cy)], c, width=2 * S, on=4, off=3)
    else:
        d.line([(px_(cx), py_(cy)), (px_(cx + 22), py_(cy))], fill=c, width=2 * S)
    d.text((px_(cx + 28), py_(cy)), name, font=F(10), fill=c)

# --- 面板 C：被门槛剔除的交易 ---
amv = B.load_amv()
pct = amv.pct_change() * 100.0
two = pct + pct.shift(1)
extra = (two >= 4.0) & (pct >= 2.0)
px = B.load_px('etf512100_qfq')
base = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True,
            x_same_day=True, cost_bps=2.0, start='2016-11-04', end='2026-11-30')
_, _, t1 = run(px, amv, e1=4.0, e2=4.0, **base)
_, _, t2 = run(px, amv, e1=4.0, e2=99.0, ent_extra=extra, **base)
drop = t1[~t1['entry_date'].isin(t2['entry_date'])].reset_index(drop=True)

x0, y0, x1, y1 = 1140, 160, 1460, 520
d.text((px_(x0), py_(y0 - 44)), '被门槛剔除的 11 笔（中证1000）', font=F(15), fill=TXT)
d.text((px_(x0), py_(y0 - 26)),
       f'均值 {drop["ret"].mean()*100:+.2f}%   胜率 {(drop["ret"]>0).mean()*100:.0f}%   合计 {drop["ret"].sum()*100:+.1f}%',
       font=F(10), fill=DIM)
lo, hi = -6.0, 5.0
for t in [-4, -2, 0, 2, 4]:
    yy = y1 - (t - lo) / (hi - lo) * (y1 - y0)
    d.line([(px_(x0), py_(yy)), (px_(x1), py_(yy))], fill=GRID, width=S)
    d.text((px_(x0 - 8), py_(yy)), f'{t:+g}%', font=F(10), fill=DIM, anchor='rm')
zero = y1 - (0 - lo) / (hi - lo) * (y1 - y0)
for i, r in enumerate(drop['ret']):
    cx = x0 + 14 + i * (x1 - x0 - 20) / len(drop)
    v = r * 100
    yy = y1 - (v - lo) / (hi - lo) * (y1 - y0)
    ya, yb = sorted((zero, yy))
    d.rectangle([px_(cx - 5), py_(ya), px_(cx + 5), py_(yb)], fill=C20 if v >= 0 else RED)
    d.text((px_(cx), py_(y1 + 10)), str(drop['entry_date'][i].year)[2:], font=F(9), fill=DIM, anchor='ma')
d.text((px_(x0), py_(y1 + 34)), '9 笔亏钱：多是「前一日已涨 2~3%、当日只涨零点几」的凑数信号。', font=F(10), fill=DIM)
d.text((px_(x0), py_(y1 + 54)), '门槛不改变任何一笔进场时机，只是不再做这些交易。', font=F(10), fill=DIM)

d.text((px_(44), py_(600)), '门槛含义：两日累计 ≥4% 的信号当天，0AMV 自身涨幅的最低要求。门槛 0% 与现行「单日或两日」规则完全等价（85 笔），'
                            '可作为口径自检。', font=F(10), fill=(120, 130, 150))
d.text((px_(44), py_(622)), '提醒：这仍是在同一段历史上的参数搜索；2.0 附近的平顶（1.0~2.5 都不差）比峰值本身更值得信。',
       font=F(10), fill=(120, 130, 150))

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_floor2d.png'))
img.save(out)
print('saved', out)
