"""v4 基准完整收益曲线。"""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
S, W, H = 1.6, 1500, 1000
BG, PANEL, GRID = (11, 15, 23), (16, 22, 33), (30, 40, 56)
TXT, DIM = (226, 232, 240), (140, 152, 170)
ORANGE, BLUE, RED = (245, 166, 35), (78, 154, 241), (239, 68, 68)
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


o = json.loads((HERE / "v4_curve.json").read_text(encoding="utf-8"))
dates, vals, idx, dd = o["dates"], o["values"], o["index"], o["dd"]
m = o["metrics"]
img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

d.text((40, 22), "B1 + 0AMV 策略 v4 · 完整收益曲线", font=F(23), fill=TXT)
d.text((40, 62), "12 只 · 前复权 · J<13 · 真实成本 · 0AMV 出清次日收盘全清 · 2014-04 ~ 2026-12",
       font=F(13), fill=DIM)

# ---------------- 净值 ----------------
x0, y0, x1, y1 = 66, 112, 1440, 470
px = lambda i: x0 + i * (x1 - x0) / (len(vals) - 1)
vmax = max(max(vals), max(v for v in (idx or [0]) if v))
py = lambda v: y1 - 24 - (v - 0.6) / (vmax * 1.02 - 0.6) * (y1 - y0 - 34)
d.rectangle([x0, y0, x1, y1], outline=GRID, fill=PANEL)
for g in (0.6, 0.8, 1.0, 1.2, 1.6, 2.0, 2.6):
    if g > vmax * 1.02:
        continue
    d.line([(x0, py(g)), (x1, py(g))], fill=GRID)
    d.text((x0 - 8, py(g)), f"{g:.1f}", font=F(10), fill=(170, 182, 200), anchor="rm")
if idx:
    d.line([(px(i), py(v)) for i, v in enumerate(idx) if v], fill=(120, 130, 150), width=2)
d.line([(px(i), py(v)) for i, v in enumerate(vals)], fill=ORANGE, width=2)
for yy in ("2015", "2018", "2021", "2024"):
    ids = [i for i, dt in enumerate(dates) if dt.startswith(yy)]
    if ids:
        d.text((px(ids[0]) + 8, y1 - 14), yy, font=F(10), fill=DIM, anchor="lm")

d.text((x1 - 300, y0 + 10), f"策略 {m['total_return']*100:+.0f}%（年化 {m['cagr']*100:.1f}%）",
       font=F(12), fill=ORANGE)
d.text((x1 - 300, y0 + 34), f"中证1000 {(idx[-1]/idx[0]-1)*100 if idx else 0:+.0f}%",
       font=F(12), fill=(150, 160, 178))

# ---------------- 回撤 ----------------
cx0, cy0, cx1, cy1 = 66, 512, 1440, 626
d.text((cx0, cy0 - 26), f"回撤（最深 {m['max_drawdown']*100:.1f}%）", font=F(13), fill=TXT)
d.rectangle([cx0, cy0, cx1, cy1], outline=GRID, fill=PANEL)
low = min(dd)
cyd = lambda v: cy0 + (cy1 - cy0) * (v / low if low < 0 else 0)
pts = [(px(i), cyd(v)) for i, v in enumerate(dd)]
d.polygon(pts + [(px(len(dd) - 1), cy0), (px(0), cy0)], fill=(60, 26, 30))
d.line(pts, fill=(226, 110, 110), width=1)
d.text((cx0 - 8, cy0 + 2), "0%", font=F(9), fill=(170, 182, 200), anchor="rm")
d.text((cx0 - 8, cy1 - 2), f"{low*100:.0f}%", font=F(9), fill=(170, 182, 200), anchor="rm")

# ---------------- 逐年 ----------------
ax0, ay0, ax1, ay1 = 66, 676, 1440, 916
d.text((ax0, ay0 - 26), "逐年收益：策略（橙） vs 中证1000（灰）", font=F(13), fill=TXT)
d.rectangle([ax0, ay0, ax1, ay1], outline=GRID, fill=PANEL)
years = sorted(o["yearly"])
sy = {}
for y in years:
    a, b = o["yearly"][y]
    sy[y] = b / a - 1.0
iy = {}
for y in years:
    ids = [i for i, dt in enumerate(dates) if dt.startswith(y) and idx and idx[i]]
    if ids:
        iy[y] = idx[ids[-1]] / idx[ids[0]] - 1.0
lo = min(min(sy.values()), min(iy.values()) if iy else 0, 0) - 0.05
hi = max(max(sy.values()), max(iy.values()) if iy else 0) + 0.05
vy = lambda v: ay1 - 26 - (v - lo) / (hi - lo) * (ay1 - ay0 - 40)
d.line([(ax0 + 34, vy(0)), (ax1 - 6, vy(0))], fill=(70, 82, 102))
n = len(years)
bw = (ax1 - ax0 - 60) / n / 2.3
for i, y in enumerate(years):
    cx = ax0 + 40 + i * (ax1 - ax0 - 60) / n
    for k, (v, col) in enumerate(((sy[y], ORANGE), (iy.get(y, 0.0), (120, 130, 150)))):
        x = cx + k * bw
        d.rectangle([x, vy(max(v, 0)), x + bw * 0.88, vy(min(v, 0))], fill=col)
    d.text((cx + bw * 0.5, ay1 - 16), y[2:], font=F(9), fill=DIM, anchor="ma")

notes = [
    f"年化 {m['cagr']*100:.2f}% · 总收益 {m['total_return']*100:+.1f}% · 最大回撤 {m['max_drawdown']*100:.1f}% · "
    f"夏普 {m['sharpe']:.2f} · 卡玛 {m['calmar']:.2f} · 平均仓位 {m['exposure']*100:.1f}%",
    f"1517 笔交易 · 胜率 {m['win_rate']*100:.1f}% · 单笔均值 {m['avg_trade_return']*100:+.2f}% · "
    f"盈亏比 {m['profit_factor']:.2f} · 年化波动 {m['volatility']*100:.1f}%",
    "这是 seed 42 的单条曲线；100 个随机种子的均值是年化 8.39%、回撤 −40.0%，本曲线略低于均值。",
]
ny = 936
for line in notes[:2]:
    d.text((66, ny), line, font=F(12), fill=DIM)
    ny += 26
img.save(HERE / "chart_v4_curve.png")
print("saved")
