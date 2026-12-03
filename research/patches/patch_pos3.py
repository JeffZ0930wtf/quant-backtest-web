from pathlib import Path

path = Path("app/strategy/b1_gate.py")
text = path.read_text(encoding="utf-8")

for old, new in (
    ('    "max_positions": 5,', '    "max_positions": 3,'),
    ("    max_positions: int = 5\n", "    max_positions: int = 3\n"),
    ("    max_positions: int = 5,\n", "    max_positions: int = 3,\n"),
):
    if old in text:
        text = text.replace(old, new)

path.write_text(text, encoding="utf-8")
print("max_positions -> 3")
