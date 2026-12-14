# -*- coding: utf-8 -*-
"""chart20.py：空仓期改持红利低波（H20269）的效果。"""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B
from backtest2 import run


def blend(nav, held, idx, rb):
    """持仓日用策略日收益，空仓日用红利低波；买入当日先吃红利低波再付成本。"""
    nav = pd.Series(nav, index=idx)
    rs = nav.pct_change().fillna(0).values
    hs = pd.Series(held, index=idx).values
    out = np.ones(len(idx))
    for t in range(1, len(idx)):
        if hs[t] and not hs[t - 1]:
            out[t] = out[t - 1] * (1 + rb[t]) * (1 + rs[t])
        elif hs[t]:
            out[t] = out[t - 1] * (1 + rs[t])
        elif hs[t - 1]:
            out[t] = out[t - 1] * (1 + rs[t])
        else:
            out[t] = out[t - 1] * (1 + rb[t])
    return pd.Series(out, index=idx)

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
FONT = 'C:/Windows/Fonts/msyh.ttc'
S = 2
BG = (13, 17, 26)
TXT = (226, 232, 240)
DIM = (120, 130, 148)
GRID = (30, 36, 50)
BLUE, ORANGE, GREEN, GRAY, RED = (90, 150, 240), (245, 165, 65), (80, 200, 140), (140, 148, 162), (235, 100, 110)

W, H = 1500, 700
img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


def px(x):
    return int(round(x * S))


def py(y):
    return int(round(y * S))


amv = B.load_amv()
pct = amv.pct_change() * 100.0
two = pct + pct.shift(1)
f2 = (two >= 4.0) & (pct >= 2.0)
K = dict(e1=4.0, e2=99.0, ent_extra=f2, x_amv=-2.3, ma=10, use_ma=True, intraday=4.0,
         intraday_ref='pos_peak', same_day=True, x_same_day=True, cost_bps=2.0)
div = pd.read_csv(os.path.join(DATA, 'divlow_tr.csv'), parse_dates=['date']).set_index('date')['close']

# ---------- 数据 ----------
st, en = '2016-11-04', '2026-11-30'
px1000 = B.load_px('etf512100_qfq')
nav1, held1, tr1 = run(px1000, amv, start=st, end=en, **K)
idx = px1000.loc[st:en].index
rb = div.reindex(idx).ffill().pct_change().fillna(0.0).values
n_pure = pd.Series(nav1, index=idx)
n_mix = blend(nav1, held1, idx, rb)
n_div = (1 + pd.Series(rb, index=idx)).cumprod()

rows = []
for name, lab in [('etf510500', '中证500'), ('etf512100_qfq', '中证1000'), ('idx2000', '中证2000')]:
    p = B.load_px(name)
    for st0, en0, pn in [(st, en, '10年'), ('2021-12-01', en, '近5年')]:
        nv, hd, _ = run(p, amv, start=st0, end=en0, **K)
        ix = p.loc[st0:en0].index
        r = div.reindex(ix).ffill().pct_change().fillna(0.0).values
        a = B.perf(pd.Series(nv, index=ix), pd.Series(hd, index=ix) > 0)
        b = B.perf(blend(nv, hd, ix, r), pd.Series(np.ones(len(ix)), index=ix) > 0)
        rows.append((lab, pn, a['cagr'] * 100, a['mdd'] * 100, b['cagr'] * 100, b['mdd'] * 100))

# ---------- 面板 A：净值 ----------
ax0, ay0, ax1, ay1 = 70, 120, 720, 470
lo = np.log10(min(n_pure.min(), n_div.min()) * 0.95)
hi = np.log10(max(n_pure.max(), n_mix.max()) * 1.05)


def ay(v):
    return ay1 - (np.log10(v) - lo) / (hi - lo) * (ay1 - ay0)


d.text((px(ax0), py(ay0 - 44)), '中证1000ETF：空仓期改持红利低波（10 年，对数轴）', font=F(15), fill=TXT)
for v in [0.5, 1, 2, 3, 5, 10]:
    if lo <= np.log10(v) <= hi:
        d.line([(px(ax0), py(ay(v))), (px(ax1), py(ay(v)))], fill=GRID, width=S)
        d.text((px(ax0 - 8), py(ay(v))), f'{v:g}', font=F(10), fill=DIM, anchor='rm')
for ser, col in [(n_pure, BLUE), (n_mix, ORANGE), (n_div, GRAY)]:
    pts = [(px(ax0 + (ax1 - ax0) * i / (len(ser) - 1)), py(ay(v))) for i, v in enumerate(ser.values)]
    d.line(pts, fill=col, width=int(2 * S), joint='curve')
for i, (ser, col, lab) in enumerate([(n_pure, BLUE, '纯策略（空仓吃现金 0）'),
                                    (n_mix, ORANGE, '空仓买红利低波'),
                                    (n_div, GRAY, '全程红利低波')]):
    yy = ay0 + 14 + i * 20
    d.rectangle([px(ax0 + 6), py(yy - 5), px(ax0 + 24), py(yy + 3)], fill=col)
    d.text((px(ax0 + 30), py(yy - 1)), f'{lab}  {(ser.iloc[-1] - 1) * 100:+.0f}%', font=F(11), fill=col, anchor='lm')
d.text((px(ax0), py(ay1 + 12)), '2016-11', font=F(10), fill=DIM)
d.text((px(ax1), py(ay1 + 12)), '2026-11', font=F(10), fill=DIM, anchor='ra')

# ---------- 面板 B：年化 / 回撤 ----------
bx0, by0, bx1, by1 = 790, 120, 1450, 470
d.text((px(bx0), py(by0 - 44)), '三个标的：纯策略 vs 空仓买红利低波', font=F(15), fill=TXT)
d.text((px(bx0), py(by0 - 26)), '柱=年化收益；柱下红字=最大回撤（纯策略 → 混合）', font=F(11), fill=DIM)
for k, (lab, col) in enumerate([('纯策略', BLUE), ('空仓买红利低波', ORANGE)]):
    lx = bx0 + 470 + k * 108
    d.rectangle([px(lx), py(by0 - 31), px(lx + 16), py(by0 - 23)], fill=col)
    d.text((px(lx + 21), py(by0 - 27)), lab, font=F(10), fill=col, anchor='lm')
sub = [r for r in rows if r[1] == '10年']
gmax = max(max(r[2], r[4]) for r in sub)
byt = by1 - 40


def by(v):
    return byt - v / (gmax * 1.45) * (byt - by0)


for t in [0, 5, 10, 15, 20, 25, 30]:
    if t <= gmax * 1.45:
        d.line([(px(bx0), py(by(t))), (px(bx1), py(by(t)))], fill=GRID, width=S)
        d.text((px(bx0 - 8), py(by(t))), f'{t}%', font=F(10), fill=DIM, anchor='rm')
bw = 46
for i, (lab, pn, c_pure, m_pure, c_mix, m_mix) in enumerate(sub):
    cx = bx0 + 62 + i * 205
    for j, (c, col) in enumerate([(c_pure, BLUE), (c_mix, ORANGE)]):
        x = cx + j * 74
        d.rectangle([px(x), py(by(c)), px(x + bw), py(by(0))], fill=col)
        d.text((px(x + bw / 2), py(by(c) - 9)), f'{c:.1f}%', font=F(10), fill=col, anchor='mb')
    d.text((px(cx + bw + 14), py(byt + 14)), lab, font=F(11), fill=TXT, anchor='ma')
    d.text((px(cx + bw + 14), py(byt + 34)), f'回撤 {m_pure:.0f}% → {m_mix:.0f}%', font=F(10), fill=RED, anchor='ma')

d.text((px(60), py(520)), '十年：空仓期红利低波日均只有 +0.007%（折年 +0.4%），因为空仓期正好覆盖熊市——它没能提供「等待收益」，'
                          '只是把回撤从 −15% 放大到 −29%。', font=F(11), fill=(150, 160, 180))
d.text((px(60), py(546)), '近 5 年反过来：空仓期红利低波日均 +0.036%（折年 +7.6%），混合后 500 31.7%/1000 32.7%/2000 41.0%，'
                          '回撤只从 −8~−9% 抬到 −14~−15%，SR 反而更高（1.48→1.59）。', font=F(11), fill=(150, 160, 180))
d.text((px(60), py(586)), '机制：策略 71~74% 的时间空仓，而这 70% 的时间在十年尺度上正好是 2018/2022 那两段熊市；'
                          '红利低波在熊市里抗跌但也只是抗跌（年化 +0.4%）。', font=F(11), fill=(120, 132, 150))
d.text((px(60), py(612)), '注：红利低波用中证红利低波动全收益指数（H20269，含分红，年化 12.6%）；ETF 512890 有跟踪误差与 0.5% 管理费，'
                          '实际要打 1~1.5pp 折扣。', font=F(10), fill=(105, 115, 132))

img = img.resize((W, H), Image.LANCZOS)
out = str(paths.artifact_path('chart_divblend.png'))
img.save(out)
print('saved', out)
print(pd.DataFrame(rows, columns=['标的', '期间', '纯cagr', '纯mdd', '混cagr', '混mdd']).round(2).to_string(index=False))
