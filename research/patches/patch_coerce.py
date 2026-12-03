from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")
old = """        elif key in {
            "min_gain",
            "big_vol_mult","""
new = """        elif key in {
            "min_gain",
            "stop_loss",
            "big_vol_mult","""
assert text.count(old) == 1
path.write_text(text.replace(old, new), encoding="utf-8")
print("patched coerce list")
