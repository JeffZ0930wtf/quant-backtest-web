"""画 v3 网格对比图：全历史 / 近三年，v3 新规则 vs v2 关闭白线规则。"""

import csv
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
S = 1.6
W, H = int(1500 * 1.0), int(980 * 1.0)
BG, PANEL, GRID = (11, 15, 23), (16, 22, 33), (30, 40, 56)
TXT, DIM = (226, 232, 240), (140, 152, 170)
ORANGE, BLUE, GREEN, RED = (245, 166, 35), (78, 154, 241), (52, 199, 137), (239, 68, 68)

FONT_PATHS = ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
_cache = {}


def F(size):
    size = int(size * S)
    if size in _cache:
        return _cache[size]
    for path in FONT_PATHS:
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


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

rows = list(csv.DictReader(open(HERE / "white_trim_agg.csv", encoding="utf-8")))
agg = {}
for r in rows:
    agg[(r["window"], r["mode"], int(r["positions"]))] = {
        "cagr": float(r["cagr"]) * 100,
        "total": float(r["total"]) * 100,
        "mdd": float(r["mdd"]) * 100,
        "win": float(r["win"]) * 100,
        "readd": float(r["readd"]),
        "trades": float(r["trades"]),
    }

d.text((40, 30), "白线减1/3 + 新B1补回 + 黄线清仓（v3）· 3~10 只 × 20 次均值", font=F(26), fill=TXT)
d.text((40, 74), "对照 v2 = 关闭白线减仓（黄线直接清仓）；两版都是阴线减到 1/3、阳线三档、两日确认",
       font=F(14), fill=DIM)

panels = [("full", "全历史 2014-04 ~ 2026-12", (60, 150, 720, 512)),
          ("recent", "近三年 2024-01 ~ 2026-12", (800, 150, 1460, 512))]

for window, title, (x0, y0, x1, y1) in panels:
    d.text((x0 + 10, y0 - 44), title, font=F(16), fill=TXT)
    vals = [agg[(window, m, p)]["cagr"] for m in ("v3", "v2") for p in range(3, 11)]
    lo, hi = min(vals), max(vals)
    pad = max((hi - lo) * 0.18, 1.5)
    lo, hi = lo - pad, hi + pad
    d.rectangle([x0, y0, x1, y1], outline=GRID, fill=PANEL)

    def px(p):
        return x0 + 46 + (p - 3) * (x1 - x0 - 70) / 7

    def py(v):
        return y1 - 40 - (v - lo) / (hi - lo) * (y1 - y0 - 70)

    step = (hi - lo) / 5
    for k in range(6):
        v = lo + step * k
        y = py(v)
        d.line([(x0 + 40, y), (x1 - 12, y)], fill=GRID)
        d.text((x0 + 34, y), f"{v:.1f}%", font=F(12), fill=DIM, anchor="rm")
    for p in range(3, 11):
        d.text((px(p), y1 - 22), f"{p}只", font=F(13), fill=DIM, anchor="ma")

    for mode, color, label in (("v3", ORANGE, "v3 新规则"), ("v2", BLUE, "v2 关闭白线")):
        pts = [(px(p), py(agg[(window, mode, p)]["cagr"])) for p in range(3, 11)]
        d.line(pts, fill=color, width=4)
        for p, (x, y) in zip(range(3, 11), pts):
            d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=color)
    best_p = max(range(3, 11), key=lambda p: agg[(window, "v3", p)]["cagr"])
    bx = px(best_p) + 12
    d.text((bx, py(agg[(window, "v3", best_p)]["cagr"]) - 10),
           f"{best_p}只 {agg[(window,'v3',best_p)]['cagr']:.1f}%", font=F(13), fill=ORANGE, anchor="lb")

# 图例
lx, ly = 60, 552
for color, label in ((ORANGE, "v3 新规则（白线减1/3 + 补回 + 黄线清仓）"), (BLUE, "v2 对照（黄线直接清仓）")):
    d.line([(lx, ly + 8), (lx + 34, ly + 8)], fill=color, width=4)
    d.text((lx + 44, ly + 8), label, font=F(13), fill=color, anchor="lm")
    ly += 30

# 表：全历史关键数字
ty = 646
d.text((60, ty), "全历史均值（总收益 / 年化 / 回撤 / 补回次数）", font=F(15), fill=TXT)
ty += 30
heads = ["只数", "v3 总收益", "v3 年化", "v3 回撤", "v3 补回", "v2 总收益", "v2 年化", "v2 回撤", "差值"]
widths = [70, 120, 110, 110, 100, 120, 110, 110, 90]
cx = 60
for head, wd in zip(heads, widths):
    d.text((cx, ty), head, font=F(12), fill=DIM)
    cx += wd
ty += 24
for p in range(3, 11):
    a, b = agg[("full", "v3", p)], agg[("full", "v2", p)]
    cells = [f"{p}只", f"{a['total']:+.0f}%", f"{a['cagr']:.1f}%", f"{a['mdd']:.1f}%",
             f"{a['readd']:.0f}", f"{b['total']:+.0f}%", f"{b['cagr']:.1f}%", f"{b['mdd']:.1f}%",
             f"{a['cagr']-b['cagr']:+.1f}pp"]
    cx = 60
    color = GREEN if a["cagr"] > b["cagr"] else RED
    for i, (cell, wd) in enumerate(zip(cells, widths)):
        d.text((cx, ty), cell, font=F(12), fill=TXT if i < 8 else color)
        cx += wd
    ty += 24

img.save(HERE / "chart_white_trim.png")
print("saved", HERE / "chart_white_trim.png")
