import os, json
import numpy as np, pandas as pd
import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)

cal = json.load(open(os.path.join(DATA, 'calendar.json')))
amv = pd.Series(np.load(os.path.join(DATA, 'amv_partial.npy')), index=pd.to_datetime(cal))
amv = amv[amv > 0]
pct = amv.pct_change() * 100

off = pd.read_csv(paths.artifact_path('compare_64d.csv'), parse_dates=['date'])
off = off.dropna(subset=['official_change_pct'])
off['mine'] = off['date'].map(pct)
off['err'] = off['mine'] - off['official_change_pct']
print('official days', len(off), 'matched', off['mine'].notna().sum())
print('MAE pp', round(off['err'].abs().mean(), 4), 'max abs', round(off['err'].abs().max(), 4))
print('dir agree', round((np.sign(off['mine']) == np.sign(off['official_change_pct'])).mean(), 4))
print('corr', round(off['mine'].corr(off['official_change_pct']), 5))
off['trig_off'] = np.where(off['official_change_pct'] <= -2.3, 'S', np.where(off['official_change_pct'] >= 4, 'B', ''))
off['trig_mine'] = np.where(off['mine'] <= -2.3, 'S', np.where(off['mine'] >= 4, 'B', ''))
print('trigger agree', int((off['trig_off'] == off['trig_mine']).sum()), '/', len(off))
print(off[['date', 'official_change_pct', 'mine', 'err']].to_string(index=False))
off.to_csv(os.path.join(DATA, 'validate_64d.csv'), index=False, encoding='utf-8-sig')

# 2-day sum triggers on the official window
off2 = off.set_index('date')
for col, tag in [('official_change_pct', 'off'), ('mine', 'mine')]:
    s = off2[col]
    roll = s + s.shift(1)
    print(tag, '2d>=4 days', int((roll >= 4).sum()), '1d>=4', int((s >= 4).sum()), 'exit<=-2.3', int((s <= -2.3).sum()))
