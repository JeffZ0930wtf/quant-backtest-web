"""Sensitivity heatmap + execution-scenario bars (PIL)."""
import os
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
FONTS = ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf', 'C:/Windows/Fonts/simsun.ttc']
FONT = next((f for f in FONTS if os.path.exists(f)), None)
S = 2
W, H = 1500, 720
BG = (15, 20, 32); GRID = (38, 46, 64); TXT = (205, 214, 228); DIM = (130, 142, 160)
ORANGE = (245, 158, 66); RED = (232, 92, 92); BLUE = (95, 143, 214)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def color(v, lo, hi):
    t = max(0.0, min(1.0, (v - lo) / (hi - lo)))
    if t < 0.5:
        return lerp((122, 38, 46), (78, 60, 44), t / 0.5)
    return lerp((78, 60, 44), (32, 120, 96), (t - 0.5) / 0.5)


g = pd.read_csv(os.path.join(DATA, 'sens_grid.csv'))
entries = sorted(g.entry.unique()); exits = sorted(g.exit.unique())

img = Image.new('RGB', (W * S, H * S), BG)
d = ImageDraw.Draw(img)
d.text((60 * S, 26 * S), '参数敏感性 · 入场阈值 × 止损阈值（年化收益）', font=F(26), fill=(240, 244, 250))
d.text((60 * S, 66 * S), '中证1000ETF 2016-11 起，次日开盘成交，双边 2bp。星号 = 用户设定的 4.0% / -2.3% 组合', font=F(14), fill=DIM)

x0, y0 = 170, 170
cw, ch = 130, 74
for i, e in enumerate(entries):
    for j, x in enumerate(exits):
        row = g[(g.entry == e) & (g.exit == x)].iloc[0]
        cagr = row.cagr * 100
        col = color(cagr, -2.5, 11.0)
        cx, cy = x0 + j * cw, y0 + i * ch
        d.rectangle([cx * S, cy * S, (cx + cw - 4) * S, (cy + ch - 4) * S], fill=col)
        d.text(((cx + cw / 2) * S, (cy + 22) * S), f'{cagr:+.1f}%', font=F(19), fill=(245, 246, 250), anchor='mm')
        d.text(((cx + cw / 2) * S, (cy + 48) * S), f'回撤 {row.mdd*100:.0f}% · {int(row.n)}笔', font=F(12),
               fill=(228, 230, 238), anchor='mm')
        if abs(e - 4.0) < 1e-9 and abs(x + 2.3) < 1e-9:
            d.rectangle([cx * S, cy * S, (cx + cw - 4) * S, (cy + ch - 4) * S], outline=ORANGE, width=3 * S)
            d.text(((cx + cw - 16) * S, (cy + 6) * S), '★', font=F(14), fill=ORANGE, anchor='mm')

for j, x in enumerate(exits):
    d.text(((x0 + j * cw + cw / 2) * S, (y0 - 18) * S), f'{x:+.1f}%', font=F(15), fill=TXT, anchor='mm')
d.text(((x0 + len(exits) * cw / 2) * S, (y0 - 52) * S), '止损阈值（0AMV 单日跌幅）', font=F(14), fill=DIM, anchor='mm')
for i, e in enumerate(entries):
    d.text(((x0 - 16) * S, (y0 + i * ch + ch / 2 - 14) * S), f'{e:.1f}%', font=F(15), fill=TXT, anchor='rm')
d.text((40 * S, (y0 + len(entries) * ch / 2) * S), '入场阈值', font=F(14), fill=DIM)

# ---- right: execution scenarios ----
bx0, by0, bw, bh = 900, 190, 44, 26
scen = [('当日收盘成交（含未来函数）', 37.5, RED),
        ('次日开盘，无成本', 5.6, BLUE),
        ('次日开盘，2bp（基准）', 5.3, ORANGE),
        ('次日开盘，10bp', 4.3, BLUE),
        ('T+2 开盘，2bp', 3.3, BLUE)]
d.text((bx0 * S, 132 * S), '同一信号，不同成交假设的年化收益', font=F(16), fill=TXT)
maxv = 40
xr = 560
for k, (name, v, col) in enumerate(scen):
    y = by0 + k * 62
    d.text((bx0 * S, (y - 8) * S), name, font=F(13), fill=DIM)
    d.rectangle([bx0 * S, (y + 16) * S, (bx0 + v / maxv * xr) * S, (y + 16 + bh) * S], fill=col)
    d.text(((bx0 + v / maxv * xr + 10) * S, (y + 16 + bh / 2) * S), f'{v:.1f}%', font=F(14), fill=TXT, anchor='lm')
d.text((bx0 * S, (by0 + 5 * 62 + 40) * S),
       '结论：收益几乎全部来自「次日开盘」这个可执行假设；\n同日收盘成交的 37% 是做不出来的假象。',
       font=F(13), fill=(170, 178, 192), spacing=6)

d.text((60 * S, (H - 34) * S), '纵轴为 0AMV 单日涨幅阈值（两日累计规则同时保留）；横轴为 0AMV 单日跌幅清仓阈值。',
       font=F(12), fill=(88, 98, 116))

out = str(paths.artifact_path('chart_sens.png'))
img.resize((W, H), Image.LANCZOS).save(out)
print('saved', out)
