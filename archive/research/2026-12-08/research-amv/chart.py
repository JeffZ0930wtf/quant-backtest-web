"""Render backtest charts with PIL (no matplotlib available)."""
import os, math
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
FONTS = ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf', 'C:/Windows/Fonts/simsun.ttc']
FONT = next((f for f in FONTS if os.path.exists(f)), None)
S = 2
W, H = 1600, 1150
BG = (15, 20, 32); GRID = (38, 46, 64); TXT = (200, 210, 224); DIM = (130, 142, 160)
ORANGE = (245, 158, 66); GRAY = (150, 160, 178); BLUE = (95, 143, 214); RED = (232, 92, 92)
BAND = (40, 31, 22)


def F(sz):
    return ImageFont.truetype(FONT, int(sz * S))


def pbox(d, box, lo, hi, log=False):
    x0, y0, x1, y1 = [int(v * S) for v in box]
    if log:
        a, b = math.log(lo), math.log(hi)
        f = lambda v: y1 - (math.log(max(v, 1e-9)) - a) / (b - a) * (y1 - y0)
    else:
        f = lambda v: y1 - (v - lo) / (hi - lo) * (y1 - y0)
    return x0, y0, x1, y1, f


def frame(d, box, f, ticks, fmt):
    x0, y0, x1, y1 = box
    for t in ticks:
        y = f(t)
        if y0 - 1 <= y <= y1 + 1:
            d.line([(x0, y), (x1, y)], fill=GRID, width=S)
            d.text((x0 - 12 * S, y), fmt(t), font=F(13), fill=DIM, anchor='rm')
    d.line([(x0, y0), (x0, y1)], fill=GRID, width=S)
    d.line([(x0, y1), (x1, y1)], fill=GRID, width=S)


def years_grid(d, idx, xi, y0, y1, label=False):
    for yr in range(2017, 2027):
        t = pd.Timestamp(f'{yr}-01-01')
        if t < idx[0] or t > idx[-1]:
            continue
        i0 = int(idx.searchsorted(t))
        d.line([(xi(i0), y0), (xi(i0), y1)], fill=GRID, width=S)
        if label:
            d.text((xi(i0), y1 + 8 * S), str(yr), font=F(13), fill=DIM, anchor='ma')


def main():
    amv = B.load_amv()
    pct, entry, exit_ = B.signals(amv)
    px = B.load_px('etf512100_qfq')
    START = '2016-11-04'
    nav, held, tr = B.backtest(px, entry, exit_, start=START)
    p = B.perf(nav, held)
    ts = B.trade_stats(tr, nav)
    bh = px['close'][px.index >= pd.Timestamp(START)]
    bh = (bh / bh.iloc[0]).reindex(nav.index).ffill()

    img = Image.new('RGB', (W * S, H * S), BG)
    d = ImageDraw.Draw(img)
    d.text((60 * S, 26 * S), '0AMV 活跃市值策略 · 中证1000ETF (512100) 回测', font=F(30), fill=(240, 244, 250))
    d.text((60 * S, 70 * S),
           '0AMV 单日≥+4% 或两日累计≥+4% → 次日开盘全仓买入；0AMV 单日≤-2.3% → 次日开盘清仓；双边成本 2bp',
           font=F(15), fill=DIM)

    n = len(nav)
    idx = nav.index

    # ---- A: nav ----
    x0, y0, x1, y1, fA = pbox(d, (110, 140, W - 70, 610), 0.65, 2.05, log=True)
    xi = lambda i: x0 + i / (n - 1) * (x1 - x0)
    h = held.values.astype(bool)
    i = 0
    while i < n:
        if h[i]:
            j = i
            while j + 1 < n and h[j + 1]:
                j += 1
            d.rectangle([xi(i), y1 - 13 * S, xi(j), y1 - 4 * S], fill=(196, 122, 48))
            i = j + 1
        else:
            i += 1
    d.text((x0 - 12 * S, y1 - 8 * S), '持仓', font=F(11), fill=DIM, anchor='rm')

    frame(d, (x0, y0, x1, y1), fA, [0.7, 0.8, 1.0, 1.2, 1.4, 1.7, 2.0], lambda v: f'{v:.1f}')
    years_grid(d, idx, xi, y0, y1, label=True)

    d.line([(xi(i), fA(bh.values[i])) for i in range(n)], fill=GRAY, width=2 * S, joint='curve')
    sv = nav.values
    d.line([(xi(i), fA(sv[i])) for i in range(n)], fill=ORANGE, width=3 * S, joint='curve')

    pos_map = {t: i for i, t in enumerate(idx)}
    for _, r in tr.iterrows():
        ei = pos_map.get(pd.Timestamp(r['entry_date']))
        xi_ = pos_map.get(pd.Timestamp(r['exit_date']))
        if ei is not None:
            yy, xx = fA(sv[ei]), xi(ei)
            d.polygon([(xx, yy - 8 * S), (xx - 6 * S, yy - 19 * S), (xx + 6 * S, yy - 19 * S)], fill=BLUE)
        if xi_ is not None:
            yy, xx = fA(sv[xi_]), xi(xi_)
            d.polygon([(xx, yy + 8 * S), (xx - 5 * S, yy + 18 * S), (xx + 5 * S, yy + 18 * S)], fill=RED)

    lx, ly = x0 + 18 * S, y0 + 12 * S
    d.line([(lx, ly + 9 * S), (lx + 28 * S, ly + 9 * S)], fill=ORANGE, width=3 * S)
    d.text((lx + 38 * S, ly), f'策略  {p["total"]*100:+.0f}%  （年化 {p["cagr"]*100:.1f}%）', font=F(16), fill=TXT)
    ly += 28 * S
    d.line([(lx, ly + 9 * S), (lx + 28 * S, ly + 9 * S)], fill=GRAY, width=2 * S)
    d.text((lx + 38 * S, ly), f'买入持有  {(bh.iloc[-1]-1)*100:+.0f}%  （年化 {(bh.iloc[-1]**(1/p["years"])-1)*100:.1f}%）', font=F(16), fill=TXT)
    ly += 28 * S
    d.text((lx + 38 * S, ly), f'最大回撤 {p["mdd"]*100:.0f}% · 持仓天数占比 {p["exposure"]*100:.0f}% · {ts["n_trades"]} 笔 · 胜率 {ts["win"]*100:.0f}%',
           font=F(16), fill=TXT)

    # ---- B: 0AMV pct ----
    x0b, y0b, x1b, y1b, fB = pbox(d, (110, 700, W - 70, 880), -6, 6)
    years_grid(d, idx, xi, y0b, y1b)
    frame(d, (x0b, y0b, x1b, y1b), fB, [-6, -4, -2.3, 0, 4, 6], lambda v: f'{v:+.1f}%')
    for lv, col in [(4.0, ORANGE), (-2.3, RED)]:
        y = fB(lv)
        for xx in range(int(x0b), int(x1b), 14 * S):
            d.line([(xx, y), (xx + 8 * S, y)], fill=col, width=2 * S)
    pb = np.clip(pct.reindex(idx).fillna(0).values, -6, 6)
    d.line([(xi(i), fB(pb[i])) for i in range(n)], fill=(86, 118, 168), width=S)
    d.text((x0b, y0b - 36 * S), '0AMV 日涨跌幅（信号源；橙色虚线 = +4%，红色虚线 = -2.3%）', font=F(15), fill=TXT)

    # ---- C: drawdown ----
    x0c, y0c, x1c, y1c, fC = pbox(d, (110, 940, W - 70, 1085), -50, 0)
    years_grid(d, idx, xi, y0c, y1c)
    frame(d, (x0c, y0c, x1c, y1c), fC, [-40, -30, -20, -10, 0], lambda v: f'{v:.0f}%')
    ddv = (nav / nav.cummax() - 1).values * 100
    d.polygon([(xi(i), fC(ddv[i])) for i in range(n)] + [(xi(n - 1), y1c), (xi(0), y1c)], fill=(68, 30, 30))
    d.line([(xi(i), fC(ddv[i])) for i in range(n)], fill=RED, width=2 * S)
    d.text((x0c, y0c - 32 * S), '策略回撤（峰值 2016-11-22 → 谷底 2018-10-29，-31.1%）', font=F(15), fill=TXT)

    d.text((60 * S, (H - 26) * S),
           '0AMV 为复刻值（WdBlink/compass-0amv-imitate 公式，对官方 64 日表日涨幅 MAE 0.02pp）；收益已扣除买卖成本；ETF 用前复权价',
           font=F(12), fill=(88, 98, 116))

    out = str(paths.artifact_path('chart_nav.png'))
    img.resize((W, H), Image.LANCZOS).save(out)
    print('saved', out)


if __name__ == '__main__':
    main()
