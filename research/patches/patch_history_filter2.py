"""历史运行筛选（v2，按当前文件真实内容）。"""

from pathlib import Path

js = Path.home() / "private" / "qbw" / "app" / "web" / "static" / "app.js"
text = js.read_text(encoding="utf-8")

if "matchesHistoryFilter" not in text:
    old = "  async function loadHistory(options = {}) {"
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

old = "      const records = Array.isArray(data) ? data : [];"
new = "      const records = (Array.isArray(data) ? data : []).filter(matchesHistoryFilter);"
assert old in text, "records"
text = text.replace(old, new, 1)

old = "      hint.textContent = `共 ${records.length} 条，最多展示 100 条；点击行载入结果。`;"
new = "      hint.textContent = `共 ${records.length} 条，最多展示 500 条；每条都在服务端落库，点击行载入结果。`;"
assert old in text, "hint"
text = text.replace(old, new, 1)

old = '    $("history-refresh").addEventListener("click", () => loadHistory({ force: true }));'
new = '''    $("history-refresh").addEventListener("click", () => loadHistory({ force: true }));
    const filter = $("history-filter");
    if (filter) {
      filter.addEventListener("input", () => loadHistory({ force: true, silent: true }));
    }'''
assert old in text, "bind"
text = text.replace(old, new, 1)

js.write_text(text, encoding="utf-8")
print("app.js ok")
