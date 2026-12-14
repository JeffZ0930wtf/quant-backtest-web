"""v2 comparison chart (PIL only)."""
import os, math
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
FONTS = ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf', 'C:/Windows/Fonts/simsun.ttc']
FONT = next((f for f in FONTS if os.path.exists(f)), None)
S = 2
W, H = 1600, 1080
BG = (15, 20, 32); GRID = (38, 46, 64); TXT = (200, 210, 224); DIM = (130, 142, 160)
ORANGE = (245, 158, 66); GRAY = (150, 160, 178); BLUE = (95, 143, 214); RED = (232, 92, 92)
GREEN = (108, 196, 140)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


def px_(v):
    return int(v * S)


START = '2016-11-04'
amv = B.load_amv()
px = B.load_px('etf512100_qfq')

CFG = [
    ('V0 原始', dict(use_ma=False, intraday=None, same_day=False)),
    ('V1 +MA13', dict(use_ma=True, intraday=None, same_day=False)),
    ('V1b +14:50', dict(use_ma=True, intraday=None, same_day=True)),
    ('V2 日高2.3', dict(use_ma=True, intraday=2.3, same_day=False)),
    ('V3 峰值2.3', dict(use_ma=True, intraday=2.3, intraday_ref='pos_peak', same_day=False)),
    ('V4 峰值4%', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False)),
    ('V5 峰值4+1450', dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=True)),
]
res = {}
navs = {}
for k, kw in CFG:
    nav, held, tr = run(px, amv, start=START, **kw)
    pf = B.perf(nav, held)
    res[k] = (pf['cagr'] * 100, pf['mdd'] * 100, pf['total'] * 100)
    navs[k] = nav

mas = [5, 8, 10, 13, 20, 30]
ma_r = []
for m in mas:
    nav, held, tr = run(px, amv, use_ma=True, ma=m, intraday=None, same_day=False, start=START)
    pf = B.perf(nav, held)
    ma_r.append((pf['cagr'] * 100, pf['mdd'] * 100))

peaks = [1.5, 2.3, 3.0, 4.0, 5.0, 6.0, 8.0]
pk_r = []
for p0 in peaks:
    nav, held, tr = run(px, amv, use_ma=True, intraday=p0, intraday_ref='pos_peak', same_day=False, start=START)
    pf = B.perf(nav, held)
    pk_r.append((pf['cagr'] * 100, pf['mdd'] * 100))

img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)
d.text((60 * S, 24 * S), '0AMV 策略 v2 · 加均线止损 / 日内回撤止损 / 14:50 当日买入', font=F(30), fill=(240, 244, 250))
d.text((60 * S, 68 * S), '中证1000ETF 512100，2016-11-04 ~ 2026-11-30，双边成本 2bp，收盘出信号、次日开盘成交（14:50 规则按当日收盘价成交）',
       font=F(14), fill=DIM)

# ---------- panel A: nav ----------
bx = (86, 132, 1540, 566)
x0, y0, x1, y1 = bx
lo, hi = 0.9, 3.6
n = len(navs['V0 原始'])
idx = navs['V0 原始'].index
xi = lambda i: x0 + (x1 - x0) * i / (n - 1)
yv = lambda v: y1 - (v - lo) / (hi - lo) * (y1 - y0)
for t in [1.0, 1.5, 2.0, 2.5, 3.0, 3.5]:
    d.line([(px_(x0), px_(yv(t))), (px_(x1), px_(yv(t)))], fill=GRID, width=S)
    d.text((px_(x0 - 10), px_(yv(t))), f'{t:.1f}', font=F(13), fill=DIM, anchor='rm')
for yr in range(2017, 2027):
    t = pd.Timestamp(f'{yr}-01-01')
    if t < idx[0] or t > idx[-1]:
        continue
    i = int(idx.searchsorted(t))
    d.line([(px_(xi(i)), px_(y0)), (px_(xi(i)), px_(y1))], fill=GRID, width=S)
    d.text((px_(xi(i)), px_(y1 + 8)), str(yr), font=F(13), fill=DIM, anchor='ma')
d.line([(px_(x0), px_(y0)), (px_(x0), px_(y1))], fill=GRID, width=S)
d.line([(px_(x0), px_(y1)), (px_(x1), px_(y1))], fill=GRID, width=S)

bh = px['close'][px.index >= pd.Timestamp(START)]
bh = (bh / bh.iloc[0]).reindex(idx).ffill()
series = [('买入持有', bh.values, GRAY, 1.6),
          ('V0 原始', navs['V0 原始'].values, BLUE, 2.0),
          ('V1 +MA13', navs['V1 +MA13'].values, ORANGE, 2.0),
          ('V4 +MA13+峰值4%', navs['V4 峰值4%'].values, GREEN, 2.4)]
for nm, v, col, w in series:
    pts = [(px_(xi(i)), px_(yv(min(max(v[i], lo), hi)))) for i in range(n)]
    d.line(pts, fill=col, width=int(w * S), joint='curve')

ly = 150
for nm, v, col, w in series:
    d.line([(px_(x0 + 18), px_(ly + 7)), (px_(x0 + 58), px_(ly + 7))], fill=col, width=int(w * S))
    tot = (v[-1] / v[0] - 1) * 100
    d.text((px_(x0 + 68), px_(ly)), f'{nm}  {tot:+.0f}%', font=F(15), fill=TXT)
    ly += 26

# ---------- panel B/C/D: bar panels ----------
def bar_panel(box, title, labels, rows, ref=None, ref_txt='', ylim=None, sub=''):
    x0, y0, x1, y1 = box
    d.text((px_(x0), px_(y0 - 40)), title, font=F(15), fill=TXT)
    if sub:
        d.text((px_(x0), px_(y0 - 22)), sub, font=F(11), fill=(170, 150, 100))
    vals = [r[0] for r in rows]
    lo = min(0.0, min(vals) - 2) if ylim is None else ylim[0]
    hi = (max(vals) + 4) if ylim is None else ylim[1]
    yv = lambda v: y1 - (v - lo) / (hi - lo) * (y1 - y0)
    for t in ([0, 5, 10, 15] if hi <= 17 else [0, 5, 10, 15, 20]):
        if lo <= t <= hi:
            d.line([(px_(x0 - 6), px_(yv(t))), (px_(x1), px_(yv(t)))], fill=GRID, width=S)
            d.text((px_(x0 - 12), px_(yv(t))), f'{t}%', font=F(12), fill=DIM, anchor='rm')
    if ref is not None:
        d.line([(px_(x0 - 6), px_(yv(ref))), (px_(x1), px_(yv(ref)))], fill=(120, 100, 60), width=S)
    m = len(rows)
    step = (x1 - x0) / m
    bw = step * 0.54
    for i, (v, mdd) in enumerate(rows):
        cx = x0 + step * (i + 0.5)
        if v < 0:
            col = RED
        elif ref is not None and v >= ref + 0.01:
            col = GREEN
        else:
            col = ORANGE
        top, bot = yv(max(v, 0)), yv(min(v, 0))
        d.rectangle([px_(cx - bw / 2), px_(top), px_(cx + bw / 2), px_(bot)], fill=col)
        d.text((px_(cx), px_(top - 6)), f'{v:+.1f}%', font=F(12), fill=col, anchor='mb')
        d.text((px_(cx), px_(y1 + 8)), labels[i], font=F(11), fill=TXT, anchor='ma')
        d.text((px_(cx), px_(y1 + 26)), f'回撤{mdd:.0f}%', font=F(10), fill=(190, 110, 110), anchor='ma')


bar_panel((150, 668, 560, 972), '逐条叠加（年化收益；柱下为最大回撤）',
          ['V0', 'V1', 'V1b', 'V2', 'V3', 'V4', 'V5'],
          [(res[k][0], res[k][1]) for k, _ in CFG])
d.text((px_(150), px_(1010)), 'V0 原始 | V1 +MA13 | V1b +MA13+14:50 | V2 日高2.3% | V3 峰值2.3% | V4 峰值4% | V5 峰值4%+14:50',
       font=F(10), fill=(110, 120, 138))

bar_panel((650, 668, 1010, 972), 'MA 长度扫描（仅均线止损）',
          [f'MA{m}' for m in mas], ma_r, ref=res['V1 +MA13'][0],
          sub='黄线 = 用户设定 MA13（年化 11.6%）')

bar_panel((1100, 668, 1500, 972), '持仓峰值回撤止损幅度扫描',
          [f'{p:g}%' for p in peaks], pk_r, ref=res['V1 +MA13'][0],
          sub='黄线 = 不加峰值止损（MA13 单独，年化 11.6%）')

d.text((60 * S, 1032 * S), '注：V2「日高」= 当日最高价回撤 2.3% 即止损（用户字面口径），因 2% 级别日波动下误触发率过高而失效；'
                           '峰值止损 = 持仓期最高价回撤。所有参数均在同一段历史上挑选，属样本内。', font=F(11), fill=(110, 120, 138))
img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_v2.png'))
img.save(out)
print('saved', out)
