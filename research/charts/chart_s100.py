"""100 次随机种子的稳定性检验图：2~10 只，v3 / v2。"""

import csv
import math
import random
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
S, W, H = 1.6, 1500, 1000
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


rows = list(csv.DictReader(open(HERE / "s100_raw.csv", encoding="utf-8")))
data = defaultdict(list)
pairs = defaultdict(dict)
for r in rows:
    key = (r["mode"], int(r["positions"]))
    data[key].append(float(r["cagr"]) * 100)
    pairs[(int(r["positions"]), int(r["seed"]))][r["mode"]] = float(r["cagr"]) * 100
POS = list(range(2, 11))


def stats(vals):
    n = len(vals)
    mean = sum(vals) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    return mean, sd / math.sqrt(n), sd, sorted(vals)[n // 2]


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
d.text((40, 28), "100 次随机种子：2~10 只的年化分布（全历史 2014-04 ~ 2026-12）", font=F(25), fill=TXT)
d.text((40, 72), "每个只数跑 100 个不同的随机种子，点=单次回测结果；均值线 ± 标准误", font=F(14), fill=DIM)

# ---------- 左：v3 散点 ----------
x0, y0, x1, y1 = 60, 140, 780, 520
d.rectangle([x0, y0, x1, y1], outline=GRID, fill=PANEL)
d.text((x0 + 8, y0 - 34), "v3 新规则：每次回测的年化（100 个种子）", font=F(15), fill=TXT)
lo, hi = -16, 22
px = lambda p, j=0.0: x0 + 60 + (p - 2) * (x1 - x0 - 90) / 8 + j
py = lambda v: y1 - 42 - (v - lo) / (hi - lo) * (y1 - y0 - 70)
for k in range(7):
    v = lo + k * (hi - lo) / 6
    d.line([(x0 + 54, py(v)), (x1 - 12, py(v))], fill=GRID)
    d.text((x0 + 48, py(v)), f"{v:.0f}%", font=F(11), fill=DIM, anchor="rm")
d.line([(x0 + 54, py(0)), (x1 - 12, py(0))], fill=(70, 84, 104))
rng = random.Random(7)
for p in POS:
    vals = data[("v3", p)]
    for v in vals:
        jx = rng.uniform(-17, 17)
        color = (60, 120, 90) if v > 0 else (120, 60, 70)
        d.ellipse([px(p, jx) - 2.2, py(v) - 2.2, px(p, jx) + 2.2, py(v) + 2.2], fill=color)
    mean, se, sd, med = stats(vals)
    d.line([(px(p) - 22, py(mean)), (px(p) + 22, py(mean))], fill=ORANGE, width=5)
    d.line([(px(p), py(mean - se)), (px(p), py(mean + se))], fill=ORANGE, width=3)
    d.line([(px(p) - 8, py(mean + se)), (px(p) + 8, py(mean + se))], fill=ORANGE, width=3)
    d.line([(px(p) - 8, py(mean - se)), (px(p) + 8, py(mean - se))], fill=ORANGE, width=3)
    d.text((px(p), y1 - 24), f"{p}", font=F(12), fill=DIM, anchor="ma")
d.text((x0 + 60, y0 + 10), "均值：3 只 1.4%   ·   7 只 3.0%（差 1.6pp，约 3 个标准误）",
       font=F(12), fill=ORANGE)

# ---------- 右：v3 vs v2 均值 ± SE ----------
x0b, y0b, x1b, y1b = 830, 140, 1460, 520
d.rectangle([x0b, y0b, x1b, y1b], outline=GRID, fill=PANEL)
d.text((x0b + 8, y0b - 34), "v3 vs v2：均值 ± 标准误（配对同一种子）", font=F(15), fill=TXT)
lo2, hi2 = 0.0, 4.2
pxb = lambda p: x0b + 52 + (p - 2) * (x1b - x0b - 76) / 8
pyb = lambda v: y1b - 40 - (v - lo2) / (hi2 - lo2) * (y1b - y0b - 66)
for k in range(5):
    v = lo2 + k * (hi2 - lo2) / 4
    d.line([(x0b + 46, pyb(v)), (x1b - 12, pyb(v))], fill=GRID)
    d.text((x0b + 40, pyb(v)), f"{v:.1f}%", font=F(11), fill=DIM, anchor="rm")
for p in POS:
    d.text((pxb(p), y1b - 22), f"{p}", font=F(12), fill=DIM, anchor="ma")
for mode, color in (("v2", BLUE), ("v3", ORANGE)):
    pts = []
    for p in POS:
        mean, se, sd, med = stats(data[(mode, p)])
        pts.append((pxb(p), pyb(mean)))
        d.line([(pxb(p), pyb(mean - se)), (pxb(p), pyb(mean + se))], fill=color, width=3)
        d.line([(pxb(p) - 9, pyb(mean + se)), (pxb(p) + 9, pyb(mean + se))], fill=color, width=3)
        d.line([(pxb(p) - 9, pyb(mean - se)), (pxb(p) + 9, pyb(mean - se))], fill=color, width=3)
        d.ellipse([pxb(p) - 5, pyb(mean) - 5, pxb(p) + 5, pyb(mean) + 5], fill=color)
    d.line(pts, fill=color, width=3)

# ---------- 表 ----------
ty = 570
d.text((60, ty), "汇总：均值 ± 标准误 / 中位 / 正收益比例 / 单次最好最差 / 回撤", font=F(15), fill=TXT)
ty += 32
heads = ["只数", "v3 均值±SE", "v3 中位", "v3 正收益占比", "v3 最好", "v3 最差", "v3 回撤",
         "v2 均值±SE", "差值", "配对t", "p"]
widths = [62, 150, 96, 132, 82, 82, 92, 150, 78, 70, 62]
cx = 60
for head, wd in zip(heads, widths):
    d.text((cx, ty), head, font=F(12), fill=DIM)
    cx += wd
ty += 26
for p in POS:
    v3 = data[("v3", p)]
    v2 = data[("v2", p)]
    m3, se3, sd3, med3 = stats(v3)
    m2, se2, sd2, med2 = stats(v2)
    d3 = [pairs[(p, s)]["v3"] - pairs[(p, s)]["v2"]
          for (pp, s) in list(pairs)
          if pp == p and "v3" in pairs[(pp, s)] and "v2" in pairs[(pp, s)]]
    dm = sum(d3) / len(d3)
    sdd = math.sqrt(sum((x - dm) ** 2 for x in d3) / (len(d3) - 1))
    t = dm / (sdd / math.sqrt(len(d3)))
    pv = 2 * (1 - 0.5 * (1 + math.erf(abs(t) / math.sqrt(2))))
    mdl = sum(float(r["mdd"]) * 100 for r in rows if r["mode"] == "v3" and int(r["positions"]) == p) / len(v3)
    cells = [f"{p}", f"{m3:.2f}% ±{se3:.2f}", f"{med3:.2f}%", f"{sum(1 for v in v3 if v > 0)}%",
             f"{max(v3):.1f}%", f"{min(v3):.1f}%", f"{mdl:.0f}%",
             f"{m2:.2f}% ±{se2:.2f}", f"{dm:+.2f}pp", f"{t:+.2f}", f"{pv:.3f}"]
    cx = 60
    for i, (cell, wd) in enumerate(zip(cells, widths)):
        color = TXT
        if i == 8:
            color = RED if dm < 0 else GREEN
        if i == 10:
            color = RED if pv < 0.05 else DIM
        d.text((cx, ty), cell, font=F(12), fill=color)
        cx += wd
    ty += 25

note = ("三只这一档 100 次均值只有 1.4%、中位 0.06%，仅 51% 的种子能赚钱——20 个种子时看到的 4.5% 是抽样偏差；"
        "7~9 只才是稳定区间（中位 2.7~3.1%、八成以上种子为正）。")
ty += 6
d.text((60, ty), note[:74], font=F(13), fill=DIM)
d.text((60, ty + 26), note[74:], font=F(13), fill=DIM)
d.text((60, ty + 52), "v3 在 9 个仓位档上全部低于 v2（符号检验 p=0.004），配对 t 检验 8/9 档显著。",
       font=F(13), fill=DIM)

img.save(HERE / "chart_s100.png")
print("saved", HERE / "chart_s100.png")
