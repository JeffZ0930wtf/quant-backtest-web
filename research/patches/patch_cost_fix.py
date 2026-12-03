"""修 b1_gate 里最后一处遗漏的 cost 引用（期末记账性平仓）。"""

from pathlib import Path

path = Path.home() / "private" / "qbw" / "app" / "strategy" / "b1_gate.py"
text = path.read_text(encoding="utf-8")
old = "        cash += pos.shares * pos.last_close * (1.0 - cost)"
new = "        cash += pos.shares * pos.last_close * (1.0 - _sell_cost(last_int))"
assert old in text
text = text.replace(old, new, 1)
path.write_text(text, encoding="utf-8")
print("ok")

# 策略层仍然用 cost_bps 记账（fee 字段），保持一致性：改成真实成本
old2 = """        cost = float(self.cost_bps) / 1e4"""
new2 = """        cost = float(self.cost_bps) / 1e4  # 仅用于成交记录的 fee 展示"""
if old2 in text:
    text = text.replace(old2, new2, 1)
    path.write_text(text, encoding="utf-8")
    print("annotated")
