"""v3 vs v2 全仓位档（1~10 只）对比图。"""

import csv
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
S, W, H = 1.6, 1500, 1120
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


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
rows = list(csv.DictReader(open(HERE / "white_trim_agg_all.csv", encoding="utf-8")))
agg = {(r["window"], r["mode"], int(r["positions"])): {
    "cagr": float(r["cagr"]) * 100, "total": float(r["total"]) * 100,
    "mdd": float(r["mdd"]) * 100, "win": float(r["win"]) * 100,
    "readd": float(r["readd"]), "trades": float(r["trades"])} for r in rows}
POS = list(range(1, 11))

d.text((40, 30), "白线减1/3 + 新B1补回 + 黄线清仓（v3）· 1~10 只 × 20 次均值", font=F(26), fill=TXT)
d.text((40, 74), "对照 v2 = 关闭白线减仓；两版都用阴线减到1/3、阳线三档、两日确认、止损 11%", font=F(14), fill=DIM)

for window, title, (x0, y0, x1, y1) in [
        ("full", "全历史 2014-04 ~ 2026-12", (60, 150, 720, 500)),
        ("recent", "近三年 2024-01 ~ 2026-12", (800, 150, 1460, 500))]:
    d.text((x0 + 10, y0 - 44), title, font=F(16), fill=TXT)
    vals = [agg[(window, m, p)]["cagr"] for m in ("v3", "v2") for p in POS]
    lo, hi = min(vals), max(vals)
    pad = max((hi - lo) * 0.16, 1.0)
    lo, hi = lo - pad, hi + pad
    d.rectangle([x0, y0, x1, y1], outline=GRID, fill=PANEL)

    px = lambda p: x0 + 46 + (p - 1) * (x1 - x0 - 70) / 9
    py = lambda v: y1 - 40 - (v - lo) / (hi - lo) * (y1 - y0 - 70)

    step = (hi - lo) / 5
    for k in range(6):
        v = lo + step * k
        d.line([(x0 + 40, py(v)), (x1 - 12, py(v))], fill=GRID)
        d.text((x0 + 34, py(v)), f"{v:.1f}%", font=F(12), fill=DIM, anchor="rm")
    for p in POS:
        d.text((px(p), y1 - 22), f"{p}", font=F(12), fill=DIM, anchor="ma")

    for mode, color in (("v3", ORANGE), ("v2", BLUE)):
        pts = [(px(p), py(agg[(window, mode, p)]["cagr"])) for p in POS]
        d.line(pts, fill=color, width=4)
        for x, y in pts:
            d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=color)
    best_p = max(POS, key=lambda p: agg[(window, "v3", p)]["cagr"])
    d.text((px(best_p) + 13, py(agg[(window, "v3", best_p)]["cagr"]) - 18),
           f"{best_p}只 {agg[(window,'v3',best_p)]['cagr']:.1f}%",
           font=F(13), fill=ORANGE, anchor="lb")

lx, ly = 60, 540
for color, label in ((ORANGE, "v3 新规则（白线减1/3 + 补回 + 黄线清仓）"), (BLUE, "v2 对照（黄线直接清仓）")):
    d.line([(lx, ly + 8), (lx + 34, ly + 8)], fill=color, width=4)
    d.text((lx + 44, ly + 8), label, font=F(13), fill=color, anchor="lm")
    ly += 30

ty = 630
d.text((60, ty), "全历史均值（年化 / 回撤 / 胜率 / 补回次数 / 成交笔数）", font=F(15), fill=TXT)
ty += 30
heads = ["只数", "v3 年化", "v3 回撤", "v3 胜率", "v3 补回", "v3 笔数",
         "v2 年化", "v2 回撤", "v2 笔数", "差值"]
widths = [70, 100, 100, 100, 95, 95, 100, 100, 95, 95]
cx = 60
for head, wd in zip(heads, widths):
    d.text((cx, ty), head, font=F(12), fill=DIM)
    cx += wd
ty += 26
for p in POS:
    a, b = agg[("full", "v3", p)], agg[("full", "v2", p)]
    cells = [f"{p}", f"{a['cagr']:.1f}%", f"{a['mdd']:.1f}%", f"{a['win']:.1f}%",
             f"{a['readd']:.0f}", f"{a['trades']:.0f}", f"{b['cagr']:.1f}%",
             f"{b['mdd']:.1f}%", f"{b['trades']:.0f}", f"{a['cagr']-b['cagr']:+.1f}pp"]
    cx = 60
    color = GREEN if a["cagr"] > b["cagr"] else RED
    for i, (cell, wd) in enumerate(zip(cells, widths)):
        d.text((cx, ty), cell, font=F(12), fill=TXT if i < 9 else color)
        cx += wd
    ty += 24

notes = [
    "近三年：3 只以上年化 22.9~26.1%；1 只只有 9.0%、2 只 17.4%——仓位越少，单票运气占比越大",
    "全历史：只有 3 只档 v3 略胜（+0.2pp），其余档位 v3 都低 0.1~1.3pp；1 只档两版都只有 0.6~1.0%、回撤约 -80%",
    "v3 的代价是换手：7 只档成交 741 变 1905 笔、补回 371 次/回测，摩擦约吃掉 1pp；换来的是胜率 +1.5pp、回撤基本不动",
]
ny = 968
for line in notes:
    d.text((60, ny), line, font=F(13), fill=DIM)
    ny += 30

img.save(HERE / "chart_white_trim_all.png")
print("saved", HERE / "chart_white_trim_all.png")
