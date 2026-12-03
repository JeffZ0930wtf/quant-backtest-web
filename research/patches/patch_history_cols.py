"""给「历史运行」加上参数列：后端 summary 带 scope，前端把它渲染成一列。"""

from pathlib import Path

qbw = Path.home() / "private" / "qbw"

# ---- 1. 后端 summary 增加 scope ------------------------------------------
runs = qbw / "app" / "backtest" / "runs.py"
text = runs.read_text(encoding="utf-8")
old = """    total_return: float | None
    max_drawdown: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "backtest_id": self.backtest_id,
            "strategy_name": self.strategy_name,
            "status": self.status.value,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "total_return": self.total_return,
            "max_drawdown": self.max_drawdown,
        }"""
new = """    total_return: float | None
    max_drawdown: float | None
    scope: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "backtest_id": self.backtest_id,
            "strategy_name": self.strategy_name,
            "status": self.status.value,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "total_return": self.total_return,
            "max_drawdown": self.max_drawdown,
            "scope": self.scope,
        }"""
assert old in text
text = text.replace(old, new, 1)

old = """            total_return=_safe_float((record.result or {}).get("metrics", {}).get("total_return")),
            max_drawdown=_safe_float((record.result or {}).get("metrics", {}).get("max_drawdown")),
        )"""
new = """            total_return=_safe_float((record.result or {}).get("metrics", {}).get("total_return")),
            max_drawdown=_safe_float((record.result or {}).get("metrics", {}).get("max_drawdown")),
            scope=record.scope or {},
        )"""
assert old in text
text = text.replace(old, new, 1)
if "from dataclasses import dataclass, field" not in text:
    text = text.replace(
        "from dataclasses import dataclass, replace",
        "from dataclasses import dataclass, field, replace",
        1,
    )
    if "from dataclasses import dataclass, field" not in text:
        text = text.replace("from dataclasses import dataclass\n", "from dataclasses import dataclass, field\n", 1)
runs.write_text(text, encoding="utf-8")
print("runs.py ok", "field(" in text)

# ---- 2. 前端表头与行 ----------------------------------------------------
html = qbw / "app" / "web" / "static" / "index.html"
text = html.read_text(encoding="utf-8")
old = "<tr><th>运行</th><th>策略</th><th>状态</th><th class=\"num\">总收益</th><th class=\"num\">最大回撤</th><th>创建时间</th></tr>"
new = "<tr><th>运行</th><th>策略</th><th>参数</th><th>状态</th><th class=\"num\">总收益</th><th class=\"num\">最大回撤</th><th>创建时间</th></tr>"
assert old in text
text = text.replace(old, new, 1)
html.write_text(text, encoding="utf-8")
print("index.html ok")

js = qbw / "app" / "web" / "static" / "app.js"
text = js.read_text(encoding="utf-8")
old = """  function strategyLabel(name) {"""
new = """  function scopeLabel(scope) {
    if (!scope || typeof scope !== "object") return "—";
    if (scope.grid) {
      const variant = scope.variant === "wide" ? "宽判定" : scope.variant === "narrow" ? "窄判定" : "关闭";
      const pos = isNum(scope.max_positions) ? `${scope.max_positions}只` : "";
      const seed = isNum(scope.seed) ? `seed${scope.seed}` : "";
      return [scope.grid, variant, pos, seed].filter(Boolean).join(" · ");
    }
    const universe = Array.isArray(scope.universe) ? scope.universe.join(",") : scope.universe;
    const span = [scope.start_date, scope.end_date].filter(Boolean).join("~");
    return [universe, span].filter(Boolean).join(" · ") || "—";
  }

  function strategyLabel(name) {"""
assert old in text
text = text.replace(old, new, 1)

old = """            <td>${escapeHtml(strategyLabel(record.strategy_name))}</td>
            <td>${statusBadge(record.status)}</td>"""
new = """            <td>${escapeHtml(strategyLabel(record.strategy_name))}</td>
            <td class="muted">${escapeHtml(scopeLabel(record.scope))}</td>
            <td>${statusBadge(record.status)}</td>"""
assert old in text
text = text.replace(old, new, 1)

old = """      hint.textContent = `共 ${records.length} 条，最多展示 100 条；点击行载入结果。`;"""
new = """      hint.textContent = `共 ${records.length} 条，最多展示 100 条；每条都由 POST /backtest/run 落库，点击行载入结果。`;"""
assert old in text
text = text.replace(old, new, 1)
js.write_text(text, encoding="utf-8")
print("app.js ok")
