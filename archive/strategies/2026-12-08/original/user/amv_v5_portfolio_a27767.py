# 由回测页「另存为策略」生成：内置策略的参数包装。
# 保存后这里就是完整源码；改参数、换 base，或改成普通 Strategy 都可以。
from app.strategy.api import PresetStrategy


class Preset_amv_v5_portfolio_a27767(PresetStrategy):
    key = 'amv_v5_portfolio_a27767'
    label = 'AMV v5 多指数组合 副本'
    description = '基于内置策略 amv-v5-portfolio 的我的策略；可以改 base / params / universe，也可以改成普通 Strategy。'
    base = 'amv-v5-portfolio'
    params = {'sleeves': 'idx2000:0.7,idx500:0.2,idx300:0.1', 'entry_threshold': 4.0, 'entry_floor': 2.0, 'peak_stop': 0.04, 'ma_window': 10, 'amv_stop': -2.3, 'two_day_exit': 3.4, 'two_day_floor': 1.5, 'rebalance': 'none', 'cost_bps': 0.8, 'amv_path': '/home/qbw-user/private/qbw/amv_bt/data/amv_partial.npy', 'calendar_path': '/home/qbw-user/private/qbw/amv_bt/data/calendar.json'}
    universe = []
