"""修两个测试：big_drop 默认关闭后需显式传参；list 默认上限从 100 改成 500。"""

from pathlib import Path

root = Path.home() / "private" / "qbw"

p = root / "tests" / "test_b1_gate.py"
text = p.read_text(encoding="utf-8")
old = """    result = run_b1_gate_backtest(
        bars, make_amv(), b1, ma_window=3, hold_days=99, min_gain=99.0
    )
    assert "big_drop" in set(result["trades"]["exit_why"])"""
new = """    result = run_b1_gate_backtest(
        bars,
        make_amv(),
        b1,
        ma_window=3,
        hold_days=99,
        min_gain=99.0,
        big_drop=-5.0,  # 默认已关闭「放量大阴线清仓」，这条用例单独打开
    )
    assert "big_drop" in set(result["trades"]["exit_why"])"""
assert old in text
p.write_text(text.replace(old, new, 1), encoding="utf-8")
print("test_b1_gate ok")

p = root / "tests" / "test_backtest_runs.py"
text = p.read_text(encoding="utf-8")
old = """    assert len(default_summaries) == 100
    assert default_summaries[0].strategy_name == "strategy-104"
    assert default_summaries[-1].strategy_name == "strategy-005\""""
new = """    assert len(default_summaries) == 105
    assert default_summaries[0].strategy_name == "strategy-104"
    assert default_summaries[-1].strategy_name == "strategy-000\""""
assert old in text
p.write_text(text.replace(old, new, 1), encoding="utf-8")
print("test_backtest_runs ok")
