"""0AMV 的 MACD 水上二次金叉：先看信号长什么样、有没有信息量。"""
import os
import numpy as np, pandas as pd
import backtest as B

import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
amv = B.load_amv()
px = B.load_px('etf512100_qfq')
idx = B.load_px('csi1000')['close'].reindex(amv.index).ffill()


def macd(s, fast=12, slow=26, sig=9):
    dif = s.ewm(span=fast, adjust=False).mean() - s.ewm(span=slow, adjust=False).mean()
    dea = dif.ewm(span=sig, adjust=False).mean()
    return dif, dea, dif - dea


dif, dea, hist = macd(amv)
cross_up = (dif > dea) & (dif.shift(1) <= dea.shift(1))
water = (dif > 0) & (dea > 0)

# 水上阶段：从 DIF 上穿 0 开始，到下穿 0 结束；阶段内第几次金叉
phase = np.zeros(len(dif), dtype=int)
cnt = 0
cur = 0
up = (dif > 0).values
for i in range(len(dif)):
    if up[i]:
        if cur == 0:
            cnt = 0
        cur = 1
    else:
        cur = 0
    if cross_up.values[i]:
        cnt += 1
    phase[i] = cnt if cur else 0
phase = pd.Series(phase, index=dif.index)

g1 = cross_up & water & (phase == 1)
g2 = cross_up & water & (phase == 2)
g3 = cross_up & water & (phase >= 3)

print('=== 0AMV MACD 金叉统计（2014-04 ~ 2026-11）===')
print(f'金叉总数 {int(cross_up.sum())}；其中水上 {int((cross_up & water).sum())}')
print(f'水上第1次 {int(g1.sum())}、第2次 {int(g2.sum())}、第3次及以后 {int(g3.sum())}')

sub = g2[g2].index
sub = sub[sub >= pd.Timestamp('2014-10-20')]
print(f'\n回测期内水上二次金叉 {len(sub)} 次：')
for t in sub:
    j = idx.index.get_loc(t)
    f5 = idx.iloc[min(j + 5, len(idx) - 1)] / idx.iloc[j] - 1
    f20 = idx.iloc[min(j + 20, len(idx) - 1)] / idx.iloc[j] - 1
    print(f'  {t.date()}  DIF={dif[t]:.0f}  DEA={dea[t]:.0f}  之后5日 {f5*100:+5.1f}%  20日 {f20*100:+5.1f}%')

print('\n=== 前瞻收益对比（中证1000指数，全样本 vs 二次金叉日）===')
base = pd.DataFrame({'f5': idx.shift(-5) / idx - 1, 'f10': idx.shift(-10) / idx - 1, 'f20': idx.shift(-20) / idx - 1})
sel = base.loc[[t for t in sub if t in base.index]]
print('全样本均值:', (base.mean() * 100).round(2).to_dict(), f'N={base["f5"].notna().sum()}')
print('二次金叉日:', (sel.mean() * 100).round(2).to_dict(), f'N={len(sel)}')
print('全样本胜率:', (base > 0).mean().round(3).to_dict())
print('二次金叉胜率:', (sel > 0).mean().round(3).to_dict())

# 与 +4% 进场信号的重合度
pct = amv.pct_change() * 100
entry_now = (pct >= 4) | (pct + pct.shift(1) >= 4)
ov = pd.DataFrame({'g2': g2, 'entry': entry_now})
print('\n二次金叉当天是否同时是 +4% 进场信号：', int((ov['g2'] & ov['entry']).sum()), '/', int(ov['g2'].sum()))
print('二次金叉日在「已持仓」状态下的比例，见回测。')

print('\n=== MACD 参数微调：水上二次金叉次数 ===')
for fast, slow, sg in [(12, 26, 9), (8, 17, 9), (16, 34, 9)]:
    d2, a2, _ = macd(amv, fast, slow, sg)
    cu = (d2 > a2) & (d2.shift(1) <= a2.shift(1))
    wt = (d2 > 0) & (a2 > 0)
    upv = (d2 > 0).values
    ph = np.zeros(len(d2), dtype=int)
    c = 0; cur = 0
    for i in range(len(d2)):
        if upv[i]:
            if cur == 0:
                c = 0
            cur = 1
        else:
            cur = 0
        if cu.values[i]:
            c += 1
        ph[i] = c if cur else 0
    ph = pd.Series(ph, index=d2.index)
    print(f'  {fast}/{slow}/{sg}: 水上金叉 {int((cu&wt).sum())}，二次 {int((cu&wt&(ph==2)).sum())}')
