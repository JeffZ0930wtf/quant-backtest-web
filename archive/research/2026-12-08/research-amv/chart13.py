# -*- coding: utf-8 -*-
"""chart13.py -> chart_win5.png：最近5年对比 + 滚动5年稳定性。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
S = 2; W, H = 1500, 720
BG = (15, 20, 32); GRID = (34, 42, 60); TXT = (226, 232, 240); DIM = (128, 140, 158)
ORANGE = (247, 178, 103); BLUE = (120, 170, 240); GRAY = (150, 160, 175); GREEN = (126, 217, 165)

nav = pd.read_csv(os.path.join(DATA, 'nav_win5.csv'), header=[0, 1], index_col=0)
nav.index = pd.to_datetime(nav.index)
nav.columns = [f'{a}|{b}' for a, b in nav.columns]
st = pd.read_csv(os.path.join(DATA, 'win5.csv'))
roll = pd.read_csv(os.path.join(DATA, 'win5_rolling.csv'))

img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)
def F(sz, b=False):
    return ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc' if b else r'C:\Windows\Fonts\msyh.ttc', int(sz * S))
def px_(x): return int(round(x * S))
def py_(y): return int(round(y * S))


def stat(bt, wt):
    a = st[(st['标的'] == bt) & (st['口径'] == wt)].iloc[0]
    if wt == '买入持有':
        return f"{a['年化']:.1f}% 年化 · 回撤 {a['回撤']:.1f}%"
    return f"{a['年化']:.1f}% · 回撤 {a['回撤']:.1f}% · SR {a['sharpe']:.2f} · {int(a['笔数'])} 笔"


def draw_nav(box, label, sub, keys, ticks, stats):
    x0, y0, x1, y1 = box
    vals = pd.concat([nav[k] for k, _, _ in keys]).dropna()
    lo, hi = np.log10(vals.min() * 0.96), np.log10(vals.max() * 1.04)
    def y(v): return y1 - (np.log10(max(v, 1e-6)) - lo) / (hi - lo) * (y1 - y0)
    for t in ticks:
        if not (lo <= np.log10(t) <= hi):
            continue
        d.line([(px_(x0), py_(y(t))), (px_(x1), py_(y(t)))], fill=GRID, width=S)
        d.text((px_(x0 - 10), py_(y(t))), f'{t:g}x', font=F(10), fill=DIM, anchor='rm')
    idx = nav.index
    for yr in sorted(set(idx.year)):
        sub_i = np.where(idx.year == yr)[0]
        if len(sub_i) == 0:
            continue
        xx = x0 + (x1 - x0) * sub_i[0] / (len(idx) - 1)
        d.line([(px_(xx), py_(y0)), (px_(xx), py_(y1))], fill=(24, 30, 44), width=S)
        if xx - x0 > 24 and x1 - xx > 24:
            d.text((px_(xx), py_(y1 + 10)), str(yr)[2:], font=F(10), fill=DIM, anchor='ma')
    for k, col, wd in keys:
        s = nav[k].dropna()
        xs = x0 + (x1 - x0) * (np.searchsorted(idx.values, s.index.values) / (len(idx) - 1))
        pts = [(px_(a), py_(y(b))) for a, b in zip(xs, s.values)]
        d.line(pts, fill=col, width=int(wd * S), joint='curve')
    d.text((px_(x0), py_(y0 - 44)), label, font=F(15, True), fill=TXT)
    d.text((px_(x0), py_(y0 - 26)), sub, font=F(10), fill=DIM)
    for i, (k, v, col) in enumerate(stats):
        d.text((px_(x0 + 4), py_(y1 + 30 + i * 18)), k, font=F(10), fill=col)
        d.text((px_(x0 + 76), py_(y1 + 30 + i * 18)), v, font=F(10), fill=col)


d.text((px_(48), py_(24)), '最近 5 年：收益差距基本消失，但单日口径的回撤优势还在', font=F(22, True), fill=TXT)
d.text((px_(48), py_(56)), '窗口 2021-12-01 ~ 2026-11-30；出场与执行同前（14:30 当天买，峰值 4% / MA13 / −2.3%）；对数轴',
       font=F(12), fill=DIM)

draw_nav((70, 175, 500, 470), '中证1000ETF', '2021-12 ~ 2026-11',
         [('中证1000ETF|仅单日≥4%', BLUE, 2.4), ('中证1000ETF|仅两日累计≥4%', ORANGE, 2.4),
          ('中证1000ETF|买入持有', GRAY, 1.3)],
         [0.8, 0.9, 1.0, 1.15, 1.3, 1.5, 1.7, 1.9],
         [('仅单日', stat('中证1000ETF', '仅单日≥4%'), BLUE),
          ('仅两日', stat('中证1000ETF', '仅两日累计≥4%'), ORANGE),
          ('买入持有', stat('中证1000ETF', '买入持有'), GRAY)])

draw_nav((540, 175, 970, 470), '中证2000指数', '2021-12 ~ 2026-11',
         [('中证2000指数|仅单日≥4%', BLUE, 2.4), ('中证2000指数|仅两日累计≥4%', ORANGE, 2.4),
          ('中证2000指数|买入持有', GRAY, 1.3)],
         [0.8, 1.0, 1.3, 1.7, 2.2, 2.8, 3.6],
         [('仅单日', stat('中证2000指数', '仅单日≥4%'), BLUE),
          ('仅两日', stat('中证2000指数', '仅两日累计≥4%'), ORANGE),
          ('买入持有', stat('中证2000指数', '买入持有'), GRAY)])

# 右：滚动 5 年（每月末 -> 起点 5 年前）年化差
roll = pd.read_csv(os.path.join(DATA, 'roll5.csv'))
roll['终点'] = pd.to_datetime(roll['终点'])
bx0, by0, bx1, by1 = 1040, 175, 1460, 470
d.text((px_(bx0), py_(by0 - 44)), '滚动 5 年年化差（单日 − 两日）', font=F(15, True), fill=TXT)
d.text((px_(bx0), py_(by0 - 26)), '每月末取一个 5 年窗口，共 61 个', font=F(10), fill=DIM)
lim = 4.8
def yy(v): return by1 - (v + lim) / (2 * lim) * (by1 - by0)
for v in (-4, -2, 0, 2, 4):
    d.line([(px_(bx0), py_(yy(v))), (px_(bx1), py_(yy(v)))], fill=(60, 68, 86) if v == 0 else GRID, width=S)
    d.text((px_(bx0 - 8), py_(yy(v))), f'{v:+d}', font=F(9), fill=DIM, anchor='rm')
for yr in (2022, 2023, 2024, 2025, 2026):
    xx = bx0 + (bx1 - bx0) * (pd.Timestamp(f'{yr}-01-01') - pd.Timestamp('2021-11-30')).days / 1827
    if bx0 <= xx <= bx1:
        d.line([(px_(xx), py_(by0)), (px_(xx), py_(by1))], fill=(24, 30, 44), width=S)
        d.text((px_(xx), py_(by1 + 10)), str(yr)[2:], font=F(9), fill=DIM, anchor='ma')
for bt, col in [('中证1000ETF', BLUE), ('中证2000指数', GREEN)]:
    s = roll[roll['标的'] == bt].sort_values('终点')
    pts = [(px_(bx0 + (bx1 - bx0) * (t - pd.Timestamp('2021-11-30')).days / 1827), py_(yy(v)))
           for t, v in zip(s['终点'], s['差'])]
    d.line(pts, fill=col, width=int(2.2 * S), joint='curve')
    d.text((px_(pts[-1][0] - 6), py_(yy(s['差'].iloc[-1]) + 0.35)), f'{s["差"].iloc[-1]:+.1f}',
           font=F(10), fill=col, anchor='ra')
for j, (lab, col) in enumerate([('中证1000', BLUE), ('中证2000', GREEN)]):
    d.rectangle([px_(bx0 + j * 130), py_(by1 + 26), px_(bx0 + 12 + j * 130), py_(by1 + 36)], fill=col)
    d.text((px_(bx0 + 18 + j * 130), py_(by1 + 31)), lab, font=F(10), fill=col, anchor='lm')

d.text((px_(48), py_(590)), '最近 5 年两条曲线几乎重合（1000：12.33% vs 12.81%；2000：18.45% vs 18.74%），单日口径靠 −2.4~−2.6pp 更浅的回撤'
       '拿到更高的 Sharpe/Calmar（1.01/1.28 vs 0.97/1.07）。', font=F(12), fill=(200, 180, 140))
d.text((px_(48), py_(618)), '滚动 61 个 5 年窗口：单日在 1000 上 51/61 胜出（平均 +2.4pp）、2000 上 46/61（平均 +1.6pp）——但优势从 2025 年起快速收窄，'
       '最近几个月已经翻负（−0.5 / −1.3pp）。', font=F(12), fill=DIM)
d.text((px_(48), py_(646)), '结论：去掉两日规则仍然是压回撤的好办法（−12% → −9.6%/−8.6%），但它在最近 5 年已经不贡献收益；把它当「防守选项」而不是「收益选项」。',
       font=F(12), fill=DIM)

img.resize((W, H), Image.LANCZOS).save(str(paths.artifact_path('chart_win5.png')))
print('saved')
