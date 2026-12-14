# -*- coding: utf-8 -*-
"""chart12.py -> chart_win.png：单日4% vs 两日4%，中证1000 / 中证2000。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2; W, H = 1500, 700
BG = (15, 20, 32); GRID = (34, 42, 60); TXT = (226, 232, 240); DIM = (128, 140, 158)
ORANGE = (247, 178, 103); BLUE = (120, 170, 240); GRAY = (150, 160, 175)

nav = pd.read_csv(os.path.join(DATA, 'nav_win_compare.csv'), header=[0, 1], index_col=0)
nav.index = pd.to_datetime(nav.index)
nav.columns = [f'{a}|{b}' for a, b in nav.columns]
st = pd.read_csv(os.path.join(DATA, 'win_compare.csv'))

img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)
def F(sz, b=False):
    return ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc' if b else r'C:\Windows\Fonts\msyh.ttc', int(sz * S))
def px_(x): return int(round(x * S))
def py_(y): return int(round(y * S))

LO, HI = 0.55, 5.0


def stat(bt, wt):
    a = st[(st['标的'] == bt) & (st['口径'] == wt)].iloc[0]
    if wt == '买入持有':
        return f"{a['年化']:.1f}% 年化 · 回撤 {a['回撤']:.1f}% · 全程满仓"
    return f"{a['年化']:.1f}% 年化 · 回撤 {a['回撤']:.1f}% · Sharpe {a['sharpe']:.2f} · {int(a['笔数'])} 笔"


def draw_panel(box, label, sub, keys, ticks, stats):
    x0, y0, x1, y1 = box
    li, hi_ = np.log10(LO), np.log10(HI)
    def y(v): return y1 - (np.log10(max(v, 1e-6)) - li) / (hi_ - li) * (y1 - y0)
    for t in ticks:
        d.line([(px_(x0), py_(y(t))), (px_(x1), py_(y(t)))], fill=GRID, width=S)
        d.text((px_(x0 - 10), py_(y(t))), f'{t:g}x', font=F(10), fill=DIM, anchor='rm')
    idx = nav.index
    for yr in sorted(set(idx.year)):
        sub_i = np.where(idx.year == yr)[0]
        if len(sub_i) == 0:
            continue
        xx = x0 + (x1 - x0) * sub_i[0] / (len(idx) - 1)
        d.line([(px_(xx), py_(y0)), (px_(xx), py_(y1))], fill=(24, 30, 44), width=S)
        if xx - x0 > 26 and x1 - xx > 26:
            d.text((px_(xx), py_(y1 + 10)), str(yr), font=F(10), fill=DIM, anchor='ma')
    for k, col, wd in keys:
        s = nav[k].dropna()
        xs = x0 + (x1 - x0) * (np.searchsorted(idx.values, s.index.values) / (len(idx) - 1))
        pts = [(px_(a), py_(y(b))) for a, b in zip(xs, s.values)]
        d.line(pts, fill=col, width=int(wd * S), joint='curve')
    d.text((px_(x0), py_(y0 - 44)), label, font=F(16, True), fill=TXT)
    d.text((px_(x0), py_(y0 - 26)), sub, font=F(11), fill=DIM)
    for i, (k, v, col) in enumerate(stats):
        d.text((px_(x0 + 2), py_(y0 + 34 + i * 19)), k, font=F(11), fill=col)
        d.text((px_(x0 + 92), py_(y0 + 34 + i * 19)), v, font=F(11), fill=col)


d.text((px_(56), py_(24)), '阈值同为 4%：只用单日触发 vs 只用两日累计触发', font=F(23, True), fill=TXT)
d.text((px_(56), py_(58)), '同一套出场（峰值回撤 4% + 破 MA13 + 0AMV −2.3%），14:30 当天买入，2bp；窗口 2016-11-04 ~ 2026-11-30；对数轴',
       font=F(12), fill=DIM)

TICKS = [0.6, 0.8, 1.0, 1.3, 1.7, 2.2, 3.0, 4.0]
draw_panel((85, 178, 720, 520), '中证1000ETF（512100）', '前复权，上市以来',
           [('中证1000ETF|仅单日≥4%', BLUE, 2.4), ('中证1000ETF|仅两日累计≥4%', ORANGE, 2.4),
            ('中证1000ETF|买入持有', GRAY, 1.4)],
           TICKS,
           [('仅单日', stat('中证1000ETF', '仅单日≥4%'), BLUE),
            ('仅两日', stat('中证1000ETF', '仅两日累计≥4%'), ORANGE),
            ('买入持有', stat('中证1000ETF', '买入持有'), GRAY)])

draw_panel((805, 178, 1440, 520), '中证2000指数（932000）', 'ETF 2023-09 才有，这里用指数',
           [('中证2000指数|仅单日≥4%', BLUE, 2.4), ('中证2000指数|仅两日累计≥4%', ORANGE, 2.4),
            ('中证2000指数|买入持有', GRAY, 1.4)],
           TICKS,
           [('仅单日', stat('中证2000指数', '仅单日≥4%'), BLUE),
            ('仅两日', stat('中证2000指数', '仅两日累计≥4%'), ORANGE),
            ('买入持有', stat('中证2000指数', '买入持有'), GRAY)])

d.text((px_(56), py_(596)), '差异来源不是「谁抓到大行情」，而是「谁少进错场」：两日口径多做了 25 笔、多持仓约 10 个百分点，多出来的交易平均只有 +1.4%（单日口径 +2.2%），却把回撤放大了 4~5.5pp。',
       font=F(12), fill=(200, 180, 140))
d.text((px_(56), py_(624)), '两个标的结论一致：单日口径收益更高、回撤更小、Sharpe 与 Calmar 都更好；中证2000 上差距更明显（年化 16.0% vs 14.3%，回撤 −12.1% vs −16.3%）。',
       font=F(12), fill=DIM)

img.resize((W, H), Image.LANCZOS).save(str(paths.artifact_path('chart_win.png')))
print('saved')
