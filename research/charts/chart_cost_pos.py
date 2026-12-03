"""真实成本 + J<13 + 前复权：3~20 只的 100 次种子分布。"""

import csv
import math
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
S, W, H = 1.6, 1500, 1000
BG, PANEL, GRID = (11, 15, 23), (16, 22, 33), (30, 40, 56)
TXT, DIM = (226, 232, 240), (140, 152, 170)
ORANGE, GREEN, RED = (245, 166, 35), (52, 199, 137), (239, 68, 68)
FONTS = ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
_cache = {}


def F(size):
    size = int(size * S)
    if size in _cache:
        return _cache[size]
    for p in FONTS:
        if Path(p).exists():
            try:
                f = ImageFont.truetype(p, size)
                _cache[size] = f
                return f
            except Exception:
                continue
    f = ImageFont.load_default()
    _cache[size] = f
    return f


raw = list(csv.DictReader(open(HERE / "cost_pos_raw.csv", encoding="utf-8")))
vals = defaultdict(list)
for r in raw:
    vals[(r["window"], int(r["positions"]))].append(float(r["cagr"]) * 100)
agg = {(r["window"], int(r["positions"])): r
       for r in csv.DictReader(open(HERE / "cost_pos_agg.csv", encoding="utf-8"))}
POS = [3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20]


def stats(v):
    n = len(v)
    mean = sum(v) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in v) / (n - 1))
    return mean, sd / math.sqrt(n), sorted(v)[n // 2]


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
d.text((40, 26), "真实成本 + J<13 + 前复权：3~20 只 × 100 个随机种子", font=F(25), fill=TXT)
d.text((40, 70), "成本＝佣金万0.8 + 过户费万0.1 + 印花税（2023-08-28 前千1、之后万5，仅卖出）",
       font=F(14), fill=DIM)

panels = [
    ("full", "全历史 2014-04 ~ 2026-12", (60, 150, 740, 520), 0.0, 7.0, 1.0),
    ("recent", "近三年 2024-01 ~ 2026-12", (800, 150, 1460, 520), 15.0, 32.0, 3.0),
]
for window, title, (x0, y0, x1, y1), lo, hi, step in panels:
    d.text((x0 + 6, y0 - 34), title, font=F(15), fill=TXT)
    d.rectangle([x0, y0, x1, y1], outline=GRID, fill=PANEL)
    px = lambda p: x0 + 40 + POS.index(p) * (x1 - x0 - 70) / (len(POS) - 1)
    py = lambda v: y1 - 40 - (v - lo) / (hi - lo) * (y1 - y0 - 62)
    k = 0
    while lo + step * k <= hi + 1e-9:
        v = lo + step * k
        d.line([(x0 + 36, py(v)), (x1 - 10, py(v))], fill=GRID)
        d.text((x0 + 30, py(v)), f"{v:.0f}%", font=F(11), fill=DIM, anchor="rm")
        k += 1
    for p in POS:
        d.text((px(p), y1 - 22), f"{p}", font=F(11), fill=DIM, anchor="ma")
    pts = []
    for p in POS:
        mean, se, med = stats(vals[(window, p)])
        pts.append((px(p), py(mean)))
        d.line([(px(p), py(mean - se)), (px(p), py(mean + se))], fill=ORANGE, width=3)
        d.line([(px(p) - 8, py(mean + se)), (px(p) + 8, py(mean + se))], fill=ORANGE, width=3)
        d.line([(px(p) - 8, py(mean - se)), (px(p) + 8, py(mean - se))], fill=ORANGE, width=3)
    d.line(pts, fill=ORANGE, width=4)
    for x, y in pts:
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=ORANGE)
    best_p = max(POS, key=lambda p: stats(vals[(window, p)])[0])
    bm = stats(vals[(window, best_p)])[0]
    d.text((px(best_p), py(bm) - 22), f"{best_p}只 {bm:.1f}%", font=F(12), fill=ORANGE, anchor="mb")

ty = 556
d.text((60, ty), "汇总（100 次均值；成本已含印花税）", font=F(15), fill=TXT)
ty += 28
heads = ["只数", "全历史均值±SE", "中位", "10~90 分位", "正收益", "回撤", "笔数", "近三年均值±SE", "近三年回撤"]
widths = [62, 152, 88, 168, 84, 84, 90, 150, 116]
cx = 60
for h, wd in zip(heads, widths):
    d.text((cx, ty), h, font=F(12), fill=DIM)
    cx += wd
ty += 24
for p in POS:
    fm, fse, fmed = stats(vals[("full", p)])
    rm, rse, rmed = stats(vals[("recent", p)])
    f, r = agg[("full", p)], agg[("recent", p)]
    cells = [f"{p}", f"{fm:.2f}% ±{fse:.2f}", f"{fmed:.2f}%",
             f"{float(f['p10'])*100:.1f}% ~ {float(f['p90'])*100:.1f}%",
             f"{float(f['positive'])*100:.0f}%", f"{float(f['mdd'])*100:.0f}%",
             f"{float(f['trades']):.0f}", f"{rm:.1f}% ±{rse:.1f}",
             f"{float(r['mdd'])*100:.1f}%"]
    cx = 60
    for c, wd in zip(cells, widths):
        d.text((cx, ty), c, font=F(12), fill=TXT)
        cx += wd
    ty += 23

notes = [
    "换成本后全历史每档掉 0.1~0.6pp（10 只 4.72%→4.14%），近三年变化很小（26.9%→26.6%）：印花税只在卖出端，换手被摊薄。",
    "曲线在 12~20 只之间完全平台化（5.26%、5.25%、5.33%），说明分散度收益在 10~12 只就已经吃满，再堆只是摊薄波动。",
    "近三年在 15 只见顶（28.7%），20 只回落到 26.2%——笔数从 351 涨到 455，边际成本开始压过分散收益。",
]
ny = ty + 12
for line in notes:
    d.text((60, ny), line, font=F(13), fill=DIM)
    ny += 26

img.save(HERE / "chart_cost_pos.png")
print("saved")
