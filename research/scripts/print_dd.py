import json
from pathlib import Path

d = json.loads(Path.home().joinpath("private/workspace/dd_attr.json").read_text(encoding="utf-8"))
print("metrics:", {k: round(v, 4) for k, v in d["metrics"].items()})
print("daily:", d["daily"])
print("\n最深 8 段：")
for r in d["episodes"][:8]:
    print(f"{r['peak']} -> {r['trough']}  深度 {r['depth']:7.1f}%  历时 {r['days']:5d}天  "
          f"水下 {r['underwater']:5d}天  收复 {r['recover']:>10s}  仓位 {r['exposure']:5.1f}%  "
          f"指数 {r['index']:7.1f}%  Beta {r['beta']:7.1f}%  残差 {r['residual']:7.1f}%")
print("段数:", len(d["episodes"]))
