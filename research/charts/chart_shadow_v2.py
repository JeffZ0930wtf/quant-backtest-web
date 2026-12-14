"""b1-gate 出规则 v2 对比图：3~10 只 × 关闭/窄判定/宽判定。"""

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1500, 760
BG = (11, 15, 24)
TXT = (232, 238, 248)
DIM = (138, 150, 170)
GRID = (32, 40, 54)
ORANGE = (245, 170, 60)
BLUE = (86, 156, 240)
GREEN = (95, 208, 158)
RED = (232, 96, 96)

POS = list(range(3, 11))

FULL_CAGR = {
    "关闭": [4.14, 5.67, 5.81, 8.39, 9.06, 7.75, 6.48, 4.15],
    "窄判定": [5.14, 6.17, 6.02, 7.68, 9.42, 7.68, 6.89, 4.51],
    "宽判定": [5.57, 6.83, 6.37, 8.98, 8.92, 8.25, 6.96, 4.47],
}
FULL_MDD = {
    "关闭": [-71.8, -59.4, -58.5, -57.5, -58.0, -58.3, -61.3, -64.6],
    "窄判定": [-68.8, -56.9, -55.6, -57.1, -56.5, -57.4, -61.1, -63.0],
    "宽判定": [-68.0, -54.6, -54.3, -55.2, -54.8, -57.1, -59.4, -61.8],
}
REC_CAGR = {
    "关闭": [19.8, 19.0, 24.6, 23.4, 29.0, 28.2, 25.2, 22.3],
    "窄判定": [21.0, 20.0, 25.1, 23.6, 29.4, 28.7, 25.5, 23.3],
    "宽判定": [23.5, 22.7, 25.4, 24.3, 28.0, 26.0, 23.6, 21.2],
}
REC_WIN = {
    "关闭": [36.9, 38.0, 37.4, 36.2, 37.5, 38.0, 37.0, 36.1],
    "窄判定": [39.6, 41.2, 40.7, 39.8, 40.9, 41.2, 40.1, 39.3],
    "宽判定": [45.9, 46.7, 46.5, 46.6, 46.7, 46.8, 45.6, 45.0],
}

COLORS = {"关闭": DIM, "窄判定": ORANGE, "宽判定": GREEN}


def F(size):
    return ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", size)


font_t = F(30)
font_s = F(15)
font_b = F(16)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
d.text((40, 26), "b1-gate 出场规则 v2 · 3~10 只标的遍历", font=font_t, fill=TXT)
d.text((40, 68), "阴线：巨量长影线当天减到 1/3，剩余 1/3 走「连续两天破黄线」；阳线：破 5 日线 1/3 → 破白线 1/3 → 破黄线清最后 1/3；三条线都要连续两天收盘有效跌破", font=font_s, fill=DIM)
d.text((40, 90), "放量大阴线清仓已关闭；止损 11%；入场不含 J<13；每个点＝5 个种子均值", font=font_s, fill=DIM)

panels = [
    ("全历史 2014-04 ~ 2026-12 · 年化收益", 40, 130, 700, 460, FULL_CAGR, "pct"),
    ("近三年 2024-01 ~ 2026-12 · 年化收益", 760, 130, 700, 460, REC_CAGR, "pct"),
]
for title, x0, y0, w, h, data, kind in panels:
    vals = [v for arr in data.values() for v in arr]
    lo, hi = min(vals), max(vals)
    lo = (int(lo / 2) * 2) - 2
    hi = (int(hi / 2) * 2) + 2
    d.text((x0, y0 - 4), title, font=font_b, fill=TXT)
    plot = (x0 + 46, y0 + 26, x0 + w - 14, y0 + h - 46)
    px0, py0, px1, py1 = plot

    def sx(i):
        return px0 + i * (px1 - px0) / (len(POS) - 1)

    def sy(v):
        return py1 - (v - lo) / (hi - lo) * (py1 - py0)

    step = 2 if hi - lo <= 12 else 5
    for v in range(lo, hi + 1, step):
        y = sy(v)
        d.line([(px0, y), (px1, y)], fill=GRID)
        d.text((px0 - 10, y), f"{v}%", font=font_s, fill=DIM, anchor="rm")
    for i, p in enumerate(POS):
        d.text((sx(i), py1 + 12), f"{p}只", font=font_s, fill=DIM, anchor="ma")

    for name, arr in data.items():
        color = COLORS[name]
        pts = [(sx(i), sy(v)) for i, v in enumerate(arr)]
        d.line(pts, fill=color, width=3, joint="curve")
        for pt in pts:
            d.ellipse([pt[0] - 4, pt[1] - 4, pt[0] + 4, pt[1] + 4], fill=color)

    best = max(((i, v) for i, v in enumerate(data["窄判定"])), key=lambda t: t[1])
    bx, by = sx(best[0]), sy(best[1])
    d.ellipse([bx - 9, by - 9, bx + 9, by + 9], outline=TXT, width=2)
    d.text((bx, by - 16), f"窄判定最优 {best[1]:.1f}%", font=font_s, fill=TXT, anchor="mb")

# 图例
lx = 40
for name in ("关闭", "窄判定", "宽判定"):
    d.line([(lx, 640), (lx + 26, 640)], fill=COLORS[name], width=3)
    d.text((lx + 32, 640), name, font=font_s, fill=COLORS[name], anchor="lm")
    lx += 110

# 结论区
lines = [
    "全历史：窄判定 7 只最好（+225% / 年化 9.4% / 回撤 −56.5%），关闭对照 +198%；宽判定在 4~6 只更稳（回撤 −54%~−55%）。",
    "近三年：少标的时新规则优势最大（3 只 窄 21.0% vs 关 19.8%；宽 23.5% vs 19.8%），7~8 只三类收敛到 28%~29%。",
    "宽判定胜率最高（45%~47% vs 36%~41%），但年化略低于窄判定；窄判定在 7 只档最优。",
]
y = 668
for line in lines:
    d.text((40, y), line, font=font_s, fill=DIM)
    y += 24

img.save(r"C:\Users\developer\Documents\deepseek-harness\default-workspace\private\workspace\chart_shadow_v2.png")
print("saved")
