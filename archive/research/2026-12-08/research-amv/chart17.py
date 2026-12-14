# -*- coding: utf-8 -*-
"""chart17.py：0AMV 跌破 0 到底有没有信号 + 四种分仓口径的对比。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2
W, H = 1500, 700
BG = (15, 20, 32)
TXT = (232, 236, 244)
DIM = (140, 150, 168)
GRID = (30, 38, 54)
ORANGE = (242, 153, 74)
BLUE = (91, 155, 213)
GREEN = (76, 175, 120)
RED = (214, 74, 74)
GRAY = (150, 160, 178)
FONT = 'C:/Windows/Fonts/msyh.ttc'


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)

def px(x):
    return int(x * S)


def py(y):
    return int(y * S)


def line(xs, ys, col, w=2):
    d.line([(px(a), py(b)) for a, b in zip(xs, ys)], fill=col, width=int(w * S), joint='curve')


def text(x, y, s, sz=11, col=TXT, anchor='la'):
    d.text((px(x), py(y)), s, font=F(sz), fill=col, anchor=anchor)


# ---------- 左：0AMV 分箱后的后 5 日收益 ----------
text(44, 44, '「0AMV 跌破 0 就减仓」：先看这条边到底有没有预测力', 24, TXT)
text(44, 86, '左＝0AMV 单日涨跌分箱后的中证1000ETF 后 5 日平均收益（2016-11 起）；右＝三种检查口径与基准的对比（10 年，2bp）', 12, (150, 160, 180))
amv = B.load_amv()
pct = (amv.pct_change() * 100).dropna()
px_ = B.load_px('etf512100_qfq')
idx = pct.index.intersection(px_.index)
x = pct.reindex(idx)
fwd5 = (px_['close'].shift(-5) / px_['close'] - 1).reindex(idx) * 100
bins = [-99, -2, -1, 0, 1, 2, 4, 99]
lbl = ['<-2%', '-2~-1', '-1~0', '0~1', '1~2', '2~4', '>4%']
g = pd.cut(x, bins=bins, labels=lbl)
m = fwd5.groupby(g, observed=False).mean()
hit = (fwd5 > 0).groupby(g, observed=False).mean() * 100
cnt = x.groupby(g, observed=False).size()

x0, x1 = 110, 700
y0, y1 = 230, 480
lo, hi = -1.0, 2.6
text(x0 - 46, y0 - 40, '0AMV 单日涨跌 → 中证1000ETF 后 5 日平均收益', 15, TXT)
text(x0 - 46, y0 - 20, '柱内数字＝后 5 日平均收益；柱下＝样本天数 / 后5日胜率', 10, DIM)


def xv_(v):
    return y0 + (hi - v) / (hi - lo) * (y1 - y0)


for v in [-1, 0, 1, 2]:
    d.line([(px(x0), py(xv_(v))), (px(x1), py(xv_(v)))], fill=GRID if v else (70, 82, 104), width=int(S * (1 if v else 1.4)))
    text(x0 - 12, xv_(v), f'{v:+d}%' if v else '0', 10, DIM, 'rm')

n = len(lbl)
bw = (x1 - x0) / n * 0.56
for i, k in enumerate(lbl):
    cx = x0 + (x1 - x0) * (i + 0.5) / n
    v = m[k]
    col = GREEN if v > 0 else RED
    d.rectangle([px(cx - bw / 2), py(min(xv_(v), xv_(0))), px(cx + bw / 2), py(max(xv_(v), xv_(0)))], fill=col)
    if v > 0:
        text(cx, xv_(v) - 4, f'{v:+.2f}', 11, col, 'mb')
    else:
        text(cx, xv_(v) + 4, f'{v:+.2f}', 11, col, 'ma')
    text(cx, y1 + 10, k, 10, DIM, 'ma')
    text(cx, y1 + 26, f'{cnt[k]}天 / {hit[k]:.0f}%', 9, (100, 110, 128), 'ma')

# ---------- 右：四种分仓口径 ----------
df = pd.read_csv(os.path.join(DATA, 'part3.csv'))
sub = df[df['期间'] == '10年']
insts = ['中证500', '中证1000', '中证2000']
cfgs = ['基准（不分仓）', '只查次日', '3 日窗口', '每日检查']
cols = [GRAY, BLUE, ORANGE, GREEN]
gx0, gx1 = 800, 1450
text(gx0, 160, '分仓口径对比（10 年，入场＝两日+2%）', 15, TXT)
text(gx0, 180, '上排＝年化收益，下排＝最大回撤', 10, DIM)

# 年化
ay0, ay1 = 220, 340
text(gx0 - 26, 210, '年化', 10, DIM, 'rm')
for j, lab in enumerate(insts):
    base = gx0 + j * 216
    for i, c in enumerate(cfgs):
        row = sub[(sub['标的'] == lab) & (sub['配置'] == c)].iloc[0]
        xx = base + i * 48
        h = (row['年化'] / 26.0) * (ay1 - ay0)
        d.rectangle([px(xx), py(ay1 - h), px(xx + 40), py(ay1)], fill=cols[i])
        text(xx + 20, ay1 - h - 3, f'{row["年化"]:.1f}', 9, cols[i], 'mb')
    text(base + 96, ay1 + 8, lab, 10, DIM, 'ma')

# 回撤
by0, by1 = 390, 480
text(gx0 - 26, 380, '回撤', 10, DIM, 'rm')
d.line([(px(gx0), py(by0)), (px(gx1), py(by0))], fill=(70, 82, 104), width=S)
for j, lab in enumerate(insts):
    base = gx0 + j * 216
    for i, c in enumerate(cfgs):
        row = sub[(sub['标的'] == lab) & (sub['配置'] == c)].iloc[0]
        xx = base + i * 48
        h = (abs(row['回撤']) / 18.0) * (by1 - by0)
        d.rectangle([px(xx), py(by0), px(xx + 40), py(by0 + h)], fill=cols[i])
        text(xx + 20, by0 + h + 3, f'{row["回撤"]:.1f}', 9, cols[i], 'ma')

for i, c in enumerate(cfgs):
    lx = gx0 + i * 150
    d.rectangle([px(lx), py(600), px(lx + 11), py(608)], fill=cols[i])
    text(lx + 16, 604, c, 11, cols[i], 'lm')

text(60, 630, '上游：0AMV 涨得越多后市越强（>4% 后 5 日 +2.1%）；跌得越多反而是反弹（<-2% 后 5 日 +0.5%）——所以「跌破 0 就减仓」踩在了一条没有方向、'
              '甚至方向相反的边上。', 10, (150, 160, 180))
text(60, 650, '下游：只查次日十年只触发 7~9 次（+4% 之后第二天 0AMV 大多还是正的），几乎是空操作；查得越勤，越像「用收益换波动」。', 10, (150, 160, 180))

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_part.png'))
img.save(out)
print('saved', out)
