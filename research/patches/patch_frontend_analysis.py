from pathlib import Path

HTML = Path("app/web/static/index.html")
JS = Path("app/web/static/app.js")
CSS = Path("app/web/static/styles.css")

# ---------------- 1) HTML ----------------
html = HTML.read_text(encoding="utf-8")
anchor = '''            <div class="panel">
              <div class="panel-head">
                <div><h3>成交明细 <span class="badge" id="bt-trade-count" data-tone="muted">0 笔</span></h3>'''
assert html.count(anchor) == 1
section = '''            <div class="panel" id="bt-analysis" hidden>
              <div class="panel-head">
                <div><h3>成交分析</h3><p class="panel-sub">每笔交易盈亏分布 · 最好/最差交割单（固定展示项）</p></div>
              </div>
              <div class="analysis-grid">
                <div class="analysis-card analysis-wide">
                  <h4>每笔交易盈亏分布 <span class="badge" id="bt-hist-count" data-tone="muted">0 笔</span></h4>
                  <div class="hist" id="bt-histogram"></div>
                  <p class="muted" id="bt-hist-summary"></p>
                </div>
                <div class="analysis-card">
                  <h4 class="tone-up">最好的一笔</h4>
                  <div id="bt-best-trade"></div>
                </div>
                <div class="analysis-card">
                  <h4 class="tone-down">最差的一笔</h4>
                  <div id="bt-worst-trade"></div>
                </div>
              </div>
            </div>

'''
html = html.replace(anchor, section + anchor)
HTML.write_text(html, encoding="utf-8")

# ---------------- 2) JS ----------------
js = JS.read_text(encoding="utf-8")

call_anchor = '''    renderPayload("bt-payload-json", data.payload);
    renderWarnings("bt-warnings", collectWarnings(data));'''
assert js.count(call_anchor) == 1
js = js.replace(
    call_anchor,
    '''    renderPayload("bt-payload-json", data.payload);
    renderTradeAnalysis(data.trade_analysis);
    renderWarnings("bt-warnings", collectWarnings(data));''',
)

func_anchor = "  function renderBacktestResult(data) {"
assert js.count(func_anchor) == 1
helpers = '''  function taNum(value, digits) {
    const num = Number(value);
    if (!Number.isFinite(num)) return "—";
    return num.toLocaleString("zh-CN", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function taPct(value) {
    const num = Number(value);
    if (!Number.isFinite(num)) return "—";
    return `${num >= 0 ? "+" : ""}${num.toFixed(2)}%`;
  }

  function taBlotter(trip, tone) {
    if (!trip) return '<p class="muted">没有可展示的成交。</p>';
    const rows = [
      ["买入", trip.entry_date, tapeNum(trip.entry_price), tapeNum(trip.quantity), tapeNum(trip.cost, 2)],
      ["卖出", trip.exit_date, tapeNum(trip.exit_price), tapeNum(trip.quantity), tapeNum(trip.proceeds, 2)],
    ];
    const body = rows
      .map(
        (row) =>
          `<tr><td>${row[0]}</td><td>${row[1] ? fmtDate(row[1]) : "—"}</td><td class="num">${row[2]}</td>` +
          `<td class="num">${row[3]}</td><td class="num">${row[4]}</td></tr>`,
      )
      .join("");
    return (
      `<div class="blotter ${tone}">` +
      `<div class="blotter-head"><strong>${fmtAsset(trip.code)}</strong>` +
      `<span class="blotter-ret ${tone}">${taPct(trip.return_pct)}</span></div>` +
      `<table class="blotter-table"><thead><tr><th>方向</th><th>日期</th><th class="num">价格</th>` +
      `<th class="num">数量</th><th class="num">金额</th></tr></thead><tbody>${body}</tbody></table>` +
      `<p class="muted">持有 ${trip.days === undefined ? "—" : trip.days} 天 · 盈亏 ${taNum(trip.pnl, 2)} · 出场 ${trip.exit_reason || "—"}</p>` +
      `</div>`
    );
  }

  function tapeNum(value, digits = 4) {
    const num = Number(value);
    if (!Number.isFinite(num)) return "—";
    return num.toFixed(digits);
  }

  function renderTradeAnalysis(analysis) {
    const panel = $("bt-analysis");
    if (!panel) return;
    if (!analysis || !analysis.stats) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;

    const stats = analysis.stats || {};
    const hist = Array.isArray(analysis.histogram) ? analysis.histogram : [];
    const maxCount = hist.reduce((acc, item) => Math.max(acc, Number(item.count) || 0), 0) || 1;
    $("bt-histogram").innerHTML = hist
      .map((item) => {
        const count = Number(item.count) || 0;
        const width = Math.max(2, (count / maxCount) * 100);
        const negative = Number(item.to) <= 0;
        return (
          `<div class="hist-row"><span class="hist-label">${item.label}</span>` +
          `<span class="hist-track"><span class="hist-bar ${negative ? "down" : "up"}" style="width:${width.toFixed(2)}%"></span></span>` +
          `<span class="hist-count">${fmtInt(count)}</span></div>`
        );
      })
      .join("");

    $("bt-hist-count").textContent = `${fmtInt(stats.trades || 0)} 笔`;
    $("bt-hist-count").dataset.tone = "info";
    const pct = (value) => taPct(value);
    $("bt-hist-summary").textContent =
      `胜率 ${((Number(stats.win_rate) || 0) * 100).toFixed(1)}% · ` +
      `均值 ${pct(stats.avg_return)} · 中位 ${pct(stats.median_return)} · ` +
      `P5 ${pct(stats.p05)} / P95 ${pct(stats.p95)} · ` +
      `平均赢 ${pct(stats.avg_win)} / 平均亏 ${pct(stats.avg_loss)} · ` +
      `盈亏比 ${stats.profit_factor === null || stats.profit_factor === undefined ? "—" : Number(stats.profit_factor).toFixed(2)}`;

    $("bt-best-trade").innerHTML = taBlotter(analysis.best_trade, "tone-up");
    $("bt-worst-trade").innerHTML = taBlotter(analysis.worst_trade, "tone-down");
  }

'''
js = js.replace(func_anchor, helpers + func_anchor)
JS.write_text(js, encoding="utf-8")

# ---------------- 3) CSS ----------------
css = CSS.read_text(encoding="utf-8")
css += '''
/* ---------- 回测：成交分析（分布 + 交割单） ---------- */
.analysis-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
}
.analysis-card {
  border: 1px solid var(--line, #263041);
  border-radius: 10px;
  padding: 12px 14px;
  background: rgba(255, 255, 255, 0.015);
}
.analysis-card h4 {
  margin: 0 0 10px;
  font-size: 13px;
  display: flex;
  gap: 8px;
  align-items: center;
}
.analysis-wide { grid-column: span 2; }
@media (max-width: 1100px) { .analysis-wide { grid-column: span 1; } }
.hist { display: flex; flex-direction: column; gap: 4px; }
.hist-row { display: grid; grid-template-columns: 96px 1fr 52px; align-items: center; gap: 8px; }
.hist-label { font-size: 11px; color: var(--muted, #8b96a8); text-align: right; }
.hist-track { background: rgba(255, 255, 255, 0.05); border-radius: 4px; height: 14px; overflow: hidden; }
.hist-bar { display: block; height: 100%; border-radius: 4px; }
.hist-bar.up { background: linear-gradient(90deg, #2f6f55, #3ddc97); }
.hist-bar.down { background: linear-gradient(90deg, #6f2f38, #ff6b7f); }
.hist-count { font-size: 11px; color: var(--muted, #8b96a8); text-align: right; }
.blotter { border-radius: 9px; padding: 10px 12px; border: 1px solid var(--line, #263041); }
.blotter.tone-up { border-color: rgba(61, 220, 151, 0.45); }
.blotter.tone-down { border-color: rgba(255, 107, 127, 0.45); }
.blotter-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.blotter-ret { font-weight: 600; }
.blotter-ret.tone-up { color: #3ddc97; }
.blotter-ret.tone-down { color: #ff6b7f; }
.blotter-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.blotter-table th, .blotter-table td { padding: 4px 6px; border-bottom: 1px solid rgba(255, 255, 255, 0.06); text-align: left; }
.blotter-table .num { text-align: right; font-variant-numeric: tabular-nums; }
'''
CSS.write_text(css, encoding="utf-8")
print("frontend patched")
