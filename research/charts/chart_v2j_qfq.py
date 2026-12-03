"""v2 + J<13 + 前复权：3~10 只 × 100 种子的分布图。"""

import csv
import math
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
S, W, H = 1.6, 1500, 980
BG, PANEL, GRID = (11, 15, 23), (16, 22, 33), (30, 40, 56)
TXT, DIM = (226, 232, 240), (140, 152, 170)
ORANGE, BLUE, GREEN, RED = (245, 166, 35), (78, 154, 241), (52, 199, 137), (239, 68, 68)
FONTS = ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
_cache = {}


def F(size):
    size = int(size * S)
    if size in _cache:
        return _cache[size]
    for path in FONTS:
        if Path(path).exists():
            try:
                font = ImageFont.truetype(path, size)
                _cache[size] = font
                return font
            except Exception:
                continue
    font = ImageFont.load_default()
    _cache[size] = font
    return font


raw = list(csv.DictReader(open(HERE / "v2j_qfq_raw.csv", encoding="utf-8")))
vals = defaultdict(list)
for r in raw:
    vals[(r["window"], int(r["positions"]))].append(float(r["cagr"]) * 100)
agg = list(csv.DictReader(open(HERE / "v2j_qfq_agg.csv", encoding="utf-8")))
meta = {(r["window"], int(r["positions"])): r for r in agg}
POS = list(range(3, 11))


def stats(v):
    n = len(v)
    mean = sum(v) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in v) / (n - 1))
    return mean, sd / math.sqrt(n), sorted(v)[n // 2]


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
d.text((40, 28), "v2 + J<13 + 前复权：3~10 只 × 100 个随机种子", font=F(25), fill=TXT)
d.text((40, 72), "每档 100 次独立随机种子；阴影带 = 10%~90% 分位，粗线 = 均值 ± 标准误", font=F(14), fill=DIM)

panels = [
    ("full", "全历史 2014-04 ~ 2026-12", (60, 140, 740, 520), -6.0, 8.0, 2.0),
    ("recent", "近三年 2024-01 ~ 2026-12", (800, 140, 1460, 520), 0.0, 42.0, 7.0),
]
for window, title, (x0, y0, x1, y1), lo, hi, step in panels:
    d.text((x0 + 6, y0 - 36), title, font=F(15), fill=TXT)
    d.rectangle([x0, y0, x1, y1], outline=GRID, fill=PANEL)
    px = lambda p: x0 + 52 + (p - 3) * (x1 - x0 - 80) / 7
    py = lambda v: y1 - 42 - (v - lo) / (hi - lo) * (y1 - y0 - 70)
    k = 0
    while lo + step * k <= hi:
        v = lo + step * k
        d.line([(x0 + 46, py(v)), (x1 - 12, py(v))], fill=GRID)
        d.text((x0 + 40, py(v)), f"{v:.0f}%", font=F(11), fill=DIM, anchor="rm")
        k += 1
    for p in POS:
        d.text((px(p), y1 - 24), f"{p}", font=F(12), fill=DIM, anchor="ma")
    for p in POS:
        band = (float(meta[(window, p)]["p10"]) * 100, float(meta[(window, p)]["p90"]) * 100)
        d.rectangle([px(p) - 16, py(band[1]), px(p) + 16, py(band[0])], fill=(38, 46, 62))
    pts = []
    for p in POS:
        mean, se, med = stats(vals[(window, p)])
        pts.append((px(p), py(mean)))
        d.line([(px(p), py(mean - se)), (px(p), py(mean + se))], fill=ORANGE, width=3)
        d.line([(px(p) - 9, py(mean + se)), (px(p) + 9, py(mean + se))], fill=ORANGE, width=3)
        d.line([(px(p) - 9, py(mean - se)), (px(p) + 9, py(mean - se))], fill=ORANGE, width=3)
    d.line(pts, fill=ORANGE, width=4)
    for x, y in pts:
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=ORANGE)
    best = max(POS, key=lambda p: stats(vals[(window, p)])[0])
    bm = stats(vals[(window, best)])[0]
    d.text((px(best) - 6, py(bm) - 20), f"{best}只 {bm:.1f}%", font=F(12), fill=ORANGE, anchor="rb")

# 表
ty = 560
d.text((60, ty), "汇总（100 次均值）", font=F(15), fill=TXT)
ty += 30
heads = ["只数", "全历史均值±SE", "中位", "10~90 分位", "正收益占比", "回撤", "笔数",
         "近三年均值±SE", "近三年回撤"]
widths = [66, 150, 86, 150, 116, 82, 82, 150, 108]
cx = 60
for head, wd in zip(heads, widths):
    d.text((cx, ty), head, font=F(12), fill=DIM)
    cx += wd
ty += 26
for p in POS:
    fm, fse, fmed = stats(vals[("full", p)])
    rm, rse, rmed = stats(vals[("recent", p)])
    f = meta[("full", p)]
    r = meta[("recent", p)]
    cells = [f"{p}", f"{fm:.2f}% ±{fse:.2f}", f"{fmed:.2f}%",
             f"{float(f['p10'])*100:.1f}% ~ {float(f['p90'])*100:.1f}%",
             f"{float(f['positive'])*100:.0f}%", f"{float(f['mdd'])*100:.0f}%",
             f"{float(f['trades']):.0f}", f"{rm:.1f}% ±{rse:.1f}",
             f"{float(r['mdd'])*100:.1f}%"]
    cx = 60
    for cell, wd in zip(cells, widths):
        d.text((cx, ty), cell, font=F(12), fill=TXT)
        cx += wd
    ty += 24

notes = [
    "口径变化：价格换成前复权（含分红），选股用 J<13 面板（前复权重建，17.45 万行），其余同 v2（无白线减仓、无补回）。",
    "结论：单调递增到 10 只——3 只 1.2%/年，10 只 4.7%/年；近期 3 只 20.1%，10 只 26.9%，回撤也从 -31.5% 压到 -22.9%。",
    "加 J<13 后少了很多「凑数」信号，但正收益占比随只数上升（60%→97%），说明分散度才是主导项。",
]
ny = ty + 10
for line in notes:
    d.text((60, ny), line, font=F(13), fill=DIM)
    ny += 26

img.save(HERE / "chart_v2j_qfq.png")
print("saved", HERE / "chart_v2j_qfq.png")
