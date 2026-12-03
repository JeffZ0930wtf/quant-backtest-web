from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")

old = "_DATA_DIR = Path(__file__).resolve().parents[2] / \"data\""
assert text.count(old) == 1
text = text.replace(
    old,
    "_DATA_DIR = _Path(__file__).resolve().parents[2] / \"data\"",
).replace(
    "from dataclasses import dataclass, fields",
    "from dataclasses import dataclass, fields\nfrom pathlib import Path as _Path",
)
path.write_text(text, encoding="utf-8")
print("fixed Path import")
