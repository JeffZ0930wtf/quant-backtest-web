"""b1-gate 成本换成真实模型：佣金万0.8 + 印花税(2023-08-28 起万5) + 过户费万0.1。"""

from pathlib import Path

path = Path.home() / "private" / "qbw" / "app" / "strategy" / "b1_gate.py"
text = path.read_text(encoding="utf-8")

# 1) 默认参数
text = text.replace(
    '    "cost_bps": 2.0,\n',
    '    "cost_bps": 2.0,\n    "cost_model": "real",\n',
    1,
)

# 2) 函数签名（run_b1_gate_backtest）
text = text.replace(
    "    seed: int = 42,\n    cost_bps: float = 2.0,\n) -> Dict[str, Any]:",
    "    seed: int = 42,\n    cost_bps: float = 2.0,\n    cost_model: str = \"real\",\n) -> Dict[str, Any]:",
    1,
)

# 3) 成本函数
old = "    cost = float(cost_bps) / 1e4\n"
new = '''    flat_cost = float(cost_bps) / 1e4
    if cost_model == "real":
        #: 佣金万 0.8（最低 5 元，本例单笔 5 万以上，最低佣金不binding）+ 过户费万 0.1
        def _buy_cost(_date: int) -> float:
            return 0.00008 + 0.00001

        def _sell_cost(date: int) -> float:
            #: 印花税：2023-08-28 起由千 1 降为万 5
            stamp = 0.0005 if date >= 20230828 else 0.001
            return 0.00008 + 0.00001 + stamp

    else:
        def _buy_cost(_date: int) -> float:
            return flat_cost

        def _sell_cost(_date: int) -> float:
            return flat_cost

'''
assert old in text
text = text.replace(old, new, 1)

# 4) _sell_fraction 内
text = text.replace(
    "        cash += half * price * (1.0 - cost)",
    "        cash += half * price * (1.0 - _sell_cost(date_ints[index]))",
    1,
)
text = text.replace(
    '                "ret": (price * (1.0 - cost)) / (pos.entry_price * (1.0 + cost)) - 1.0,',
    '                "ret": (price * (1.0 - _sell_cost(date_ints[index])))'
    ' / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,',
    1,
)

# 5) 主出场
text = text.replace(
    "            proceeds = pos.shares * price * (1.0 - cost)",
    "            proceeds = pos.shares * price * (1.0 - _sell_cost(date_int))",
    1,
)
text = text.replace(
    '                    "ret": (price * (1.0 - cost)) / (pos.entry_price * (1.0 + cost)) - 1.0,',
    '                    "ret": (price * (1.0 - _sell_cost(date_int)))'
    ' / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,',
    1,
)

# 6) 补回
text = text.replace(
    "                lots = math.floor(min(need, cash / (price * (1.0 + cost))) / 100.0) * 100.0",
    "                lots = math.floor(min(need, cash / (price * (1.0 + _buy_cost(date_int)))) / 100.0) * 100.0",
    1,
)
text = text.replace(
    "                amount = lots * price * (1.0 + cost)",
    "                amount = lots * price * (1.0 + _buy_cost(date_int))",
    1,
)

# 7) 开仓
text = text.replace(
    "                    shares = math.floor(budget * (1.0 - cost) / price / 100.0) * 100.0",
    "                    shares = math.floor(budget * (1.0 - _buy_cost(date_int)) / price / 100.0) * 100.0",
    1,
)
text = text.replace(
    "                    amount = shares * price * (1.0 + cost)",
    "                    amount = shares * price * (1.0 + _buy_cost(date_int))",
    1,
)
text = text.replace(
    "                        amount = shares * price * (1.0 + cost)",
    "                        amount = shares * price * (1.0 + _buy_cost(date_int))",
    1,
)

# 8) 期末会计平仓
text = text.replace(
    '                "ret": (pos.last_close * (1.0 - cost)) / (pos.entry_price * (1.0 + cost)) - 1.0,',
    '                "ret": (pos.last_close * (1.0 - _sell_cost(date_ints[-1])))'
    ' / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,',
    1,
)

# 9) 策略 dataclass + run 透传
text = text.replace(
    "    stop_loss: float = 10.0\n    big_drop: float = 0.0",
    "    stop_loss: float = 10.0\n    big_drop: float = 0.0",
    1,
)
text = text.replace(
    "            cost_bps=self.cost_bps,",
    "            cost_bps=self.cost_bps,\n            cost_model=self.cost_model,",
    1,
)
if "cost_model: str = \"real\"" not in text.split("class B1GateStrategy")[-1][:2000]:
    text = text.replace(
        "    cost_bps: float = 2.0\n",
        "    cost_bps: float = 2.0\n    cost_model: str = \"real\"\n",
        1,
    )

path.write_text(text, encoding="utf-8")
print("patched", text.count("_sell_cost("), "_sell_cost uses")
