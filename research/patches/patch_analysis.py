from pathlib import Path

route = Path("app/api/routes/backtest.py")
text = route.read_text(encoding="utf-8")

if "from app.backtest.analysis import analyze_trades" not in text:
    anchor = "from app.backtest.unified import UnifiedBacktest"
    assert text.count(anchor) == 1, text.count(anchor)
    text = text.replace(anchor, anchor + "\nfrom app.backtest.analysis import analyze_trades")

old = '''    payload = result.to_dict()
    payload["payload"]["entry"] = "backtest/run"'''
assert text.count(old) == 1
text = text.replace(
    old,
    '''    payload = result.to_dict()
    payload["trade_analysis"] = analyze_trades(result.trades)
    payload["payload"]["entry"] = "backtest/run"''',
)
route.write_text(text, encoding="utf-8")

# hold_days 默认改成 999（等于不用 3 日规则）
gate = Path("app/strategy/b1_gate.py")
gtext = gate.read_text(encoding="utf-8")
for old_line, new_line in (
    ('    "hold_days": 3,', '    "hold_days": 999,'),
    ("    hold_days: int = 3\n", "    hold_days: int = 999\n"),
    ("    hold_days: int = 3,\n", "    hold_days: int = 999,\n"),
):
    gtext = gtext.replace(old_line, new_line)
gate.write_text(gtext, encoding="utf-8")
print("patched route + hold_days default")
