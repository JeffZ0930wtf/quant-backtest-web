import os, json, numpy as np, pandas as pd
import _research_paths as paths
BASE = str(paths.RESEARCH_ROOT)
DATA = str(paths.AMV_BT_DATA_DIR)
cal = json.load(open(os.path.join(DATA, 'calendar.json')))
amv = pd.Series(np.load(os.path.join(DATA, 'amv_partial.npy')), index=pd.to_datetime(cal))
amv = amv[amv > 0]
pct = amv.pct_change() * 100
print('level first/last', round(amv.iloc[0] / 1e12, 2), round(amv.iloc[-1] / 1e12, 2), 'trillion')
print('\ntop 10 up days:')
print(pct.nlargest(10).round(2).to_string())
print('\ntop 10 down days:')
print(pct.nsmallest(10).round(2).to_string())
print('\nyearly level (trillion):')
print((amv.groupby(amv.index.year).last() / 1e12).round(2).to_string())
