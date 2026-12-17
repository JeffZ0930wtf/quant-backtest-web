"""兼容旧策略的候选与抽样接口。"""

from strategies.blocks.selection.b1 import b1_candidates
from strategies.blocks._prices import above_average
from strategies.blocks.selection.index_ma import select_indices
from strategies.blocks.selection.ranking import pick_candidates
