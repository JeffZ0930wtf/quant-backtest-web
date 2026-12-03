"""给「历史运行」加上参数列（按真实代码重写，v2）。"""

from pathlib import Path

qbw = Path.home() / "private" / "qbw"

runs = qbw / "app" / "backtest" / "runs.py"
text = runs.read_text(encoding="utf-8")
text = text.replace("from dataclasses import dataclass\n", "from dataclasses import dataclass, field\n", 1)

old = """    total_return: float | None
    max_drawdown: float | None

    def to_dict(self) -> dict[str, Any]:"""
new = """    total_return: float | None
    max_drawdown: float | None
    scope: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:"""
assert old in text
text = text.replace(old, new, 1)

old = """            "total_return": self.total_return,
            "max_drawdown": self.max_drawdown,
        }"""
new = """            "total_return": self.total_return,
            "max_drawdown": self.max_drawdown,
            "scope": self.scope,
        }"""
assert old in text
text = text.replace(old, new, 1)

old = """            total_return=_safe_float(metrics.get("total_return")),
            max_drawdown=_safe_float(metrics.get("max_drawdown")),
        )"""
new = """            total_return=_safe_float(metrics.get("total_return")),
            max_drawdown=_safe_float(metrics.get("max_drawdown")),
            scope=dict(record.scope or {}),
        )"""
assert old in text
text = text.replace(old, new, 1)
runs.write_text(text, encoding="utf-8")
print("runs.py ok")

html = qbw / "app" / "web" / "static" / "index.html"
text = html.read_text(encoding="utf-8")
old = '<tr><th>运行</th><th>策略</th><th>状态</th><th class="num">总收益</th><th class="num">最大回撤</th><th>创建时间</th></tr>'
new = '<tr><th>运行</th><th>策略</th><th>参数</th><th>状态</th><th class="num">总收益</th><th class="num">最大回撤</th><th>创建时间</th></tr>'
assert old in text, "header"
text = text.replace(old, new, 1)
html.write_text(text, encoding="utf-8")
print("index.html ok")

js = qbw / "app" / "web" / "static" / "app.js"
text = js.read_text(encoding="utf-8")
old = "  function strategyLabel(name) {"
new = '''  function scopeLabel(scope) {
    if (!scope || typeof scope !== "object") return "—";
    if (scope.grid) {
      const variant =
        scope.variant === "wide" ? "宽判定" : scope.variant === "narrow" ? "窄判定" : "关闭";
      const pos = isNum(scope.max_positions) ? `${scope.max_positions}只` : "";
      const seed = isNum(scope.seed) ? `seed${scope.seed}` : "";
      return [scope.grid, variant, pos, seed].filter(Boolean).join(" · ");
    }
    const universe = Array.isArray(scope.universe) ? scope.universe.join(",") : scope.universe;
    const span = [scope.start_date, scope.end_date].filter(Boolean).join("~");
    return [universe, span].filter(Boolean).join(" · ") || "—";
  }

  function strategyLabel(name) {'''
assert old in text, "strategyLabel"
text = text.replace(old, new, 1)

old = """            <td>${escapeHtml(strategyLabel(record.strategy_name))}</td>
            <td>${statusBadge(record.status)}</td>"""
new = """            <td>${escapeHtml(strategyLabel(record.strategy_name))}</td>
            <td class="muted">${escapeHtml(scopeLabel(record.scope))}</td>
            <td>${statusBadge(record.status)}</td>"""
assert old in text, "row"
text = text.replace(old, new, 1)
js.write_text(text, encoding="utf-8")
print("app.js ok")
