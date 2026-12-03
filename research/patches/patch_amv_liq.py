from pathlib import Path

p = Path.home() / "private/qbw/app/strategy/b1_gate.py"
s = p.read_text(encoding="utf-8")

# 1) 参数默认值
if '"amv_liquidate"' not in s:
    s = s.replace(
        '    "cost_model": "real",',
        '    "cost_model": "real",\n    "amv_liquidate": False,',
        1,
    )

# 2) 函数签名
if "amv_liquidate: bool = False,\n" not in s:
    s = s.replace(
        '    cost_model: str = "real",\n',
        '    cost_model: str = "real",\n    amv_liquidate: bool = False,\n',
        1,
    )

# 3) 标签
if '"amv_exit"' not in s:
    s = s.replace(
        '    "ma_break": "连续跌破黄线·清仓",',
        '    "ma_break": "连续跌破黄线·清仓",\n    "amv_exit": "0AMV 出清信号·全部清仓",',
        1,
    )

# 4) 状态变量
if "liquidate_pending = False" not in s:
    s = s.replace("    gate = False\n", "    gate = False\n    liquidate_pending = False\n", 1)

# 5) 清仓执行块（放在 gate 更新之后、个股离场之前）
marker = "        # ---- 个股离场（收盘价） -------------------------------------\n"
block = '''        # ---- 0AMV 出清：昨日出现离场信号 → 今日收盘全部清仓 ----------
        if amv_liquidate and liquidate_pending and positions:
            for code in list(positions):
                pos = positions[code]
                series = bars.get(code)
                if series is None:
                    continue
                j = _index_of(series, date_int)
                if j < 0:
                    continue
                price = float(series["close"][j])
                if math.isnan(price) or price <= 0:
                    continue
                proceeds = pos.shares * price * (1.0 - _sell_cost(date_int))
                cash += proceeds
                traded_amount += pos.shares * price
                trades.append(
                    {
                        "code": code,
                        "entry_date": pos.entry_date,
                        "exit_date": date_text,
                        "entry_price": pos.entry_price,
                        "exit_price": price,
                        "shares": pos.shares,
                        "days": i - pos.entry_index,
                        "exit_why": "amv_exit",
                        "ret": (price * (1.0 - _sell_cost(date_int)))
                        / (pos.entry_price * (1.0 + _buy_cost(0))) - 1.0,
                    }
                )
                positions.pop(code, None)
        liquidate_pending = bool(exits[i])

'''
if "0AMV 出清：昨日出现离场信号" not in s:
    s = s.replace(marker, block + marker, 1)

p.write_text(s, encoding="utf-8")
print("patched", "amv_liquidate" in s, "liquidate_pending" in s)
