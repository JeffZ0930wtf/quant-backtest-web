"""历史运行：上限提到 500 条 + 增加筛选框。"""

from pathlib import Path

qbw = Path.home() / "private" / "qbw"

runs = qbw / "app" / "backtest" / "runs.py"
text = runs.read_text(encoding="utf-8")
old = "    def list(self, limit: int = 100, offset: int = 0) -> list[BacktestRunSummary]:"
new = "    def list(self, limit: int = 500, offset: int = 0) -> list[BacktestRunSummary]:"
assert old in text
runs.write_text(text.replace(old, new, 1), encoding="utf-8")
print("runs.py ok")

html = qbw / "app" / "web" / "static" / "index.html"
text = html.read_text(encoding="utf-8")
old = '''                <button class="btn btn-ghost btn-sm" id="history-refresh" type="button">刷新</button>'''
new = '''                <div class="field-actions">
                  <input class="input" id="history-filter" type="search" placeholder="筛选：策略 / 参数 / 判定" style="min-width: 220px" />
                  <button class="btn btn-ghost btn-sm" id="history-refresh" type="button">刷新</button>
                </div>'''
assert old in text
html.write_text(text.replace(old, new, 1), encoding="utf-8")
print("index.html ok")

js = qbw / "app" / "web" / "static" / "app.js"
text = js.read_text(encoding="utf-8")
old = """      const records = Array.isArray(data) ? data : [];"""
new = """      const records = (Array.isArray(data) ? data : []).filter(matchesHistoryFilter);"""
assert old in text
text = text.replace(old, new, 1)

old = """  async function loadHistory(options = {}) {"""
new = """  function historyFilterText() {
    const input = $("history-filter");
    return input && input.value ? input.value.trim().toLowerCase() : "";
  }

  function matchesHistoryFilter(record) {
    const query = historyFilterText();
    if (!query) return true;
    const haystack = [record.strategy_name, scopeLabel(record.scope), record.backtest_id]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(query);
  }

  async function loadHistory(options = {}) {"""
assert old in text
text = text.replace(old, new, 1)

old = """      hint.textContent = `共 ${records.length} 条，最多展示 100 条；每条都由 POST /backtest/run 落库，点击行载入结果。`;"""
new = """      hint.textContent = `共 ${records.length} 条，最多展示 500 条；每条都由 POST /backtest/run 落库，点击行载入结果。`;"""
assert old in text
text = text.replace(old, new, 1)
js.write_text(text, encoding="utf-8")
print("app.js ok")

# 绑定筛选框
old = '''    $("history-refresh").addEventListener("click", () => loadHistory({ force: true }));'''
if old in text:
    print("bind exists")
else:
    print("WARN: 未找到 history-refresh 绑定，需手工确认")
