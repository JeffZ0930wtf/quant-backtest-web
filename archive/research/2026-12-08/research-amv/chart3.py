"""第三轮试验配图：3日窗口 / 保本止损 / 强度自适应（PIL only）。"""
import os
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
W, H = 1600, 700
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
pct = amv.pct_change() * 100
p2 = pct + pct.shift(1)
p3 = pct + pct.shift(1) + pct.shift(2)

V4 = dict(use_ma=True, intraday=4.0, intraday_ref='pos_peak', same_day=False)
nav4, held4, tr4 = run(px, amv, start=START, **V4)
base = B.perf(nav4, held4)

# --- 1) 3 日窗口：按触发窗口拆交易质量
nav3, held3, tr3 = run(px, amv, start=START, use3=True, **V4)
rows = []
for _, r in tr3.iterrows():
    e = pd.Timestamp(r['entry_date'])
    gi = amv.index.get_indexer([e])[0]
    if gi <= 2:
        continue
    s1, s2 = pct.iloc[gi - 1], p2.iloc[gi - 1]
    kind = 1 if s1 >= 4 else (2 if s2 >= 4 else 3)
    rows.append((kind, r['ret'] * 100))
d3 = pd.DataFrame(rows, columns=['kind', 'ret'])
g3 = d3.groupby('kind')['ret'].agg(['size', 'mean', lambda x: (x > 0).mean() * 100])
g3.columns = ['n', 'avg', 'win']

# --- 2) 强度四分位：最���浮亏 vs 单笔收益
trs = tr4.copy()
trs['str'] = pd.to_numeric(trs['str'], errors='coerce')
maes = []
for _, r in trs.iterrows():
    i = px.index.get_loc(pd.Timestamp(r['entry_date']))
    j = px.index.get_loc(pd.Timestamp(r['exit_date']))
    maes.append((px['low'].iloc[i:j + 1].min() / r['entry_px'] - 1) * 100)
trs['mae'] = maes
q = pd.qcut(trs['str'], 4, duplicates='drop')
gq = trs.groupby(q, observed=True).agg(strm=('str', 'mean'), mae=('mae', 'mean'),
                                       ret=('ret', lambda x: x.mean() * 100), n=('ret', 'size'))

# --- 3) 强度自适应止损
ks = [-1.5, -1.0, -0.5, 0.0, 0.5, 0.75, 1.0, 1.5, 2.0]
kc = []
for k in ks:
    nav, held, tr = run(px, amv, start=START, dyn_k=k, **V4)
    kc.append(B.perf(nav, held)['cagr'] * 100)

# --- 4) 保本止损
be = {}
for name, kw in [('无保本', dict(**V4)),
                 ('保本·盘中', dict(breakeven='intraday', **V4)),
                 ('保本·收盘', dict(breakeven='eod', **V4))]:
    nav, held, tr = run(px, amv, start=START, **kw)
    pf = B.perf(nav, held)
    be[name] = (pf['cagr'] * 100, len(tr))

img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)
d.text((px_(40), px_(24)), '0AMV 策略第三轮试验：3 日窗口 / 保本止损 / 强度自适应止损', font=F(26), fill=TXT)
d.text((px_(40), px_(62)), '基准 V4 = 0AMV≥+4% 进场 + MA13 止损 + 持仓峰值回撤 4% 止损；中证1000ETF 512100，2016-11-04 起，2bp',
       font=F(13), fill=DIM)


def frame(box, title, ylim, sub='', ticks=None):
    x0, y0, x1, y1 = box
    d.text((px_(x0), px_(y0 - 42)), title, font=F(15), fill=TXT)
    if sub:
        d.text((px_(x0), px_(y0 - 24)), sub, font=F(11), fill=DIM)
    lo, hi = ylim
    for v in (ticks if ticks else np.linspace(lo, hi, 5)):
        y = y1 - (v - lo) / (hi - lo) * (y1 - y0)
        d.line([(px_(x0), px_(y)), (px_(x1), px_(y))], fill=GRID, width=S)
        if abs(v) > 1e-9:
            d.text((px_(x0 - 8), px_(y)), f'{v:+.0f}%' if hi > 20 else f'{v:+.0f}%', font=F(11), fill=DIM, anchor='rm')
    d.line([(px_(x0), px_(y1 - (0 - lo) / (hi - lo) * (y1 - y0))), (px_(x1), px_(y1 - (0 - lo) / (hi - lo) * (y1 - y0)))],
           fill=(70, 80, 100), width=S)
    return x0, y0, x1, y1


# ===== A: 3 日窗口交易质量
ax0, ay0, ax1, ay1 = frame((70, 175, 530, 595), '① 3 日窗口新增的交易是负期望', (-8, 12),
                           '按触发窗口拆 V4+3日 的 109 笔交易；柱=单笔均值，灰字=笔数/胜率',
                           ticks=[-6, -3, 0, 3, 6, 9, 12])
cw = (ax1 - ax0) / 3
for i, kind in enumerate([1, 2, 3]):
    n, avg, win = g3.loc[kind, ['n', 'avg', 'win']]
    cxs = ax0 + cw * (i + 0.5)
    yv = ay1 - (avg + 8) / 20 * (ay1 - ay0)
    y0v = ay1 - (0 + 8) / 20 * (ay1 - ay0)
    col = GREEN if avg > 0 else RED
    d.rectangle([px_(cxs - 38), px_(min(yv, y0v)), px_(cxs + 38), px_(max(yv, y0v))], fill=col)
    d.text((px_(cxs), px_(yv - 6 if avg > 0 else yv + 20)), f'{avg:+.2f}%', font=F(13),
           fill=col, anchor='mb' if avg > 0 else 'ma')
    d.text((px_(cxs), px_(ay0 + 12)), f'{["1日","2日","3日"][i]}累计', font=F(13), fill=TXT, anchor='ma')
    d.text((px_(cxs), px_(ay0 + 34)), f'{int(n)} 笔 · 胜率 {win:.0f}%', font=F(11), fill=DIM, anchor='ma')

# ===== B: 强度四分位
bx0, by0, bx1, by1 = frame((600, 175, 1010, 595), '② 强度不预测「亏多深」，只预测「赚多少」',
                           (-8, 12), '85 笔按入场强度分四组；红柱=平均最大浮亏，橙柱=单笔均值',
                           ticks=[-6, -3, 0, 3, 6, 9, 12])
cw = (bx1 - bx0) / 4
for i, (idx, row) in enumerate(gq.iterrows()):
    cxs = bx0 + cw * (i + 0.5)
    y0v = by1 - (0 + 8) / 20 * (by1 - by0)
    ym = by1 - (row['mae'] + 8) / 20 * (by1 - by0)
    yr = by1 - (row['ret'] + 8) / 20 * (by1 - by0)
    d.rectangle([px_(cxs - 30), px_(min(ym, y0v)), px_(cxs - 2), px_(max(ym, y0v))], fill=(190, 80, 80))
    d.rectangle([px_(cxs + 2), px_(min(yr, y0v)), px_(cxs + 30), px_(max(yr, y0v))], fill=ORANGE)
    d.text((px_(cxs - 16), px_(ym + 4)), f'{row["mae"]:.1f}%', font=F(10), fill=(220, 140, 140), anchor='ma')
    d.text((px_(cxs + 16), px_(yr - 4)), f'{row["ret"]:+.1f}%', font=F(10), fill=ORANGE, anchor='mb')
    d.text((px_(cxs), px_(by0 + 12)), f'Q{i+1} · {row["strm"]:.1f}%', font=F(12), fill=TXT, anchor='ma')

# ===== C: dyn_k 曲线
cx0, cy0, cx1, cy1 = frame((1080, 175, 1530, 595), '③ 按强度调止损：两个方向都不如固定 4%',
                           (8, 15), 'k>0 越强越松，k<0 越强越紧；黄线=固定 4%（13.42%）',
                           ticks=[8, 10, 12, 14])
def cx_(k):
    return cx0 + (k + 1.5) / 3.5 * (cx1 - cx0)
def cy_(v):
    return cy1 - (v - 8) / 7 * (cy1 - cy0)
d.line([(px_(cx0), px_(cy_(base['cagr'] * 100))), (px_(cx1), px_(cy_(base['cagr'] * 100)))],
       fill=(120, 100, 60), width=S)
pts = [(px_(cx_(k)), px_(cy_(v))) for k, v in zip(ks, kc)]
d.line(pts, fill=BLUE, width=2 * S)
for k, v in zip(ks, kc):
    d.ellipse([px_(cx_(k) - 3), px_(cy_(v) - 3), px_(cx_(k) + 3), px_(cy_(v) + 3)], fill=BLUE)
    d.text((px_(cx_(k)), px_(cy_(v) - 8)), f'{v:.1f}', font=F(10), fill=BLUE, anchor='mb')
for k in [-1.5, 0, 1.5]:
    d.text((px_(cx_(k)), px_(cy1 + 12)), f'{k:+.1f}', font=F(11), fill=DIM, anchor='ma')
d.text((px_((cx0 + cx1) / 2), px_(cy1 + 32)), 'k（止损幅度对强度的敏感度）', font=F(11), fill=DIM, anchor='ma')

# ===== D: 保本止损（文字说明）
d.text((px_(40), px_(620)), '④ 保本止损：', font=F(13), fill=TXT)
txt = '盘中碰成本价即卖 → 266 笔全部「保本」出场、持仓占比 0%、年化 -1.1%（等于开仓即平仓）；'
txt2 = '收盘仍亏才卖 → 年化 11.2%、回撤 -15.1%，比不保本（13.4%）低 2.2pp'
d.text((px_(40), px_(642)), txt, font=F(12), fill=(230, 150, 150))
d.text((px_(40), px_(664)), txt2, font=F(12), fill=DIM)

out = str(paths.artifact_path('chart_v3.png'))
img = img.resize((W, H), Image.LANCZOS)
img.save(out)
print('saved', out)
print(g3.round(2).to_string())
print(gq.round(2).to_string())
