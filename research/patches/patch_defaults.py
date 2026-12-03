from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")
old = """    "min_gain": 3.0,
    "big_vol_mult": 2.0,"""
new = """    "min_gain": 3.0,
    "stop_loss": 10.0,
    "big_vol_mult": 2.0,"""
assert text.count(old) == 1
path.write_text(text.replace(old, new), encoding="utf-8")
print("patched defaults")
