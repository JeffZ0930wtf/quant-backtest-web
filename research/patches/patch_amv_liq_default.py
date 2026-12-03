from pathlib import Path

p = Path.home() / "private/qbw/app/strategy/b1_gate.py"
s = p.read_text(encoding="utf-8")
before = s
s = s.replace('    "amv_liquidate": False,', '    "amv_liquidate": True,')
s = s.replace('    amv_liquidate: bool = False,\n', '    amv_liquidate: bool = True,\n')
s = s.replace('    amv_liquidate: bool = False\n', '    amv_liquidate: bool = True\n')
p.write_text(s, encoding="utf-8")
print("changed", before != s)
