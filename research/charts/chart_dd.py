"""回撤从哪里来：净值/回撤路径 + 逐年 + 出场原因。"""

import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
S, W, H = 1.6, 1500, 1020
BG, PANEL, GRID = (11, 15, 23), (16, 22, 33), (30, 40, 56)
TXT, DIM = (226, 232, 240), (140, 152, 170)
ORANGE, BLUE, RED, GREEN = (245, 166, 35), (78, 154, 241), (239, 68, 68), (52, 199, 137)
FONTS = ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
_c = {}


def F(size):
    size = int(size * S)
    if size in _c:
        return _c[size]
    for p in FONTS:
        if Path(p).exists():
            try:
                f = ImageFont.truetype(p, size)
                _c[size] = f
                return f
            except Exception:
                continue
    f = ImageFont.load_default()
    _c[size] = f
    return f


eq = json.loads((HERE / "dd_equity.json").read_text(encoding="utf-8"))
attr = json.loads((HERE / "dd_attr.json").read_text(encoding="utf-8"))
dates, dds, held = eq["dates"], eq["dd"], eq["held"]
base = eq["values"][0]
values = [v / base for v in eq["values"]]
years = attr["years"]
exits = attr["by_exit"]

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
d.text((40, 24), "回撤到底从哪里来：10 只 · 真实成本 · 全历史", font=F(24), fill=TXT)
d.text((40, 66), "净值 1.0→1.61（年化 3.96%），最大回撤 −74.4%，从 2015-06 到 2024-09 一路没有收复",
       font=F(14), fill=DIM)

# ---- 上：净值 + 回撤阴影 -------------------------------------------------
x0, y0, x1, y1 = 60, 130, 1440, 470
px = lambda i: x0 + i * (x1 - x0) / (len(values) - 1)
vmax = max(values) * 1.02
py = lambda v: y1 - 30 - (v - 0.9) / (vmax - 0.9) * (y1 - y0 - 40)
d.rectangle([x0, y0, x1, y1], outline=GRID, fill=PANEL)
for g in (1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6):
    if g > vmax:
        continue
    d.line([(x0, py(g)), (x1, py(g))], fill=GRID)
    d.text((x0 - 8, py(g)), f"{g:.1f}", font=F(10), fill=(170, 182, 200), anchor="rm")

start_i = dates.index("20150604")
end_i = dates.index("20240923")
d.rectangle([px(start_i), y0 + 2, px(end_i), y1 - 2], fill=(52, 20, 24))
d.line([(px(i), py(v)) for i, v in enumerate(values)], fill=ORANGE, width=2)
for label, idx, anchor_x in (("2015-06 顶", start_i, -8), ("2024-09 底", end_i, 8)):
    d.line([(px(idx), y0), (px(idx), y1)], fill=(120, 80, 80))
    d.text((px(idx) + anchor_x, y0 + 10), label, font=F(11), fill=(225, 165, 165),
           anchor="rm" if anchor_x < 0 else "lm")
for y in ("2015", "2018", "2021", "2024", "2026"):
    ids = [i for i, dt in enumerate(dates) if dt.startswith(y)]
    if ids:
        d.text((px(ids[0]), y1 - 14), y, font=F(10), fill=DIM, anchor="ma")
d.text((x0 + 190, y0 + 12), "2015-06 → 2024-09：−74.4%，2263 个交易日，至今未收复",
       font=F(13), fill=(240, 185, 185))

# ---- 左下：逐年（策略 vs 指数） -----------------------------------------
ax0, ay0, ax1, ay1 = 60, 540, 780, 820
d.text((ax0, ay0 - 30), "逐年收益：策略（橙） vs 中证1000（灰）", font=F(14), fill=TXT)
d.rectangle([ax0, ay0, ax1, ay1], outline=GRID, fill=PANEL)
lo = min(min(r["strategy"] for r in years), min(r["index"] for r in years)) - 5
hi = max(max(r["strategy"] for r in years), max(r["index"] for r in years)) + 5
vy = lambda v: ay1 - 26 - (v - lo) / (hi - lo) * (ay1 - ay0 - 40)
if lo < 0 < hi:
    d.line([(ax0 + 30, vy(0)), (ax1 - 8, vy(0))], fill=(80, 90, 110))
n = len(years)
bw = (ax1 - ax0 - 50) / n / 2.2
for i, r in enumerate(years):
    cx = ax0 + 34 + i * (ax1 - ax0 - 50) / n
    for k, (v, col) in enumerate(((r["strategy"], ORANGE), (r["index"], (120, 130, 150)))):
        x = cx + k * bw
        d.rectangle([x, vy(max(v, 0)), x + bw * 0.86, vy(min(v, 0))], fill=col)
    d.text((cx + bw * 0.5, ay1 - 12), r["year"][2:], font=F(9), fill=DIM, anchor="ma")
for g in (-40, -20, 0, 20, 40, 60, 80):
    if lo <= g <= hi:
        d.line([(ax0 + 30, vy(g)), (ax1 - 8, vy(g))], fill=(24, 32, 46))
        d.text((ax0 + 26, vy(g)), f"{g}%", font=F(10), fill=(170, 182, 200), anchor="rm")

# ---- 右下：出场原因 ------------------------------------------------------
bx0, by0, bx1, by1 = 830, 540, 1440, 820
d.text((bx0, by0 - 30), "按出场原因：笔数（横条）与平均单笔收益", font=F(14), fill=TXT)
d.rectangle([bx0, by0, bx1, by1], outline=GRID, fill=PANEL)
order = ["ma_break", "shadow_bull_ma5", "shadow_bear", "stop_loss", "eod"]
label = {"ma_break": "破黄线", "shadow_bull_ma5": "阳线破5日线", "shadow_bear": "阴线减仓",
         "stop_loss": "止损", "eod": "期末"}
by = {r["exit_why"]: r for r in exits}
maxn = max(by[k]["n"] for k in order if k in by)
row_h = (by1 - by0 - 50) / len(order)
for i, k in enumerate(order):
    if k not in by:
        continue
    r = by[k]
    cy = by0 + 22 + i * row_h
    d.text((bx0 + 12, cy + 10), label[k], font=F(11), fill=TXT, anchor="lm")
    w = (bx1 - bx0 - 340) * (r["n"] / maxn) ** 0.5
    d.rectangle([bx0 + 108, cy, bx0 + 108 + max(w, 3), cy + 20],
                fill=ORANGE if r["mean"] > 0 else (150, 70, 70))
    if w > 300:
        d.text((bx0 + 100 + w, cy + 10), f"{r['n']} 笔",
               font=F(11), fill=(30, 24, 12), anchor="rm")
    else:
        d.text((bx0 + 116 + max(w, 3), cy + 10), f"{r['n']} 笔", font=F(11), fill=DIM, anchor="lm")
    tone = GREEN if r["mean"] > 0 else RED
    d.text((bx1 - 12, cy + 10), f"{r['mean']:+.1f}%", font=F(12), fill=tone, anchor="rm")

notes = [
    "归因（最大回撤段）：指数同期 −68.8%、平均仓位 43.7% → 市场 Beta 只解释 −30pp；剩下 −44pp 是选股与换手。",
    "逐年证据：2018 年 −37.2%（仓位 32.5%）、2021 年 −25.2%（指数还涨 17.8%）、2024 年 1-9 月 −28.5%。",
    "1081 笔破黄线出场，中位 −2.66%、76% 亏钱——是「温水磨损」；真正的大亏只有 9 次止损（均 −14.2%）。",
    "赚钱高度集中：阳线破5日线 14 笔均 +49.3%、阴线减仓 8 笔均 +29.3%——低胜率（26%）高盈亏比（1.48）。",
]
ny = 856
for line in notes:
    d.text((60, ny), line, font=F(13), fill=DIM)
    ny += 27

img.save(HERE / "chart_dd.png")
print("saved")
