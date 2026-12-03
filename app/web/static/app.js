"use strict";

/*
 * qbw · 前端应用
 * FastAPI + 原生 JS · 无构建步骤 · 无外部 CDN
 *
 * 职责：
 *  - 七个工作区（行情 / 回测 / 策略 / 因子选股 / 选股 / 数据管理 / 设置）
 *  - 契约 §4/§5 结果渲染：16 项指标、净值与回撤、成交明细、payload
 *  - 所有请求错误都把后端 detail 原样呈现，不做静默吞错
 */
(() => {
  // ==========================================================================
  // 常量
  // ==========================================================================

  const ROUTES = {
    market: {
      index: "01",
      title: "行情",
      subtitle: "本地日线 K 线与成交量；股票完整支持，指数自动降级，ETF 依赖后端资产类型支持。",
    },
    backtest: {
      index: "02",
      title: "回测",
      subtitle: "POST /backtest/run · 标的填几个就是几个；指标、净值、回撤、成交明细与 payload 一次看全。",
    },
    strategies: {
      index: "03",
      title: "策略",
      subtitle: "GET /strategies · 内置策略只读，我的策略可直接在网页编辑、校验并运行。",
    },
    screener: {
      index: "04",
      title: "因子选股",
      subtitle: "按因子筛选股票池，或先预览因子矩阵再决定排序字段。",
    },
    screen: {
      index: "05",
      title: "选股",
      subtitle: "POST /screen/run · 用表达式在指定交易日做截面筛选，结果可一键生成策略模板。",
    },
    data: {
      index: "06",
      title: "数据管理",
      subtitle: "本地 parquet 覆盖度、健康度与同步记录。",
    },
    settings: {
      index: "07",
      title: "设置",
      subtitle: "服务健康检查、数据状态与前端依赖的后端契约。",
    },
  };

  // 旧路由兼容：#/portfolio 已合并进 #/backtest
  const ROUTE_ALIASES = { portfolio: "backtest" };

  const METRIC_DEFS = [
    { key: "total_return", label: "总收益", format: "pct", signed: true, tone: "auto", sub: "total_return" },
    { key: "cagr", label: "年化收益", format: "pct", signed: true, tone: "auto", sub: "cagr" },
    { key: "max_drawdown", label: "最大回撤", format: "drawdown", tone: "bad", sub: "负数 · max_drawdown" },
    { key: "sharpe", label: "Sharpe", format: "ratio", sub: "夏普比率" },
    { key: "sortino", label: "Sortino", format: "ratio", sub: "索提诺比率" },
    { key: "calmar", label: "Calmar", format: "ratio", sub: "卡玛比率" },
    { key: "volatility", label: "波动率", format: "pct", sub: "年化 · volatility" },
    { key: "exposure", label: "持仓占比", format: "pct", sub: "平均 exposure" },
    { key: "turnover", label: "换手率", format: "pct", sub: "turnover" },
    { key: "trade_count", label: "成交笔数", format: "int", sub: "trade_count" },
    { key: "win_rate", label: "胜率", format: "pct", sub: "win_rate" },
    { key: "avg_trade_return", label: "单笔均值", format: "pct", signed: true, tone: "auto", sub: "avg_trade_return" },
    { key: "profit_factor", label: "盈亏比", format: "ratio", sub: "profit_factor" },
    { key: "initial_value", label: "初始资金", format: "money", sub: "initial_value" },
    { key: "final_value", label: "期末权益", format: "money", tone: "accent", sub: "final_value" },
  ];

  const STRATEGY_LABELS = {
    "buy-and-hold": "买入持有",
    "ma5-cross": "MA5 交叉",
    "amv-0amv": "AMV 0AMV",
  };

  const FALLBACK_STRATEGIES = [
    {
      name: "buy-and-hold",
      display_name: "买入持有",
      description: "首个交易日开盘满仓买入并持有到回测结束。",
      default_params: {},
    },
    {
      name: "ma5-cross",
      display_name: "MA5 交叉",
      description: "收盘价上穿 5 日均线买入、下穿卖出。",
      default_params: { ma_window: 5 },
    },
    {
      name: "amv-0amv",
      display_name: "AMV 0AMV",
      description: "AMV 量价策略，参数由后端默认值提供。",
      default_params: {},
    },
  ];

  const REASON_LABELS = {
    signal: "信号",
    ma_break: "均线突破",
    peak_stop: "峰值止损",
    amv_stop: "AMV 止损",
    eod: "日内平仓",
    liquidate: "清仓",
    rebalance: "调仓",
    rank_exit: "排名退出",
  };

  const SCREENER_TEMPLATES = {
    amount: {
      label: "成交额",
      factors: [{ id: "amount", kind: "market" }],
      sort: [{ field: "amount", direction: "desc" }],
    },
    pct_chg: {
      label: "涨跌幅",
      factors: [{ id: "pct_chg", kind: "market" }],
      sort: [{ field: "pct_chg", direction: "desc" }],
    },
    return_pct: {
      label: "区间收益",
      factors: [{ id: "return_pct", kind: "window", params: { window: 2 } }],
      sort: [{ field: "return_pct_2", direction: "desc" }],
    },
    ma: {
      label: "均线",
      factors: [{ id: "ma", kind: "indicator", params: { windows: [5, 10, 20] } }],
      sort: [{ field: "ma5", direction: "desc" }],
    },
  };

  const OVERLAY_COLORS = ["#f0b429", "#58a6ff", "#4fd1b5", "#c792ea", "#ff9f7a"];

  const state = {
    route: "market",
    strategies: [],
    userStrategies: [],
    strategiesLoaded: false,
    strategySource: "fallback",
    strategyParams: Object.create(null),
    strategyRuntime: { name: null, params: Object.create(null) },
    historyLoaded: false,
    dataLoaded: false,
    dataCov: { rows: [], total: 0, assetType: "stock", summary: null, generatedAt: "", limit: 200 },
    charts: Object.create(null),
    selectedHistoryId: null,
    assetNames: Object.create(null),
    assetCatalogLoaded: false,
    ac: { input: null, items: [], index: -1 },
    marketBars: null,
    marketRangeMode: "all",
    marketCharts: [],
    marketLoadedOnce: false,
    marketRequestId: 0,
    customIndicators: [],
    lastBacktestCurve: null,
    lastBacktestRange: "all",
    selectedStrategy: null,
    selectedStrategyReadonly: false,
    strategyDirty: false,
    strategyLoadedKey: null,
    strategyListErrors: Object.create(null),
    screenFields: null,
    screenFieldsLoading: null,
  };

  const $ = (id) => document.getElementById(id);

  // ==========================================================================
  // 基础工具
  // ==========================================================================

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function isNum(value) {
    return typeof value === "number" && Number.isFinite(value);
  }

  function num(value) {
    if (isNum(value)) return value;
    if (typeof value === "string" && value.trim() !== "") {
      const parsed = Number(value);
      return Number.isFinite(parsed) ? parsed : null;
    }
    return null;
  }

  const nf2 = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const nf4 = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
  const nf0 = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });

  function fmtPct(value, options = {}) {
    const v = num(value);
    if (v === null) return "—";
    const digits = options.digits ?? 2;
    const signed = options.signed !== false;
    const text = `${(v * 100).toFixed(digits)}%`;
    return signed && v > 0 ? `+${text}` : text;
  }

  function fmtRatio(value) {
    const v = num(value);
    return v === null ? "—" : nf2.format(v);
  }

  function fmtNumber(value, digits = 2) {
    const v = num(value);
    return v === null ? "—" : new Intl.NumberFormat("zh-CN", {
      minimumFractionDigits: 0,
      maximumFractionDigits: digits,
    }).format(v);
  }

  function fmtInt(value) {
    const v = num(value);
    return v === null ? "—" : nf0.format(v);
  }

  function fmtMoney(value) {
    const v = num(value);
    if (v === null) return "—";
    const abs = Math.abs(v);
    if (abs >= 1e8) return `${(v / 1e8).toFixed(2)} 亿`;
    if (abs >= 1e4) return `${(v / 1e4).toFixed(2)} 万`;
    return nf2.format(v);
  }

  function fmtPrice(value) {
    const v = num(value);
    if (v === null) return "—";
    return Math.abs(v) >= 100 ? v.toFixed(2) : v.toFixed(3);
  }

  function fmtDate(value) {
    const text = String(value ?? "").trim();
    if (/^\d{8}$/.test(text)) return `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}`;
    if (/^\d{4}-\d{2}-\d{2}/.test(text)) return text.slice(0, 10);
    return text || "—";
  }

  function fmtDateTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString("zh-CN", { hour12: false });
  }

  function fmtAsset(asset) {
    if (!asset) return "—";
    if (typeof asset === "string") return labelOf(asset);
    if (asset.asset_type && asset.code) return labelOf(`${asset.asset_type}:${asset.code}`);
    if (asset.key) return labelOf(asset.key);
    return "—";
  }

  // 代码 → 「中文名（代码）」。名称表由 /assets/catalog 一次性加载，失败则原样返回代码。
  function labelOf(ref) {
    const text = String(ref ?? "").trim();
    if (!text) return "—";
    const code = (text.includes(":") ? text.split(":")[1] : text).trim().toUpperCase();
    const meta = state.assetNames[code];
    if (meta && meta.name && meta.name !== code) return `${meta.name}（${code}）`;
    return text;
  }

  async function loadAssetCatalog() {
    if (state.assetCatalogLoaded) return;
    try {
      const data = await api("/assets/catalog", { timeout: 20000 });
      const items = (data && data.items) || [];
      const map = Object.create(null);
      items.forEach((item) => {
        if (item && item.code) map[String(item.code).toUpperCase()] = item;
      });
      state.assetNames = map;
      state.assetCatalogLoaded = true;
      // 名称表晚于首屏到达时，重新渲染当前工作区，让已经画出来的代码换成中文名
      if (state.route) showRoute(state.route);
    } catch (error) {
      // 名称表拿不到不影响主流程，只是继续显示代码
      console.warn("加载标的名称表失败", errorDetail(error));
    }
  }

  function shortId(value) {
    return value ? String(value).slice(0, 8) : "—";
  }

  function adjustLabel(value) {
    return { default: "后端默认", none: "不复权", qfq: "前复权", hfq: "后复权" }[value] || value || "—";
  }

  function sideLabel(value) {
    return { buy: "买入", sell: "卖出" }[String(value || "").toLowerCase()] || value || "—";
  }

  function sideClass(value) {
    return String(value || "").toLowerCase() === "buy" ? "up" : "down";
  }

  function reasonLabel(value) {
    if (!value) return "—";
    return REASON_LABELS[value] || value;
  }

  function statusBadge(status) {
    const text = String(status || "unknown");
    const tone = text === "success" ? "ok" : text === "failed" ? "bad" : text === "running" ? "info" : "muted";
    return `<span class="badge" data-tone="${tone}">${escapeHtml(text)}</span>`;
  }

  function healthTone(value) {
    const text = String(value || "").toLowerCase();
    if (!text) return "muted";
    if (/(ready|ok|healthy|complete|full|good)/.test(text)) return "ok";
    if (/(missing|empty|none|bad|failed)/.test(text)) return "bad";
    return "warn";
  }

  function summaryHtml(items) {
    return items
      .map((item) => {
        const label = Array.isArray(item) ? item[0] : item.label;
        const value = Array.isArray(item) ? item[1] : item.value;
        const cls = (Array.isArray(item) ? item[2] : item.cls) || "";
        return `<dl class="summary-item"><dt>${escapeHtml(label)}</dt><dd class="${escapeHtml(cls)}">${escapeHtml(value ?? "—")}</dd></dl>`;
      })
      .join("");
  }

  function renderSummary(container, items) {
    const el = typeof container === "string" ? $(container) : container;
    el.innerHTML = summaryHtml(items);
    el.hidden = false;
  }

  function toast(message, tone = "info", ms = 3200) {
    const el = $("toast");
    if (!el) return;
    el.hidden = false;
    el.dataset.tone = tone;
    el.textContent = message;
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => {
      el.hidden = true;
    }, ms);
  }

  async function withButton(button, busyText, task) {
    const original = button.textContent;
    button.disabled = true;
    button.textContent = busyText;
    try {
      return await task();
    } finally {
      button.disabled = false;
      button.textContent = original;
    }
  }

  function setLoading(id, visible) {
    const el = $(id);
    if (el) el.hidden = !visible;
  }

  function clearWarnings(id) {
    const el = $(id);
    if (el) {
      el.hidden = true;
      el.innerHTML = "";
    }
  }

  function renderWarnings(id, warnings) {
    const el = $(id);
    if (!el) return;
    const list = normalizeWarnings(warnings);
    if (!list.length) {
      el.hidden = true;
      el.innerHTML = "";
      return;
    }
    el.hidden = false;
    el.innerHTML = list
      .map((warning) => {
        const code = warning.code ? `<strong>${escapeHtml(warning.code)}</strong>` : "";
        return `<div class="warning-item">${code}<span>${escapeHtml(warning.message)}</span></div>`;
      })
      .join("");
  }

  function normalizeWarnings(warnings) {
    if (!warnings) return [];
    const source = Array.isArray(warnings) ? warnings : [warnings];
    const result = [];
    const seen = new Set();
    for (const item of source) {
      let code = "";
      let message = "";
      if (typeof item === "string") {
        message = item;
      } else if (item && typeof item === "object") {
        code = item.code || "";
        message = item.message || JSON.stringify(item);
      }
      const key = `${code}|${message}`;
      if (!message || seen.has(key)) continue;
      seen.add(key);
      result.push({ code, message });
    }
    return result;
  }

  function collectWarnings(data) {
    if (!data || typeof data !== "object") return [];
    return [...normalizeWarnings(data.warnings), ...normalizeWarnings(data.payload && data.payload.warnings)];
  }

  function renderPayload(id, payload) {
    const el = $(id);
    if (!el) return;
    let text;
    try {
      text = JSON.stringify(payload === undefined ? null : payload, null, 2);
    } catch (error) {
      text = `payload 无法序列化：${error.message}`;
    }
    el.textContent = text;
  }

  // ==========================================================================
  // 请求层
  // ==========================================================================

  class ApiError extends Error {
    constructor(message, options = {}) {
      super(message);
      this.name = "ApiError";
      this.status = options.status || 0;
      this.detail = options.detail || message;
      this.endpoint = options.endpoint || "";
      this.method = options.method || "GET";
      this.payload = options.payload || null;
    }
  }

  function formatDetail(detail) {
    if (detail === null || detail === undefined) return "";
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (typeof item === "string") return item;
          if (item && typeof item === "object") {
            const location = Array.isArray(item.loc) ? item.loc.filter((part) => part !== "body").join(".") : "";
            const message = item.msg || item.message || JSON.stringify(item);
            return location ? `${location}: ${message}` : message;
          }
          return String(item);
        })
        .join("；");
    }
    if (typeof detail === "object") {
      if (detail.message) return String(detail.message);
      try {
        return JSON.stringify(detail);
      } catch {
        return String(detail);
      }
    }
    return String(detail);
  }

  async function api(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const timeout = options.timeout ?? 60000;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    const init = {
      method,
      headers: { Accept: "application/json" },
      credentials: "same-origin",
      signal: controller.signal,
    };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }

    let response;
    try {
      response = await fetch(path, init);
    } catch (error) {
      clearTimeout(timer);
      if (error && error.name === "AbortError") {
        throw new ApiError(`请求超时（${Math.round(timeout / 1000)} 秒）`, { endpoint: path, method });
      }
      throw new ApiError(`无法连接本地服务：${error && error.message ? error.message : error}`, {
        endpoint: path,
        method,
      });
    }
    clearTimeout(timer);

    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = null;
      }
    }

    if (!response.ok) {
      const detail = data && data.detail !== undefined ? formatDetail(data.detail) : text || response.statusText;
      throw new ApiError(`${method} ${path} → HTTP ${response.status}：${detail}`, {
        status: response.status,
        detail: detail || `HTTP ${response.status}`,
        endpoint: path,
        method,
        payload: data,
      });
    }

    if (text && data === null) {
      throw new ApiError(`${method} ${path} 返回了非 JSON 响应：${text.slice(0, 300)}`, {
        status: response.status,
        endpoint: path,
        method,
      });
    }
    return data;
  }

  function errorDetail(error) {
    if (error instanceof ApiError) return error.detail || error.message;
    return (error && error.message) || String(error);
  }

  function showError(id, error, title) {
    const el = $(id);
    if (!el) return;
    const meta = [];
    if (error instanceof ApiError) {
      if (error.method) meta.push(error.method);
      if (error.endpoint) meta.push(error.endpoint);
      if (error.status) meta.push(`HTTP ${error.status}`);
    }
    el.hidden = false;
    el.innerHTML = `
      <div class="error-title">${escapeHtml(title || "请求失败")}</div>
      <div class="error-detail">${escapeHtml(errorDetail(error))}</div>
      ${meta.length ? `<div class="error-meta">${escapeHtml(meta.join(" · "))}</div>` : ""}
    `;
  }

  function hideError(id) {
    const el = $(id);
    if (el) {
      el.hidden = true;
      el.innerHTML = "";
    }
  }

  // ==========================================================================
  // 标的联想（代码 / 中文名 / 全拼 / 首字母）
  // ==========================================================================

  const AC_INPUTS = ["market-asset", "bt-asset", "strategy-universe", "data-assets"];
  const AC_MULTI_INPUTS = ["bt-asset", "strategy-universe", "data-assets"];

  function acMulti(input) {
    return AC_MULTI_INPUTS.includes(input.id);
  }

  function acQuery(input) {
    const raw = String(input.value || "");
    if (!acMulti(input)) return raw.trim();
    const parts = raw.split(/[，,;；]/);
    return (parts[parts.length - 1] || "").trim();
  }

  function closeAc() {
    const pop = $("ac-pop");
    if (!pop) return;
    pop.hidden = true;
    pop.innerHTML = "";
    state.ac = { input: null, items: [], index: -1 };
  }

  function highlightAc(index) {
    const pop = $("ac-pop");
    if (!pop) return;
    const items = Array.from(pop.querySelectorAll(".ac-item"));
    items.forEach((el, i) => {
      el.dataset.active = String(i === index);
    });
    state.ac.index = index;
    const active = items[index];
    if (active && active.scrollIntoView) active.scrollIntoView({ block: "nearest" });
  }

  function applyAcItem(input, item) {
    if (!item) return;
    const ref = item.ref || `${item.asset_type}:${item.code}`;
    if (!acMulti(input)) {
      input.value = ref;
    } else {
      const raw = String(input.value || "");
      const head = raw.slice(0, raw.search(/[^，,;；]*$/));
      const prefix = head.replace(/[，,;；\s]+$/, "");
      input.value = prefix ? `${prefix}, ${ref}` : ref;
    }
    closeAc();
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function openAc(input, items) {
    const pop = $("ac-pop");
    if (!pop) return;
    state.ac = { input, items, index: -1 };
    if (!items.length) {
      pop.innerHTML = `<div class="ac-empty">没有匹配的标的；可直接输入 <code>etf:512100.SH</code></div>`;
    } else {
      pop.innerHTML = items
        .map(
          (item, i) => `<div class="ac-item" role="option" data-index="${i}" data-active="false">
            <span class="ac-name">${escapeHtml(item.name || item.code)}</span>
            <span class="ac-code">${escapeHtml(item.code)}</span>
            <span class="ac-tag" data-available="${item.available ? "true" : "false"}">${item.available ? (item.asset_type === "etf" ? "ETF" : item.asset_type === "index" ? "指数" : "股票") : "无本地数据"}</span>
          </div>`,
        )
        .join("");
      pop.querySelectorAll(".ac-item").forEach((el) => {
        el.addEventListener("mousedown", (event) => {
          event.preventDefault();
          const idx = Number(el.dataset.index);
          applyAcItem(input, state.ac.items[idx]);
        });
      });
    }
    const rect = input.getBoundingClientRect();
    pop.style.left = `${Math.round(rect.left)}px`;
    pop.style.top = `${Math.round(rect.bottom + 4)}px`;
    pop.style.width = `${Math.max(Math.round(rect.width), 340)}px`;
    pop.hidden = false;
  }

  function attachAssetAutocomplete(input) {
    if (!input || input.dataset.acBound === "1") return;
    input.dataset.acBound = "1";
    let timer = null;

    const run = async () => {
      const query = acQuery(input);
      if (!query) {
        closeAc();
        return;
      }
      try {
        const data = await api(`/assets/search?q=${encodeURIComponent(query)}&limit=10`);
        if (state.ac.input && state.ac.input !== input) return;
        openAc(input, (data && data.items) || []);
      } catch (error) {
        closeAc();
      }
    };

    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(run, 140);
    });
    input.addEventListener("focus", () => {
      if (input.value.trim()) run();
    });
    input.addEventListener("keydown", (event) => {
      const pop = $("ac-pop");
      const open = pop && !pop.hidden && state.ac.input === input;
      if (event.key === "Escape") {
        closeAc();
        return;
      }
      if (!open) return;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const total = state.ac.items.length;
        if (!total) return;
        const step = event.key === "ArrowDown" ? 1 : -1;
        const next = (state.ac.index + step + total) % total;
        highlightAc(next);
        return;
      }
      if (event.key === "Enter" && state.ac.index >= 0) {
        event.preventDefault();
        applyAcItem(input, state.ac.items[state.ac.index]);
      }
    });
    input.addEventListener("blur", () => {
      setTimeout(closeAc, 120);
    });
  }

  function bindAssetAutocomplete() {
    AC_INPUTS.forEach((id) => {
      const input = $(id);
      if (input) attachAssetAutocomplete(input);
    });
  }

  // 点击空白处收起联想
  document.addEventListener("mousedown", (event) => {
    const pop = $("ac-pop");
    if (!pop || pop.hidden) return;
    if (pop.contains(event.target)) return;
    if (state.ac.input && state.ac.input.contains(event.target)) return;
    closeAc();
  });

  // ==========================================================================
  // 输入解析
  // ==========================================================================

  function parseAssetInput(raw) {
    const text = String(raw || "").trim();
    if (!text) throw new Error("请填写标的，例如 stock:000001.SZ");
    const parts = text.split(":");
    let assetType = "stock";
    let code = text;
    if (parts.length === 2) {
      assetType = parts[0].trim().toLowerCase();
      code = parts[1].trim();
    } else if (parts.length > 2) {
      throw new Error(`标的格式不正确：${text}；应为 type:code`);
    }
    if (!["stock", "index", "etf", "sector"].includes(assetType)) {
      throw new Error(`不支持的资产类型 ${assetType}；可用 stock / index / etf`);
    }
    if (!/^[0-9]{6}(\.[A-Za-z]{2})?$/.test(code)) {
      throw new Error(`资产代码应为 6 位数字（可带 .SH / .SZ 后缀），收到：${code}`);
    }
    return { asset_type: assetType, code: code.toUpperCase() };
  }

  function parseAssetList(raw) {
    const tokens = String(raw || "")
      .split(/[\s,，;；]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    if (!tokens.length) throw new Error("请至少填写一个标的");
    return tokens.map(parseAssetInput);
  }

  function requireDate(value, label) {
    const text = String(value || "").trim();
    if (!/^\d{8}$/.test(text)) throw new Error(`${label}必须是 8 位日期 YYYYMMDD`);
    const year = Number(text.slice(0, 4));
    const month = Number(text.slice(4, 6));
    const day = Number(text.slice(6, 8));
    const date = new Date(Date.UTC(year, month - 1, day));
    if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
      throw new Error(`${label}不是有效日期：${text}`);
    }
    return text;
  }

  function requireRange(start, end) {
    if (start > end) throw new Error(`开始日期 ${start} 不能晚于结束日期 ${end}`);
  }

  function readJsonParams(text) {
    const trimmed = String(text || "").trim();
    if (!trimmed) return null;
    let parsed;
    try {
      parsed = JSON.parse(trimmed);
    } catch (error) {
      throw new Error(`策略参数不是合法 JSON：${error.message}`);
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("策略参数必须是 JSON 对象，例如 {\"ma_window\": 5}");
    }
    return parsed;
  }

  function scopeAdjust(selectId) {
    const value = $(selectId).value;
    return value && value !== "default" ? value : null;
  }

  // ==========================================================================
  // 图表封装（lightweight-charts 5.x，本地 vendor）
  // ==========================================================================

  function chartLib() {
    const lib = window.LightweightCharts;
    return lib && typeof lib.createChart === "function" ? lib : null;
  }

  function chartPlaceholder(text) {
    return `<div class="chart-empty">${escapeHtml(text)}</div>`;
  }

  function baseChartOptions(extra = {}) {
    const localization = Object.assign({ locale: "zh-CN" }, extra.localization || {});
    const merged = Object.assign(
      {
        autoSize: true,
        layout: {
          background: { type: "solid", color: "transparent" },
          textColor: "#8294ab",
          fontFamily: '"Inter","Microsoft YaHei",system-ui,sans-serif',
          fontSize: 11,
        },
        grid: {
          vertLines: { color: "rgba(148,163,184,0.06)" },
          horzLines: { color: "rgba(148,163,184,0.06)" },
        },
        rightPriceScale: {
          borderColor: "rgba(148,163,184,0.16)",
          scaleMargins: { top: 0.12, bottom: 0.1 },
        },
        timeScale: {
          borderColor: "rgba(148,163,184,0.16)",
          rightOffset: 3,
          barSpacing: 6,
          minBarSpacing: 1.2,
        },
        crosshair: {
          vertLine: { color: "rgba(148,163,184,0.38)", width: 1, style: 2, labelBackgroundColor: "#223041" },
          horzLine: { color: "rgba(148,163,184,0.38)", width: 1, style: 2, labelBackgroundColor: "#223041" },
        },
        localization,
      },
      extra,
    );
    merged.localization = localization;
    return merged;
  }

  function mountChart(key, element, extraOptions = {}) {
    destroyChart(key);
    const lib = chartLib();
    if (!lib) {
      element.innerHTML = chartPlaceholder("图表库未加载：/static/vendor/lightweight-charts 缺失或被浏览器拦截");
      return null;
    }
    element.innerHTML = "";
    let chart;
    try {
      chart = lib.createChart(element, baseChartOptions(extraOptions));
    } catch (error) {
      element.innerHTML = chartPlaceholder(`图表初始化失败：${error.message}`);
      return null;
    }
    state.charts[key] = chart;
    return chart;
  }

  function destroyChart(key) {
    const chart = state.charts[key];
    if (!chart) return;
    try {
      chart.remove();
    } catch {
      /* 忽略销毁异常 */
    }
    delete state.charts[key];
  }

  function emptyChart(key, element, text) {
    destroyChart(key);
    element.innerHTML = chartPlaceholder(text);
  }

  function toTime(value) {
    const text = String(value ?? "").trim();
    if (/^\d{8}$/.test(text)) return `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}`;
    if (/^\d{4}-\d{2}-\d{2}/.test(text)) return text.slice(0, 10);
    return null;
  }

  function seriesFromCurve(curve, valueKey) {
    const map = new Map();
    for (const point of curve || []) {
      if (!point || typeof point !== "object") continue;
      const time = toTime(point.trade_date);
      const value = num(point[valueKey]);
      if (!time || value === null) continue;
      map.set(time, value);
    }
    return [...map.entries()]
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([time, value]) => ({ time, value }));
  }

  function drawdownSeriesFromCurve(curve) {
    const values = seriesFromCurve(curve, "value");
    const provided = new Map(seriesFromCurve(curve, "drawdown").map((point) => [point.time, point.value]));
    let peak = -Infinity;
    const derived = new Map();
    for (const point of values) {
      peak = Math.max(peak, point.value);
      derived.set(point.time, peak > 0 ? point.value / peak - 1 : 0);
    }
    return values.map((point) => {
      const explicit = provided.get(point.time);
      const ratio = explicit !== undefined && explicit <= 0 ? explicit : derived.get(point.time) ?? 0;
      return { time: point.time, value: ratio * 100 };
    });
  }

  function formatAxisMoney(value) {
    const abs = Math.abs(value);
    if (abs >= 1e8) return `${(value / 1e8).toFixed(1)}亿`;
    if (abs >= 1e4) return `${(value / 1e4).toFixed(0)}万`;
    return value.toFixed(0);
  }

  function renderEquityChart(key, element, curve, options = {}) {
    const points = seriesFromCurve(curve, "value");
    if (options.metaEl) {
      options.metaEl.textContent = points.length
        ? `${points.length} 个交易日 · 期末 ${fmtMoney(points[points.length - 1].value)}`
        : "没有净值数据";
    }
    if (options.rangeEl) {
      options.rangeEl.textContent = points.length ? `${fmtDate(points[0].time)} ~ ${fmtDate(points[points.length - 1].time)}` : "";
    }
    if (!points.length) {
      emptyChart(key, element, options.emptyText || "没有净值数据");
      return;
    }
    const chart = mountChart(key, element, {
      localization: { locale: "zh-CN", priceFormatter: formatAxisMoney },
    });
    if (!chart) return;
    const lib = chartLib();
    const series = chart.addSeries(lib.AreaSeries, {
      lineColor: "#58a6ff",
      topColor: "rgba(88,166,255,0.30)",
      bottomColor: "rgba(88,166,255,0.015)",
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: true,
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    series.setData(points);
    try {
      series.createPriceLine({
        price: points[0].value,
        color: "rgba(148,163,184,0.45)",
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: false,
        title: "初始",
      });
    } catch {
      /* 兼容不同图表版本 */
    }
    chart.timeScale().fitContent();
  }

  function renderDrawdownChart(key, element, curve, options = {}) {
    const points = drawdownSeriesFromCurve(curve);
    const worst = points.length ? Math.min(...points.map((point) => point.value)) : null;
    if (options.metaEl) {
      options.metaEl.textContent = worst === null ? "没有回撤数据" : `区间最大 ${fmtPct(worst / 100)}`;
    }
    if (options.rangeEl) {
      options.rangeEl.textContent = points.length ? `${fmtDate(points[0].time)} ~ ${fmtDate(points[points.length - 1].time)}` : "";
    }
    if (!points.length) {
      emptyChart(key, element, "没有回撤数据");
      return;
    }
    const chart = mountChart(key, element, {
      localization: { locale: "zh-CN", priceFormatter: (value) => `${value.toFixed(1)}%` },
    });
    if (!chart) return;
    const lib = chartLib();
    const series = chart.addSeries(lib.AreaSeries, {
      lineColor: "#ff6b7f",
      topColor: "rgba(255,107,127,0.02)",
      bottomColor: "rgba(255,107,127,0.30)",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    series.setData(points);
    try {
      series.createPriceLine({
        price: 0,
        color: "rgba(148,163,184,0.35)",
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: false,
        title: "0",
      });
    } catch {
      /* 兼容不同图表版本 */
    }
    chart.timeScale().fitContent();
  }

  function syncChartGroup(charts) {
    const list = (charts || []).filter(Boolean);
    if (list.length < 2) return;
    let syncing = false;
    for (const source of list) {
      source.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (!range || syncing) return;
        syncing = true;
        try {
          for (const target of list) {
            if (target === source) continue;
            try {
              target.timeScale().setVisibleLogicalRange(range);
            } catch {
              /* 目标图表可能已销毁 */
            }
          }
        } finally {
          syncing = false;
        }
      });
    }
  }

  function syncTimeScales(first, second) {
    syncChartGroup([first, second]);
  }

  const PANE_TITLES = { volume: "成交量", amount: "成交额", macd: "MACD", kdj: "KDJ", amv: "活跃市值 0AMV" };

  function seriesLast(series) {
    const points = Array.isArray(series && series.points) ? series.points : [];
    if (!points.length) return null;
    const value = points[points.length - 1].value;
    return typeof value === "number" && Number.isFinite(value) ? value : null;
  }

  function fmtCompact(value) {
    if (value === null || value === undefined || !Number.isFinite(value)) return "—";
    const abs = Math.abs(value);
    if (abs >= 1e8) return `${(value / 1e8).toFixed(2)} 亿`;
    if (abs >= 1e4) return `${(value / 1e4).toFixed(2)} 万`;
    return value.toFixed(2);
  }

  function fmtIndicator(value) {
    if (value === null || value === undefined || !Number.isFinite(value)) return "—";
    const abs = Math.abs(value);
    if (abs >= 1e4) return fmtCompact(value);
    if (abs >= 10) return value.toFixed(2);
    return value.toFixed(3);
  }

  function flattenSeries(items) {
    const out = [];
    for (const item of items || []) {
      if (!item) continue;
      if (Array.isArray(item.series)) out.push(...item.series);
      else if (Array.isArray(item.points)) out.push(item);
    }
    return out;
  }

  function seriesDetail(seriesList, options) {
    const compact = Boolean(options && options.compact);
    const parts = [];
    for (const series of seriesList || []) {
      const value = seriesLast(series);
      if (value === null) continue;
      const label = series.label || series.id || "值";
      parts.push(`${label} ${compact ? fmtCompact(value) : fmtIndicator(value)}`);
    }
    return parts.join(" · ");
  }

  function paneChartKey(slot) {
    return `marketPane:${slot}`;
  }

  function ensurePaneSlot(slot, title) {
    const stack = $("market-pane-stack");
    if (!stack) return null;
    let panel = stack.querySelector(`[data-pane-slot="${slot}"]`);
    if (!panel) {
      panel = document.createElement("div");
      panel.className = "chart-panel";
      panel.dataset.paneSlot = slot;
      const head = document.createElement("div");
      head.className = "chart-head";
      const left = document.createElement("div");
      const h3 = document.createElement("h3");
      left.appendChild(h3);
      const meta = document.createElement("span");
      meta.className = "muted";
      head.append(left, meta);
      const body = document.createElement("div");
      body.className = "chart chart-sm";
      body.dataset.paneBody = slot;
      panel.append(head, body);
      stack.appendChild(panel);
    }
    const heading = panel.querySelector("h3");
    if (heading) heading.textContent = title;
    return {
      panel,
      body: panel.querySelector(".chart"),
      meta: panel.querySelector(".chart-head .muted"),
    };
  }

  function prunePaneSlots(activeSlots) {
    const stack = $("market-pane-stack");
    if (!stack) return;
    for (const panel of Array.from(stack.querySelectorAll("[data-pane-slot]"))) {
      const slot = panel.dataset.paneSlot;
      if (activeSlots.has(slot)) continue;
      if (slot === "volume") {
        // 成交量位置固定保留（测试与布局都依赖这个 id），只清掉图表
        emptyChart(paneChartKey(slot), panel.querySelector(".chart"), "—");
        const meta = panel.querySelector(".chart-head .muted");
        if (meta) meta.textContent = "";
        continue;
      }
      destroyChart(paneChartKey(slot));
      panel.remove();
    }
  }

  function renderMarketCharts(candles, overlays, panes, meta, amv) {
    const priceElement = $("market-price-chart");
    const lib = chartLib();
    if (!lib) {
      emptyChart("marketPrice", priceElement, "图表库未加载：请检查本地 vendor 文件");
      return;
    }

    const rawByTime = new Map();
    const candleData = [];
    for (const candle of candles || []) {
      const time = toTime(candle.trade_date);
      const open = num(candle.open);
      const high = num(candle.high);
      const low = num(candle.low);
      const close = num(candle.close);
      if (!time || open === null || high === null || low === null || close === null) continue;
      rawByTime.set(time, candle);
      candleData.push({ time, open, high, low, close });
    }
    candleData.sort((a, b) => a.time.localeCompare(b.time));

    if (!candleData.length) {
      emptyChart("marketPrice", priceElement, "没有可绘制的 K 线");
      return;
    }

    const priceChart = mountChart("marketPrice", priceElement);
    if (!priceChart) return;
    const candleSeries = priceChart.addSeries(lib.CandlestickSeries, {
      upColor: "#ff6b7f",
      downColor: "#3ddc97",
      borderVisible: false,
      wickUpColor: "#ff6b7f",
      wickDownColor: "#3ddc97",
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    candleSeries.setData(candleData);

    let colorIndex = 0;
    for (const indicator of overlays || []) {
      for (const output of indicator.series || []) {
        const points = [];
        for (const point of output.points || []) {
          const time = toTime(point.trade_date);
          const value = num(point.value);
          if (time && value !== null) points.push({ time, value });
        }
        if (!points.length) continue;
        const color = output.color || OVERLAY_COLORS[colorIndex % OVERLAY_COLORS.length];
        colorIndex += 1;
        const line = priceChart.addSeries(lib.LineSeries, {
          color,
          lineWidth: 1.5,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: true,
          crosshairMarkerRadius: 2.5,
        });
        line.setData(points.sort((a, b) => a.time.localeCompare(b.time)));
      }
    }
    priceChart.timeScale().fitContent();

    const charts = [priceChart];
    const slots = new Set(["volume"]);
    const paneList = Array.isArray(panes) ? panes : [];

    // 成交量兜底：后端若没给 volume，就用 K 线自带的 volume 字段画
    const hasVolumePane = paneList.some((item) => item && item.id === "volume");
    if (!hasVolumePane) {
      const slot = ensurePaneSlot("volume", PANE_TITLES.volume);
      if (slot) {
        const data = [];
        for (const candle of candleData) {
          const source = rawByTime.get(candle.time);
          const value = num(source && source.volume);
          if (value === null) continue;
          data.push({
            time: candle.time,
            value,
            color: candle.close >= candle.open ? "rgba(255,107,127,0.55)" : "rgba(61,220,151,0.55)",
          });
        }
        const chart = mountChart(paneChartKey("volume"), slot.body);
        if (chart && data.length) {
          const series = chart.addSeries(lib.HistogramSeries, {
            priceFormat: { type: "volume" },
            priceLineVisible: false,
            lastValueVisible: false,
          });
          series.setData(data);
          try {
            chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.12, bottom: 0 } });
          } catch {
            /* 兼容不同图表版本 */
          }
          chart.timeScale().fitContent();
          charts.push(chart);
          if (slot.meta) {
            const lastVolume = data.length ? data[data.length - 1].value : null;
            slot.meta.textContent = `成交量 ${fmtCompact(lastVolume)}`;
          }
        }
      }
    }

    for (const pane of paneList) {
      if (!pane || !pane.id) continue;
      const slotId = pane.id;
      slots.add(slotId);
      const title = PANE_TITLES[slotId] || pane.name || slotId;
      const slot = ensurePaneSlot(slotId, title);
      if (!slot) continue;

      const seriesSpecs = Array.isArray(pane.series) ? pane.series : [];
      const drawable = seriesSpecs
        .map((output, index) => {
          const points = [];
          for (const point of output.points || []) {
            const time = toTime(point.trade_date);
            const value = num(point.value);
            if (!time || value === null) continue;
            const item = { time, value };
            if (slotId === "volume") {
              // 成交量柱子跟着当日 K 线涨跌上色（红涨绿跌）
              const raw = rawByTime.get(time);
              const open = num(raw && raw.open);
              const close = num(raw && raw.close);
              if (open !== null && close !== null) {
                item.color =
                  close >= open ? "rgba(255,107,127,0.55)" : "rgba(61,220,151,0.55)";
              }
            }
            points.push(item);
          }
          return { output, index, points: points.sort((a, b) => a.time.localeCompare(b.time)) };
        })
        .filter((item) => item.points.length);

      if (!drawable.length) {
        emptyChart(paneChartKey(slotId), slot.body, `「${title}」没有数据`);
        continue;
      }

      const chart = mountChart(paneChartKey(slotId), slot.body);
      if (!chart) continue;
      let paneColorIndex = 0;
      for (const item of drawable) {
        const output = item.output;
        const color =
          output.color || OVERLAY_COLORS[paneColorIndex % OVERLAY_COLORS.length];
        paneColorIndex += 1;
        const isHistogram =
          output.type === "histogram" || output.type === "bar" || slotId === "volume";
        let series;
        if (isHistogram) {
          series = chart.addSeries(lib.HistogramSeries, {
            color: "rgba(88,166,255,0.55)",
            priceLineVisible: false,
            lastValueVisible: false,
            priceFormat:
              slotId === "volume"
                ? { type: "volume" }
                : { type: "price", precision: 2, minMove: 0.01 },
          });
        } else {
          series = chart.addSeries(lib.LineSeries, {
            color,
            lineWidth: 1.4,
            priceLineVisible: false,
            lastValueVisible: false,
            priceFormat:
              slotId === "volume"
                ? { type: "volume" }
                : { type: "price", precision: 2, minMove: 0.01 },
          });
        }
        series.setData(item.points);
      }
      try {
        chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.12, bottom: 0 } });
      } catch {
        /* 兼容不同图表版本 */
      }
      chart.timeScale().fitContent();
      charts.push(chart);
      if (slot.meta) {
        const compactPane = slotId === "volume" || slotId === "amount";
        const detail = seriesDetail(seriesSpecs, { compact: compactPane });
        slot.meta.textContent = detail;
        if (slotId === "volume") {
          const volumeMeta = $("market-volume-meta");
          if (volumeMeta && detail) volumeMeta.textContent = detail;
        }
      }
    }

    if (amv && Array.isArray(amv.points) && amv.points.length) {
      const slot = ensurePaneSlot("amv", PANE_TITLES.amv);
      if (slot) {
        const valuePoints = [];
        const maPoints = [];
        for (const point of amv.points) {
          const time = toTime(point.trade_date);
          if (!time) continue;
          const value = num(point.value);
          if (value !== null) valuePoints.push({ time, value: Number((value / 1e12).toFixed(6)) });
          const maValue = num(point.ma);
          if (maValue !== null) maPoints.push({ time, value: Number((maValue / 1e12).toFixed(6)) });
        }
        if (valuePoints.length) {
          slots.add("amv");
          const chart = mountChart(paneChartKey("amv"), slot.body);
          if (chart) {
            const main = chart.addSeries(lib.LineSeries, {
              color: "#f5c542",
              lineWidth: 1.6,
              priceLineVisible: false,
              lastValueVisible: false,
              priceFormat: { type: "price", precision: 2, minMove: 0.01 },
            });
            main.setData(valuePoints);
            if (maPoints.length) {
              const maSeries = chart.addSeries(lib.LineSeries, {
                color: "#8a93a6",
                lineWidth: 1.0,
                priceLineVisible: false,
                lastValueVisible: false,
                priceFormat: { type: "price", precision: 2, minMove: 0.01 },
              });
              maSeries.setData(maPoints);
            }
            try {
              chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.18, bottom: 0.02 } });
            } catch {
              /* 兼容不同图表版本 */
            }
            chart.timeScale().fitContent();
            charts.push(chart);
            if (slot.meta) {
              const tail = amv.points[amv.points.length - 1] || {};
              const level = num(tail.value);
              const change = num(tail.pct);
              slot.meta.textContent =
                `0AMV ${level === null ? "—" : (level / 1e12).toFixed(2) + " 万亿"}` +
                ` · MA${amv.ma || 10}` +
                (change === null ? "" : ` · 当日 ${change >= 0 ? "+" : ""}${change.toFixed(2)}%`);
            }
          }
        }
      }
    }

    prunePaneSlots(slots);
    syncChartGroup(charts);
    state.marketCharts = charts;
    if (meta && meta.panes) {
      $("market-volume-meta").textContent = meta.volumeText || $("market-volume-meta").textContent;
    }
  }

  // ==========================================================================
  // 通用表格渲染
  // ==========================================================================

  function renderTrades(config) {
    const tbody = $(config.tbodyId);
    const table = $(config.tableId);
    const empty = $(config.emptyId);
    const trades = Array.isArray(config.trades) ? config.trades : [];
    const limit = config.limit || 500;

    if (!trades.length) {
      tbody.innerHTML = "";
      table.hidden = true;
      empty.hidden = false;
      empty.textContent = config.emptyText || "没有成交记录。";
      return;
    }
    empty.hidden = true;
    table.hidden = false;

    const rows = trades.slice(0, limit).map((trade) => {
      const fee = trade.fee === undefined || trade.fee === null ? "—" : fmtPrice(trade.fee);
      const reason = trade.reason ? reasonLabel(trade.reason) : "—";
      const hasPnl = trade.pnl !== undefined && trade.pnl !== null;
      const pnlText = hasPnl ? fmtMoney(trade.pnl) : "—";
      const pnlClass = hasPnl ? (num(trade.pnl) >= 0 ? "num up" : "num down") : "num muted";
      return `<tr>
        <td>${escapeHtml(fmtDate(trade.trade_date))}</td>
        <td>${escapeHtml(fmtAsset(trade.asset))}</td>
        <td class="${sideClass(trade.side)}">${escapeHtml(sideLabel(trade.side))}</td>
        <td class="num">${escapeHtml(fmtPrice(trade.price))}</td>
        <td class="num">${escapeHtml(fmtInt(trade.quantity))}</td>
        <td class="num">${escapeHtml(fee)}</td>
        <td>${escapeHtml(reason)}</td>
        <td class="${pnlClass}">${escapeHtml(pnlText)}</td>
      </tr>`;
    });

    if (trades.length > limit) {
      rows.push(`<tr><td colspan="8" class="muted">仅显示前 ${limit} 笔，共 ${trades.length} 笔。</td></tr>`);
    }
    tbody.innerHTML = rows.join("");
  }

  function renderMetrics(container, metrics) {
    container.innerHTML = METRIC_DEFS.map((definition) => {
      const raw = metrics[definition.key];
      const value = formatMetricValue(definition, raw);
      const tone = metricTone(definition, raw);
      return `<div class="metric-card"${tone ? ` data-tone="${tone}"` : ""}>
        <div class="metric-label">${escapeHtml(definition.label)}</div>
        <div class="metric-value">${escapeHtml(value)}</div>
        <div class="metric-sub">${escapeHtml(definition.sub)}</div>
      </div>`;
    }).join("");
  }

  function formatMetricValue(definition, value) {
    switch (definition.format) {
      case "pct":
        return fmtPct(value, { signed: definition.signed === true });
      case "drawdown": {
        if (!isNum(value)) return "—";
        return fmtPct(-Math.abs(value));
      }
      case "ratio":
        return fmtRatio(value);
      case "int":
        return fmtInt(value);
      case "money":
        return fmtMoney(value);
      default:
        return value === undefined || value === null ? "—" : String(value);
    }
  }

  function metricTone(definition, value) {
    if (definition.tone === "bad") return "bad";
    if (definition.tone === "accent") return "accent";
    if (definition.tone === "auto" && isNum(value)) return value > 0 ? "up" : value < 0 ? "down" : "";
    return "";
  }

  function normalizeMetrics(data) {
    const source = data && typeof data.metrics === "object" && data.metrics ? data.metrics : {};
    const metrics = Object.assign({}, source);
    const curve = Array.isArray(data && data.equity_curve) ? data.equity_curve : [];

    if (metrics.initial_value === undefined && metrics.start_value !== undefined) metrics.initial_value = metrics.start_value;
    if (metrics.final_value === undefined && metrics.end_value !== undefined) metrics.final_value = metrics.end_value;

    if (!isNum(metrics.total_return) && isNum(metrics.initial_value) && isNum(metrics.final_value) && metrics.initial_value > 0) {
      metrics.total_return = metrics.final_value / metrics.initial_value - 1;
    }
    if (!isNum(metrics.trade_count) && Array.isArray(data && data.trades)) {
      metrics.trade_count = data.trades.length;
    }
    if (!isNum(metrics.max_drawdown) || (metrics.max_drawdown === 0 && curve.length > 1)) {
      const derived = deriveMaxDrawdown(curve);
      if (derived !== null && (metrics.max_drawdown === undefined || derived < 0)) {
        metrics.max_drawdown = derived;
      }
    }
    return metrics;
  }

  function deriveMaxDrawdown(curve) {
    let peak = -Infinity;
    let worst = 0;
    let seen = false;
    for (const point of curve || []) {
      const value = num(point && point.value);
      if (value === null || value <= 0) continue;
      seen = true;
      peak = Math.max(peak, value);
      worst = Math.min(worst, value / peak - 1);
    }
    return seen ? worst : null;
  }

  function renderMissingMetrics(id, metrics, context) {
    const el = $(id);
    if (!el) return;
    const required = METRIC_DEFS.filter((definition) => definition.key !== "initial_value" && definition.key !== "final_value");
    const missing = required.filter((definition) => !isNum(metrics[definition.key])).map((definition) => definition.key);
    if (!missing.length) {
      el.hidden = true;
      el.textContent = "";
      return;
    }
    el.hidden = false;
    el.textContent = `${context || "接口"}返回的 metrics 缺少 ${missing.length} 项：${missing.join("、")}。对应卡片以 — 占位，可能是后端仍在使用旧版结果结构。`;
  }

  // ==========================================================================
  // 行情页
  // ==========================================================================

  const CUSTOM_STORAGE_KEY = "qbw.customIndicators.v1";
  const CUSTOM_PRESETS = [
    { label: "乖离率 MA60", expression: "close/MA(close,60)-1", location: "overlay" },
    { label: "ROC 10", expression: "ROC(close,10)", location: "pane" },
    { label: "量比 20", expression: "volume/MA(volume,20)", location: "pane" },
    { label: "振幅", expression: "(high-low)/REF(close,1)*100", location: "pane" },
  ];
  const MAX_CUSTOM = 8;

  function customKey(label) {
    const base = String(label || "ind")
      .trim()
      .replace(/[^0-9A-Za-z_\-\u4e00-\u9fa5]/g, "")
      .slice(0, 24);
    let key = base || "ind";
    let suffix = 1;
    const taken = new Set(state.customIndicators.map((item) => item.key));
    while (taken.has(key)) {
      suffix += 1;
      key = `${base || "ind"}${suffix}`;
    }
    return key;
  }

  function loadCustomIndicators() {
    try {
      const raw = window.localStorage.getItem(CUSTOM_STORAGE_KEY);
      const list = JSON.parse(raw || "[]");
      if (!Array.isArray(list)) return [];
      return list
        .filter((item) => item && typeof item.expression === "string" && item.expression.trim())
        .slice(0, MAX_CUSTOM)
        .map((item) => ({
          key: String(item.key || customKey(item.label)),
          label: String(item.label || item.key || "自定义"),
          expression: String(item.expression),
          location: item.location === "pane" ? "pane" : "overlay",
          color: typeof item.color === "string" ? item.color : null,
        }));
    } catch {
      return [];
    }
  }

  function persistCustomIndicators() {
    try {
      window.localStorage.setItem(CUSTOM_STORAGE_KEY, JSON.stringify(state.customIndicators));
    } catch (error) {
      console.warn("自定义指标保存失败", error);
    }
  }

  function renderCustomChips() {
    window.setTimeout(updateMarketCounts, 0);
    const box = $("custom-chips");
    if (!box) return;
    box.innerHTML = "";
    for (const item of state.customIndicators) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.dataset.location = item.location;
      const dot = document.createElement("i");
      dot.className = "chip-dot";
      dot.style.background = item.color || "#58a6ff";
      const name = document.createElement("span");
      name.textContent = `${item.label}${item.location === "pane" ? " · 副图" : " · 主图"}`;
      const expr = document.createElement("span");
      expr.className = "chip-expr";
      expr.textContent = item.expression;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "chip-remove";
      remove.title = "删除这个指标";
      remove.textContent = "×";
      remove.addEventListener("click", () => {
        state.customIndicators = state.customIndicators.filter((it) => it.key !== item.key);
        persistCustomIndicators();
        renderCustomChips();
        loadMarket();
      });
      chip.append(dot, name, expr, remove);
      box.appendChild(chip);
    }
  }

  function addCustomIndicator() {
    const expression = ($("custom-expression").value || "").trim();
    if (!expression) {
      toast("先写一个表达式，例如 close/MA(close,60)-1", "warn");
      $("custom-expression").focus();
      return;
    }
    if (state.customIndicators.length >= MAX_CUSTOM) {
      toast(`最多 ${MAX_CUSTOM} 个自定义指标`, "warn");
      return;
    }
    const label = ($("custom-label").value || "").trim() || expression;
    state.customIndicators.push({
      key: customKey(label),
      label: label.slice(0, 40),
      expression,
      location: $("custom-location").value === "pane" ? "pane" : "overlay",
      color: $("custom-color").value || null,
    });
    persistCustomIndicators();
    renderCustomChips();
    $("custom-expression").value = "";
    $("custom-label").value = "";
    loadMarket();
  }

  function applyCustomPreset() {
    const next = CUSTOM_PRESETS[state.presetIndex % CUSTOM_PRESETS.length];
    state.presetIndex += 1;
    $("custom-expression").value = next.expression;
    $("custom-label").value = next.label;
    $("custom-location").value = next.location;
    $("custom-expression").focus();
  }

  function setMarketBars(bars) {
    const value = bars === null || bars === undefined || bars === "" ? "all" : String(bars);
    state.marketRangeMode = value;
    state.marketBars = value === "all" || value === "custom" ? null : Number(value);
    const select = $("market-range");
    if (select && select.value !== value) select.value = value;
    const custom = $("market-custom-range");
    if (custom) custom.hidden = value !== "custom";
  }

  function updateMarketCounts() {
    const overlays = ["market-ma", "market-boll", "market-zx-bull", "market-zx-trend"].filter(
      (id) => $(id) && $(id).checked,
    ).length;
    const panes =
      1 +
      ["market-pane-amount", "market-pane-macd", "market-pane-kdj"].filter((id) => $(id) && $(id).checked).length;
    const customs = (state.customIndicators || []).length;
    const set = (id, value) => {
      const node = $(id);
      if (node) node.textContent = String(value);
    };
    set("market-overlay-count", overlays);
    set("market-pane-count", panes);
    set("market-custom-count", customs);
  }

  function closeDropdowns(except) {
    for (const panel of document.querySelectorAll(".dd-panel")) {
      if (panel === except) continue;
      panel.hidden = true;
      const host = panel.parentElement;
      const toggle = host ? host.querySelector(".dd-toggle[data-dd]") : null;
      if (toggle) toggle.setAttribute("aria-expanded", "false");
    }
  }

  function bindDropdowns() {
    if (document.body.dataset.ddBound) return;
    document.body.dataset.ddBound = "1";
    document.addEventListener("click", (event) => {
      const close = event.target.closest("[data-dd-close]");
      if (close) {
        closeDropdowns(null);
        return;
      }
      const toggle = event.target.closest(".dd-toggle");
      if (toggle) {
        const panel = document.getElementById(String(toggle.dataset.dd || ""));
        if (!panel) return;
        const willOpen = panel.hidden;
        closeDropdowns(willOpen ? panel : null);
        panel.hidden = !willOpen;
        toggle.setAttribute("aria-expanded", willOpen ? "true" : "false");
        event.preventDefault();
        return;
      }
      if (!event.target.closest(".dd-panel")) closeDropdowns(null);
    });
  }

  function marketPaneRequests() {
    const panes = [{ id: "volume", params: {} }];
    for (const [id, elementId] of [
      ["amount", "market-pane-amount"],
      ["macd", "market-pane-macd"],
      ["kdj", "market-pane-kdj"],
    ]) {
      const element = $(elementId);
      if (element && element.checked) panes.push({ id, params: {} });
    }
    return panes;
  }

  function marketOverlayRequests() {
    const overlays = [];
    if ($("market-ma") && $("market-ma").checked) overlays.push({ id: "ma", params: {} });
    if ($("market-boll") && $("market-boll").checked) overlays.push({ id: "boll", params: {} });
    if ($("market-zx-bull") && $("market-zx-bull").checked) overlays.push({ id: "zhixing-bull", params: {} });
    if ($("market-zx-trend") && $("market-zx-trend").checked) overlays.push({ id: "zhixing-trend", params: {} });
    return overlays;
  }

  function fitMarketCharts() {
    for (const chart of state.marketCharts || []) {
      try {
        chart.timeScale().fitContent();
      } catch {
        /* 图表可能已销毁 */
      }
    }
  }

  function scheduleMarketLoad(delay = 260) {
    window.clearTimeout(state.marketLoadTimer);
    state.marketLoadTimer = window.setTimeout(() => {
      loadMarket();
    }, delay);
  }

  function bindMarket() {
    const form = $("market-form");
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        loadMarket();
      });
    }
    const asset = $("market-asset");
    if (asset) {
      asset.addEventListener("change", () => {
        if (!String(asset.value || "").trim()) return;
        scheduleMarketLoad(120);
      });
    }
    const range = $("market-range");
    if (range) {
      range.addEventListener("change", () => {
        setMarketBars(range.value);
        loadMarket();
      });
    }
    for (const id of ["market-pane-amount", "market-pane-macd", "market-pane-kdj"]) {
      const element = $(id);
      if (element) {
        element.addEventListener("change", () => {
          updateMarketCounts();
          loadMarket();
        });
      }
    }
    for (const id of ["market-adjust", "market-ma", "market-boll", "market-zx-bull", "market-zx-trend"]) {
      const element = $(id);
      if (element) {
        element.addEventListener("change", () => {
          updateMarketCounts();
          loadMarket();
        });
      }
    }
    const fit = $("market-fit");
    if (fit) fit.addEventListener("click", fitMarketCharts);
    const add = $("custom-add");
    if (add) add.addEventListener("click", addCustomIndicator);
    const presets = $("custom-presets");
    if (presets) presets.addEventListener("click", applyCustomPreset);
    const expression = $("custom-expression");
    if (expression) {
      expression.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          addCustomIndicator();
        }
      });
    }
  }

  async function loadIndicatorLibrary() {
    try {
      const data = await api("/chart/indicators");
      const items = Array.isArray(data) ? data : [];
      const ids = new Set(items.filter((item) => item && item.id).map((item) => item.id));
      state.indicators = ids;
      for (const [element, id, label] of [
        [$("market-ma"), "ma", "MA"],
        [$("market-boll"), "boll", "BOLL"],
        [$("market-zx-bull"), "zhixing-bull", "知行多空线"],
        [$("market-zx-trend"), "zhixing-trend", "知行短期趋势线"],
      ]) {
        if (!element) continue;
        const available = ids.has(id);
        element.disabled = !available;
        if (!available) {
          element.checked = false;
          const wrapper = element.closest(".check");
          if (wrapper) {
            wrapper.title = `后端 /chart/indicators 未注册 ${label} 指标`;
            wrapper.style.opacity = "0.5";
          }
        }
      }
    } catch (error) {
      console.warn("指标列表加载失败，保留默认 MA/BOLL 选项", errorDetail(error));
    }
  }

  function marketDateInputs() {
    const mode = String((($("market-range") || {}).value ?? "all") || "all");
    if (mode !== "custom") return { start: null, end: null };
    const startRaw = String(($("market-start") && $("market-start").value) || "").trim();
    const endRaw = String(($("market-end") && $("market-end").value) || "").trim();
    if (!startRaw || !endRaw) {
      throw new Error("区间选了「自定义区间」时，开始和结束日期都要填（YYYYMMDD）");
    }
    if (!startRaw || !endRaw) {
      throw new Error("自定义区间要么都填、要么都不填（留空就按上面的区间按钮显示）");
    }
    const start = requireDate(startRaw, "开始日期");
    const end = requireDate(endRaw, "结束日期");
    requireRange(start, end);
    return { start, end };
  }

  async function loadMarket() {
    hideError("market-error");
    clearWarnings("market-warnings");
    $("market-summary").hidden = true;
    setLoading("market-loading", true);
    const requestId = ++state.marketRequestId;

    let asset;
    let dates;
    try {
      asset = parseAssetInput($("market-asset").value);
      dates = marketDateInputs();
    } catch (error) {
      setLoading("market-loading", false);
      showError("market-error", error, "输入有误");
      return;
    }

    const adjust = scopeAdjust("market-adjust");
    const overlays = [];
    if ($("market-ma").checked) overlays.push({ id: "ma", params: {} });
    if ($("market-boll").checked) overlays.push({ id: "boll", params: {} });
    if ($("market-zx-bull") && $("market-zx-bull").checked) overlays.push({ id: "zhixing-bull", params: {} });
    if ($("market-zx-trend") && $("market-zx-trend").checked) overlays.push({ id: "zhixing-trend", params: {} });
    const request = {
      asset,
      frequency: "daily",
      overlays,
      panes: marketPaneRequests(),
      custom: state.customIndicators.map((item) => ({
        key: item.key,
        label: item.label,
        expression: item.expression,
        location: item.location,
        color: item.color || undefined,
      })),
    };
    if (dates.start && dates.end) {
      request.start_date = dates.start;
      request.end_date = dates.end;
    } else if (state.marketBars) {
      request.bars = state.marketBars;
    } else {
      // 全部区间：不传日期也不传 bars → 后端取本地全区间
    }
    if (adjust) request.adjust = adjust;

    try {
      const data = await api("/chart/data", { method: "POST", body: request });
      if (requestId !== state.marketRequestId) return; // 已有更新的请求
      await renderMarketWithAmv(data);
    } catch (error) {
      if (requestId !== state.marketRequestId) return;
      const adjustRejected =
        error instanceof ApiError &&
        error.status === 422 &&
        Boolean(request.adjust) &&
        /adjust must be none/i.test(String(error.detail || ""));
      if (adjustRejected) {
        const retryRequest = Object.assign({}, request);
        delete retryRequest.adjust;
        try {
          const data = await api("/chart/data", { method: "POST", body: retryRequest });
          data.warnings = [
            ...(Array.isArray(data.warnings) ? data.warnings : []),
            `后端图表接口暂不支持 ${adjustLabel(request.adjust)}，已按${adjustLabel(data.adjust)}显示。`,
          ];
          if (requestId === state.marketRequestId) await renderMarketWithAmv(data);
          return;
        } catch (retryError) {
          showError("market-error", retryError, "行情加载失败（复权参数不兼容）");
          return;
        }
      }

      const blockedByAssetType =
        error instanceof ApiError &&
        error.status === 422 &&
        /asset_type must be stock/i.test(String(error.detail || "")) &&
        asset.asset_type !== "stock";

      if (blockedByAssetType) {
        try {
          const rows = await loadRawHistory(asset, dates.start, dates.end);
          renderMarketFallback(rows, asset, dates.start, dates.end, error);
        } catch (fallbackError) {
          const combined = new Error(
            `${errorDetail(error)}；降级到 /data/history/query 也失败：${errorDetail(fallbackError)}`,
          );
          showError("market-error", combined, "行情加载失败（指数/ETF 降级亦失败）");
        }
      } else {
        showError("market-error", error, "行情加载失败");
      }
    } finally {
      if (requestId === state.marketRequestId) setLoading("market-loading", false);
    }
  }

  async function loadRawHistory(asset, start, end) {
    if (!start || !end) {
      throw new Error("降级接口需要显式起止日期：请在「自定义区间」里填上开始与结束日期");
    }
    const data = await api("/data/history/query", {
      method: "POST",
      body: {
        assets: [asset],
        start_date: start,
        end_date: end,
        frequency: "daily",
      },
    });
    const key = `${asset.asset_type}:${asset.code}`;
    const rows = (data && (data[key] || data[Object.keys(data)[0]])) || [];
    if (!Array.isArray(rows) || !rows.length) {
      throw new Error(`本地没有 ${key} 在 ${start} ~ ${end} 的行情数据`);
    }
    return rows;
  }

  function candlesFromRows(rows) {
    return (rows || [])
      .map((row) => ({
        trade_date: row.trade_date,
        open: num(row.open),
        high: num(row.high),
        low: num(row.low),
        close: num(row.close),
        volume: num(row.volume),
        amount: num(row.amount),
      }))
      .filter((row) => row.trade_date && [row.open, row.high, row.low, row.close].every((value) => value !== null));
  }

  async function renderMarketWithAmv(data) {
    if ($("market-pane-amv") && $("market-pane-amv").checked) {
      const query = [];
      if (data.start_date) query.push(`start=${encodeURIComponent(data.start_date)}`);
      if (data.end_date) query.push(`end=${encodeURIComponent(data.end_date)}`);
      try {
        data.amv = await api(`/amv/series${query.length ? "?" + query.join("&") : ""}`);
      } catch (error) {
        data.amv = null;
        console.warn("0AMV 序列加载失败", error);
      }
    } else {
      data.amv = null;
    }
    renderMarket(data);
  }

  function renderMarket(data) {
    const candles = Array.isArray(data.candles) ? data.candles : [];
    const first = candles[0];
    const last = candles[candles.length - 1];
    const change = first && last && num(first.close) && num(last.close) ? num(last.close) / num(first.close) - 1 : null;
    const source = (data.meta && data.meta.source) || "local";
    const assetLabel = fmtAsset(data.asset);

    $("market-source").textContent = `本地 · ${source}`;
    $("market-source").dataset.tone = "info";
    $("market-chart-title").textContent = `${assetLabel} · 日线`;
    $("market-price-meta").textContent = `${fmtDate(data.start_date)} ~ ${fmtDate(data.end_date)} · ${fmtInt(data.candles ? data.candles.length : 0)} 根 K 线`;

    renderSummary("market-summary", [
      ["资产", assetLabel],
      ["区间", `${fmtDate(data.start_date)} ~ ${fmtDate(data.end_date)}`],
      ["K 线", `${fmtInt(candles.length)} 根`],
      ["最新收盘", last ? fmtPrice(last.close) : "—"],
      ["区间涨跌", fmtPct(change), change === null ? "" : change > 0 ? "up" : change < 0 ? "down" : ""],
      ["复权", adjustLabel(data.adjust)],
      ["频率", data.frequency || "daily"],
      ["数据源", source],
    ]);

    renderWarnings("market-warnings", data.warnings);
    const meta = data.meta || {};
    const paneCount = Array.isArray(data.panes) ? data.panes.length : 0;
    renderMarketCharts(candles, data.overlays, data.panes, { panes: paneCount }, data.amv);
    state.marketLoadedOnce = true;
  }

  // --------------------------------------------------------------------
  // 净值/回撤曲线的区间切换（行情页之外唯一一类「有图」的地方）
  // --------------------------------------------------------------------

  function sliceCurve(curve, bars) {
    const rows = Array.isArray(curve) ? curve : [];
    if (!bars || rows.length <= bars) return rows;
    return rows.slice(-bars);
  }

  function rangeValue(value) {
    return value === "all" ? null : Number(value);
  }

  function activeRangeValue(rowId) {
    const row = $(rowId);
    if (!row) return null;
    const active = row.querySelector('button[data-active="true"]');
    return active ? rangeValue(active.dataset.bars) : null;
  }

  function renderBacktestCurves() {
    const curve = sliceCurve(state.lastBacktestCurve, state.lastBacktestRange);
    renderEquityChart("btEquity", $("bt-equity-chart"), curve, {
      metaEl: $("bt-equity-meta"),
      rangeEl: $("bt-equity-range"),
      emptyText: "equity_curve 为空",
    });
    renderDrawdownChart("btDrawdown", $("bt-drawdown-chart"), curve, {
      metaEl: $("bt-dd-meta"),
      rangeEl: $("bt-dd-range"),
      emptyText: "equity_curve 为空",
    });
    syncChartGroup([state.charts.btEquity, state.charts.btDrawdown]);
  }

  function bindCurveRanges() {
    const row = $("bt-curve-range");
    if (!row) return;
    row.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-bars]");
      if (!button) return;
      for (const item of row.querySelectorAll("button")) {
        item.dataset.active = item === button ? "true" : "false";
      }
      state.lastBacktestRange = rangeValue(button.dataset.bars);
      if (state.lastBacktestCurve) renderBacktestCurves();
    });
  }

  function renderMarketFallback(rows, asset, start, end, originalError) {
    const candles = candlesFromRows(rows);
    const first = candles[0];
    const last = candles[candles.length - 1];
    const change = first && last ? num(last.close) / num(first.close) - 1 : null;
    const assetLabel = fmtAsset(asset);

    $("market-source").textContent = "降级 · 原始行情";
    $("market-source").dataset.tone = "warn";
    $("market-chart-title").textContent = `${assetLabel} · 日线（无指标）`;
    $("market-price-meta").textContent = `${fmtDate(start)} ~ ${fmtDate(end)}`;

    renderSummary("market-summary", [
      ["资产", assetLabel],
      ["区间", `${fmtDate(start)} ~ ${fmtDate(end)}`],
      ["K 线", `${fmtInt(candles.length)} 根`],
      ["最新收盘", last ? fmtPrice(last.close) : "—"],
      ["区间涨跌", fmtPct(change), change === null ? "" : change > 0 ? "up" : change < 0 ? "down" : ""],
      ["数据源", "history/query"],
    ]);

    renderWarnings("market-warnings", [
      {
        code: "chart/degrade",
        message: `图表接口暂不支持该资产类型（${errorDetail(originalError)}），已降级为原始行情，技术指标不可用。`,
      },
      {
        code: "chart/degrade",
        message: "复权选择在降级模式下不生效；如需复权 K 线请等待 /chart/data 开放 index/etf。",
      },
    ]);
    const lastCandle = candles.length ? candles[candles.length - 1] : null;
    $("market-volume-meta").textContent =
      lastCandle && lastCandle.volume !== undefined && lastCandle.volume !== null
        ? `成交量 ${fmtCompact(lastCandle.volume)}`
        : "成交量";
    renderMarketCharts(candles, [], [], { panes: 1 });
    state.marketLoadedOnce = true;
  }

  // ==========================================================================
  // 回测页（单标的 + 组合，统一入口 POST /backtest/run）
  // ==========================================================================

  const STRATEGY_KEY_PATTERN = /^[a-z][a-z0-9_-]{1,39}$/;
  const STRATEGY_SOURCE_LIMIT = 200000;

  const STRATEGY_TEMPLATE = `from app.strategy.api import Strategy


class MyStrategy(Strategy):
    key = "my_strategy"
    label = "我的策略"
    params = {"window": 20}

    def on_bar(self, ctx):
        asset = ctx.assets[0]
        window = int(self.param("window", 20))
        history = ctx.history(asset, window + 1)
        if len(history) < window + 1:
            return
        closes = history["close"].to_numpy()
        ma_now = closes[-window:].mean()
        ma_prev = closes[-window - 1 : -1].mean()
        price, prev = closes[-1], closes[-2]
        if not ctx.in_position(asset):
            if price > ma_now and prev <= ma_prev:
                ctx.target_weights({asset: 1.0})
        elif price < ma_now:
            ctx.close_all(reason="ma_break")
`;

  function bindBacktest() {
    $("backtest-form").addEventListener("submit", (event) => {
      event.preventDefault();
      runBacktest();
    });
    $("history-refresh").addEventListener("click", () => loadHistory({ force: true }));
    const filter = $("history-filter");
    if (filter) {
      filter.addEventListener("input", () => loadHistory({ force: true, silent: true }));
    }
    $("bt-strategy").addEventListener("change", () => {
      renderStrategyParams();
      updateStrategyDescription();
    });
    $("history-body").addEventListener("click", (event) => {
      const row = event.target.closest("tr[data-backtest-id]");
      if (row) openHistoryRecord(row.dataset.backtestId);
    });
    $("history-body").addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const row = event.target.closest("tr[data-backtest-id]");
      if (!row) return;
      event.preventDefault();
      openHistoryRecord(row.dataset.backtestId);
    });
  }

  // parameters 是「参数名 → 标量」的扁平字典；也兼容 {name: {default, ...}} 写法
  function strategyParamFields(parameters) {
    const source = parameters && typeof parameters === "object" ? parameters : {};
    return Object.keys(source).map((key) => {
      const raw = source[key];
      const spec = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : { default: raw };
      const value = spec.default !== undefined ? spec.default : raw;
      const numeric = typeof value === "number";
      return {
        key,
        label: typeof spec.label === "string" ? spec.label : key,
        value: value === null || value === undefined ? "" : value,
        type: numeric ? "number" : "text",
        step: numeric && !Number.isInteger(value) ? "0.001" : "1",
      };
    });
  }

  function normalizeStrategyList(data) {
    const payload = data && typeof data === "object" ? data : {};
    const builtinRaw = Array.isArray(payload.strategies) ? payload.strategies : [];
    const userRaw = Array.isArray(payload.user) ? payload.user : [];
    const builtin = builtinRaw
      .filter((item) => item && typeof item.name === "string")
      .map((item) => ({
        name: item.name,
        label: STRATEGY_LABELS[item.name] || item.name,
        description: typeof item.description === "string" ? item.description : "",
        strategy_type: item.strategy_type || "",
        params: item.parameters && typeof item.parameters === "object" ? item.parameters : {},
        builtin: true,
      }));
    const user = userRaw
      .filter((item) => item && typeof item.key === "string")
      .map((item) => ({
        name: item.key,
        label: item.label || item.key,
        description: typeof item.description === "string" ? item.description : "",
        params: item.params && typeof item.params === "object" ? item.params : {},
        error: typeof item.error === "string" ? item.error : "",
        source_bytes: Number(item.source_bytes) || 0,
        builtin: false,
      }));
    return { builtin, user };
  }

  async function loadStrategies() {
    const badge = $("bt-strategy-source");
    let builtin = [];
    let user = [];
    let online = false;
    let lastError = null;
    try {
      const data = await api("/strategies");
      const normalized = normalizeStrategyList(data);
      builtin = normalized.builtin;
      user = normalized.user;
      online = true;
    } catch (error) {
      lastError = error;
      console.warn("策略列表接口失败", errorDetail(error));
    }
    if (!builtin.length) {
      builtin = FALLBACK_STRATEGIES.map((item) => ({
        name: item.name,
        label: STRATEGY_LABELS[item.name] || item.display_name || item.name,
        description: item.description || "",
        params: item.default_params || {},
        builtin: true,
      }));
    }
    state.strategies = builtin;
    state.userStrategies = user;
    state.strategiesLoaded = true;
    state.strategySource = online ? "online" : "fallback";

    if (badge) {
      if (online) {
        badge.textContent = `GET /strategies · 我的 ${user.length} 个`;
        badge.dataset.tone = "ok";
        badge.title = "";
      } else {
        badge.textContent = "内置回退";
        badge.dataset.tone = "warn";
        badge.title = lastError ? `列表接口不可用：${errorDetail(lastError)}` : "";
      }
    }

    const select = $("bt-strategy");
    const previous = select.value;
    const options = builtin
      .map((item) => `<option value="${escapeHtml(item.name)}">${escapeHtml(item.label)}</option>`)
      .concat(
        user.map(
          (item) =>
            `<option value="user:${escapeHtml(item.name)}">我的 · ${escapeHtml(item.label)}</option>`,
        ),
      );
    select.innerHTML = options.join("");
    if (previous && Array.from(select.options).some((item) => item.value === previous)) {
      select.value = previous;
    }
    if (!select.value && select.options.length) select.value = select.options[0].value;

    renderStrategyParams();
    updateStrategyDescription();
    renderStrategyList();

    // 首次进入策略页时自动选中第一个可编辑策略（没有自定义策略就选第一个内置）
    if (state.route === "strategies" && !state.selectedStrategy) {
      const first = state.userStrategies[0] || state.strategies[0];
      if (first) selectStrategy(first.name, !state.userStrategies.length).catch(() => {});
    }
  }

  function currentStrategy() {
    const value = String($("bt-strategy").value || "");
    const name = value.startsWith("user:") ? value.slice(5) : value;
    return (
      state.strategies.find((item) => item.name === name) ||
      state.userStrategies.find((item) => item.name === name) ||
      null
    );
  }

  function scopeLabel(scope) {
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

  function strategyLabel(name) {
    const key = String(name || "");
    const strategy =
      state.strategies.find((item) => item.name === key) ||
      state.userStrategies.find((item) => item.name === key);
    return strategy ? strategy.label : STRATEGY_LABELS[key] || key || "—";
  }

  function renderStrategyParams() {
    const host = $("bt-params");
    if (!host) return;
    const strategy = currentStrategy();
    const fields = strategy ? strategyParamFields(strategy.params) : [];
    if (!fields.length) {
      host.innerHTML = '<p class="inline-hint">该策略没有声明参数，将使用默认值。</p>';
      return;
    }
    host.innerHTML = fields
      .map(
        (field) => `<label class="field param-field">
        <span>${escapeHtml(field.label)}</span>
        <input data-param="${escapeHtml(field.key)}" type="${field.type}" step="${field.step}" value="${escapeHtml(String(field.value))}" spellcheck="false" autocomplete="off">
      </label>`,
      )
      .join("");
  }

  function collectParams() {
    const host = $("bt-params");
    const params = Object.create(null);
    const strategy = currentStrategy();
    if (host) {
      for (const input of host.querySelectorAll("input[data-param]")) {
        const key = input.dataset.param;
        const raw = String(input.value || "").trim();
        if (!raw) continue;
        const original = strategy && strategy.params ? strategy.params[key] : undefined;
        if (typeof original === "number") {
          const value = Number(raw);
          if (!Number.isFinite(value)) throw new Error(`参数 ${key} 必须是数字，收到：${raw}`);
          params[key] = value;
        } else {
          params[key] = raw;
        }
      }
    }
    const extra = readJsonParams($("bt-params-json").value);
    if (extra) Object.assign(params, extra);
    return params;
  }

  function updateStrategyDescription() {
    const el = $("bt-strategy-desc");
    if (!el) return;
    const strategy = currentStrategy();
    if (!strategy) {
      el.textContent = "暂无可用策略";
      return;
    }
    if (strategy.builtin) {
      el.textContent =
        strategy.description || `内置策略 ${strategy.label} · 参数来自 GET /strategies 的 parameters。`;
      return;
    }
    const bytes = strategy.source_bytes ? `${strategy.source_bytes} 字节` : "未记录字节数";
    el.textContent = `${strategy.description || "我的策略"} · ${bytes}${strategy.error ? ` · 校验错误：${strategy.error}` : ""}`;
  }

  function parseUniverse(raw) {
    return parseAssetList(raw).map((asset) => `${asset.asset_type}:${asset.code}`);
  }

  // 共享的表单 → POST /backtest/run body 组装（回测页与策略页共用）
  function backtestBody(strategyRef, form) {
    const body = { strategy: strategyRef, universe: parseUniverse(form.universe) };
    const start = String(form.start || "").trim();
    const end = String(form.end || "").trim();
    if (start) body.start_date = requireDate(start, "开始日期");
    if (end) body.end_date = requireDate(end, "结束日期");
    if (body.start_date && body.end_date) requireRange(body.start_date, body.end_date);
    const cash = String(form.initial_cash || "").trim();
    if (cash) {
      const value = Number(cash);
      if (!Number.isFinite(value) || value <= 0) throw new Error("初始资金必须是正数");
      body.initial_cash = value;
    }
    if (form.adjust && form.adjust !== "default") body.adjust = form.adjust;
    return body;
  }

  async function runBacktest() {
    hideError("bt-error");
    await withButton($("bt-run"), "运行中…", async () => {
      setLoading("bt-loading", true);
      try {
        const selected = String($("bt-strategy").value || "");
        if (!selected) throw new Error("请选择策略");
        const name = selected.startsWith("user:") ? selected.slice(5) : selected;
        const body = backtestBody(
          { name, params: collectParams() },
          {
            universe: $("bt-asset").value,
            start: $("bt-start").value,
            end: $("bt-end").value,
            initial_cash: $("bt-initial-cash").value,
            adjust: $("bt-adjust").value,
          },
        );
        const data = await api("/backtest/run", { method: "POST", body, timeout: 300000 });
        renderBacktestResult(data);
        toast(`回测完成 · ${(data.trades || []).length} 笔成交`, "ok");
        loadHistory({ silent: true, force: true });
      } catch (error) {
        showError("bt-error", error, "回测失败");
      } finally {
        setLoading("bt-loading", false);
      }
    });
  }

  function taNum(value, digits) {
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

  function tapeDays(trip) {
    if (trip.days !== null && trip.days !== undefined) return String(trip.days);
    const start = String(trip.entry_date || "").replace(/\D/g, "").slice(0, 8);
    const end = String(trip.exit_date || "").replace(/\D/g, "").slice(0, 8);
    if (start.length !== 8 || end.length !== 8) return "—";
    const a = Date.UTC(+start.slice(0, 4), +start.slice(4, 6) - 1, +start.slice(6, 8));
    const b = Date.UTC(+end.slice(0, 4), +end.slice(4, 6) - 1, +end.slice(6, 8));
    if (!Number.isFinite(a) || !Number.isFinite(b) || b < a) return "—";
    return String(Math.round((b - a) / 86400000));
  }

  function taBlotter(trip, tone) {
    if (!trip) return '<p class="muted">没有可展示的成交。</p>';
    const days = tapeDays(trip);
    const row = (label, date, price, quantity, amount) => {
      const mid = `${price} × ${fmtInt(quantity)}`;
      return (
        `<div class="blotter-row" title="${label} ${date ? fmtDate(date) : "—"} · ${mid} 股 · ${amount} 元">` +
        `<span class="blotter-k">${label}</span>` +
        `<span class="blotter-date">${date ? fmtDate(date) : "—"}</span>` +
        `<span class="blotter-mid">${mid}</span>` +
        `<span class="blotter-amt">${amount} 元</span>` +
        `</div>`
      );
    };
    return (
      `<div class="blotter ${tone}">` +
      `<div class="blotter-head"><strong>${fmtAsset(trip.code)}</strong>` +
      `<span class="blotter-ret ${tone}">${taPct(trip.return_pct)}</span></div>` +
      row("买入", trip.entry_date, tapeNum(trip.entry_price), trip.quantity, taNum(trip.cost, 2)) +
      row("卖出", trip.exit_date, tapeNum(trip.exit_price), trip.quantity, taNum(trip.proceeds, 2)) +
      `<p class="blotter-foot">持有 ${days} 天 · 盈亏 ${taNum(trip.pnl, 2)} 元 · 出场 ${trip.exit_reason || "—"}</p>` +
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

  function renderBacktestResult(data) {
    if (!data || typeof data !== "object") {
      showError("bt-error", new Error("回测接口返回了空响应"), "回测结果不可用");
      return;
    }
    hideError("bt-error");
    $("bt-result").hidden = false;
    const metrics = normalizeMetrics(data);
    const scope = data.scope || {};
    const payload = data.payload || {};

    let assets = "";
    if (Array.isArray(scope.assets) && scope.assets.length) {
      assets = scope.assets.map(fmtAsset).join(" / ");
    } else if (Array.isArray(payload.universe) && payload.universe.length) {
      assets = payload.universe.map(fmtAsset).join(" / ");
    }

    renderSummary("bt-summary", [
      ["运行 ID", shortId(data.backtest_id)],
      ["策略", strategyLabel(data.strategy_name)],
      ["标的", assets || "—"],
      ["区间", scope.start_date ? `${fmtDate(scope.start_date)} ~ ${fmtDate(scope.end_date)}` : "本地全区间"],
      ["复权", adjustLabel(scope.adjust || "default")],
      ["成交", `${fmtInt((data.trades || []).length)} 笔`],
    ]);
    renderMetrics($("bt-metrics"), metrics);
    renderMissingMetrics("bt-missing-note", metrics, "POST /backtest/run ");

    state.lastBacktestCurve = data.equity_curve;
    renderBacktestCurves();

    const trades = Array.isArray(data.trades) ? data.trades : [];
    $("bt-trade-count").textContent = `${fmtInt(trades.length)} 笔`;
    $("bt-trade-count").dataset.tone = trades.length ? "info" : "muted";
    renderTrades({
      tbodyId: "bt-trades-body",
      tableId: "bt-trades-table",
      emptyId: "bt-trades-empty",
      trades,
      emptyText: "本次回测没有成交。",
    });

    renderPayload("bt-payload-json", data.payload);
    renderTradeAnalysis(data.trade_analysis);
    renderWarnings("bt-warnings", collectWarnings(data));
  }

  function historyFilterText() {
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

  async function loadHistory(options = {}) {
    if (state.historyLoaded && !options.force) return;
    const empty = $("history-empty");
    const table = $("history-table");
    const hint = $("history-hint");
    if (!options.silent) {
      empty.hidden = false;
      empty.textContent = "正在加载历史运行…";
    }
    try {
      const data = await api("/backtests");
      const records = (Array.isArray(data) ? data : []).filter(matchesHistoryFilter);
      state.historyLoaded = true;
      $("history-body").innerHTML = records
        .map((record) => {
          const total = fmtPct(record.total_return);
          const drawdown = isNum(record.max_drawdown) ? fmtPct(-Math.abs(record.max_drawdown)) : "—";
          const selected = record.backtest_id === state.selectedHistoryId;
          return `<tr data-backtest-id="${escapeHtml(record.backtest_id)}" data-clickable="true" tabindex="0"${selected ? ' class="is-selected"' : ""}>
            <td title="${escapeHtml(record.backtest_id)}">${escapeHtml(shortId(record.backtest_id))}</td>
            <td>${escapeHtml(strategyLabel(record.strategy_name))}</td>
            <td class="muted">${escapeHtml(scopeLabel(record.scope))}</td>
            <td>${statusBadge(record.status)}</td>
            <td class="num ${isNum(record.total_return) ? (record.total_return > 0 ? "up" : record.total_return < 0 ? "down" : "") : ""}">${escapeHtml(total)}</td>
            <td class="num ${isNum(record.max_drawdown) ? "bad" : ""}">${escapeHtml(drawdown)}</td>
            <td class="muted">${escapeHtml(fmtDateTime(record.created_at))}</td>
          </tr>`;
        })
        .join("");
      table.hidden = records.length === 0;
      empty.hidden = records.length > 0;
      empty.textContent = "暂无运行记录";
      hint.hidden = records.length === 0;
      hint.textContent = `共 ${records.length} 条，最多展示 500 条；每条都在服务端落库，点击行载入结果。`;
    } catch (error) {
      table.hidden = true;
      empty.hidden = false;
      empty.textContent = `历史运行加载失败：${errorDetail(error)}`;
      hint.hidden = true;
      console.warn("GET /backtests 失败", error);
    }
  }

  async function openHistoryRecord(backtestId) {
    hideError("bt-error");
    try {
      const record = await api(`/backtests/${encodeURIComponent(backtestId)}`);
      state.selectedHistoryId = backtestId;
      document.querySelectorAll("#history-body tr").forEach((row) => {
        row.classList.toggle("is-selected", row.dataset.backtestId === backtestId);
      });
      if (record.status === "failed") {
        const message =
          (record.error && record.error.message) || "该次运行状态为 failed，后端没有保存结果。";
        throw new Error(message);
      }
      if (!record.result) {
        throw new Error("该次运行没有 result 字段，可能仍在运行或已被清理。");
      }
      renderBacktestResult(Object.assign({}, record.result, { backtest_id: record.backtest_id, status: record.status }));
      $("bt-result").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      showError("bt-error", error, "载入历史结果失败");
    }
  }

  // ==========================================================================
  // 策略页（GET/PUT/DELETE /strategies/{key} · POST /strategies/validate）
  // ==========================================================================

  function strategyItemHtml(item, readonly) {
    const active = state.selectedStrategy === item.name ? " strategy-item-active" : "";
    const tone = item.error ? "bad" : readonly ? "muted" : "ok";
    const badge = item.error
      ? '<span class="badge" data-tone="bad">校验失败</span>'
      : readonly
        ? '<span class="badge" data-tone="muted">只读</span>'
        : '<span class="badge" data-tone="ok">可编辑</span>';
    const paramKeys = item.params && typeof item.params === "object" ? Object.keys(item.params) : [];
    let sub = item.description || "";
    if (!sub && item.error) sub = item.error;
    if (!sub) sub = paramKeys.length ? `参数：${paramKeys.join("、")}` : readonly ? "内置策略请在代码里改" : "无参数";
    return `<button type="button" class="strategy-item${active}" data-strategy-key="${escapeHtml(item.name)}" data-readonly="${readonly ? "1" : "0"}" data-tone="${tone}">
      <span class="strategy-item-name">${escapeHtml(item.label)} <code>${escapeHtml(item.name)}</code></span>
      <span class="strategy-item-sub">${escapeHtml(sub)}</span>
      ${badge}
    </button>`;
  }

  function renderStrategyList() {
    const builtinHost = $("strategies-builtin");
    const userHost = $("strategies-user");
    if (!builtinHost || !userHost) return;
    builtinHost.innerHTML = state.strategies.length
      ? state.strategies.map((item) => strategyItemHtml(item, true)).join("")
      : '<p class="inline-hint">没有内置策略。</p>';
    userHost.innerHTML = state.userStrategies.map((item) => strategyItemHtml(item, false)).join("");
    const empty = $("strategies-empty");
    if (empty) empty.hidden = state.userStrategies.length > 0;
  }

  function setStrategyButtons(enabled) {
    const map = {
      "strategy-save": !!enabled.save,
      "strategy-validate": !!enabled.validate,
      "strategy-run": !!enabled.run,
      "strategy-delete": !!enabled.del,
    };
    for (const id of Object.keys(map)) {
      const button = $(id);
      if (button) button.disabled = !map[id];
    }
  }

  function clearStrategyFeedback() {
    hideError("strategy-error");
    for (const id of ["strategy-warnings", "strategy-preview"]) {
      const node = $(id);
      if (!node) continue;
      node.hidden = true;
      node.innerHTML = "";
    }
  }

  function updateStrategyLines() {
    const source = $("strategy-source");
    const gutter = $("strategy-lines");
    if (!source || !gutter) return;
    const count = Math.max(1, String(source.value || "").split("\n").length);
    const numbers = [];
    for (let index = 1; index <= count; index += 1) numbers.push(index);
    gutter.textContent = numbers.join("\n");
    gutter.scrollTop = source.scrollTop;
  }

  function syncEditorScroll() {
    const source = $("strategy-source");
    const gutter = $("strategy-lines");
    if (source && gutter) gutter.scrollTop = source.scrollTop;
  }

  function bindCodeEditor() {
    const source = $("strategy-source");
    if (!source || source.dataset.editorBound === "1") return;
    source.dataset.editorBound = "1";
    source.addEventListener("input", () => {
      state.strategyDirty = true;
      updateStrategyLines();
    });
    source.addEventListener("scroll", syncEditorScroll);
    source.addEventListener("keydown", (event) => {
      if (event.key !== "Tab") return;
      if (source.readOnly || source.disabled) return;
      event.preventDefault();
      const start = source.selectionStart;
      const end = source.selectionEnd;
      const value = source.value;
      if (start !== end && value.slice(start, end).includes("\n")) {
        const lineStart = value.lastIndexOf("\n", start - 1) + 1;
        const chunk = value.slice(lineStart, end).replace(/^/gm, "    ");
        source.setRangeText(chunk, lineStart, end, "end");
      } else {
        source.setRangeText("    ", start, end, "end");
      }
      state.strategyDirty = true;
      updateStrategyLines();
    });
  }

  function builtinSourceNotice(key) {
    return [
      `# 内置策略 ${key} 的源码保存在后端 app/strategy/ 中，网页不可编辑。`,
      "# 想在此基础上改：点「新建」生成一份模板到「我的策略」，保存后即可编辑运行。",
      "# 或在代码里修改后重启服务。",
      "",
    ].join("\n");
  }

  async function selectStrategy(key, readonly) {
    clearStrategyFeedback();
    state.selectedStrategy = key;
    state.selectedStrategyReadonly = readonly;
    state.strategyDirty = false;
    state.strategyLoadedKey = key;
    $("strategy-key").value = key;

    const current = $("strategy-current");
    if (current) {
      current.textContent = readonly ? `${key} · 内置只读` : `${key} · 可编辑`;
      current.dataset.tone = readonly ? "muted" : "ok";
    }
    const source = $("strategy-source");
    source.readOnly = false;
    source.disabled = false;

    if (readonly) {
      source.value = builtinSourceNotice(key);
      source.readOnly = true;
      $("strategy-sub").textContent = "内置策略只读：请在代码里改，或用「新建」复制一份。";
      setStrategyButtons({ save: false, validate: false, run: false, del: false });
      updateStrategyLines();
      renderStrategyList();
      return;
    }

    $("strategy-sub").textContent = "编辑后点保存（PUT /strategies/{key}）；Tab 插入 4 个空格。";
    setStrategyButtons({ save: true, validate: true, run: true, del: true });
    try {
      const data = await api(`/strategies/${encodeURIComponent(key)}`);
      source.value = typeof data.source === "string" ? data.source : "";
    } catch (error) {
      source.value = "";
      showError("strategy-error", error, "读取策略源码失败");
    }
    updateStrategyLines();
    renderStrategyList();
  }

  function strategyDraftKey() {
    const typed = String($("strategy-key").value || "").trim();
    return typed || state.selectedStrategy || "";
  }

  function renderStrategyErrors(errors) {
    const box = $("strategy-error");
    const list = (Array.isArray(errors) ? errors : []).filter(Boolean);
    if (!list.length) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    box.hidden = false;
    box.innerHTML = `<p class="error-title">校验发现 ${list.length} 条错误</p>
      <ul class="error-list">${list.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`;
  }

  function renderStrategyPreview(preview) {
    const host = $("strategy-preview");
    if (!preview || typeof preview !== "object") {
      host.hidden = true;
      host.innerHTML = "";
      return;
    }
    host.hidden = false;
    renderSummary(host, [
      ["成交", `${fmtInt(preview.trades)} 笔`],
      ["期末权益", fmtMoney(preview.final_value)],
      ["总收益", fmtPct(preview.total_return)],
      ["最大回撤", fmtPct(preview.max_drawdown)],
      ["K 线", fmtInt(preview.bars)],
    ]);
  }

  function readStrategyDraft() {
    const source = $("strategy-source");
    const text = String(source.value || "");
    if (source.readOnly) throw new Error("内置策略只读，先点「新建」复制一份再运行");
    if (!text.trim()) throw new Error("源码为空，先写点策略代码");
    if (text.length > STRATEGY_SOURCE_LIMIT) {
      throw new Error(`源码超过 ${STRATEGY_SOURCE_LIMIT} 字节，请精简后再试`);
    }
    return text;
  }

  function newStrategy() {
    clearStrategyFeedback();
    const answer = window.prompt("新策略 key（小写字母开头，可含数字、_、-，长度 2-40）：", "my_strategy");
    if (answer === null) return;
    const key = answer.trim();
    if (!STRATEGY_KEY_PATTERN.test(key)) {
      showError(
        "strategy-error",
        new Error(`策略名不合法：${key || "空"}；需匹配 ^[a-z][a-z0-9_-]{1,39}$，例如 my_strategy`),
        "新建失败",
      );
      return;
    }
    state.selectedStrategy = key;
    state.selectedStrategyReadonly = false;
    state.strategyDirty = true;
    state.strategyLoadedKey = key;
    $("strategy-key").value = key;
    const source = $("strategy-source");
    source.readOnly = false;
    source.disabled = false;
    source.value = STRATEGY_TEMPLATE.split('key = "my_strategy"').join(`key = "${key}"`);
    $("strategy-sub").textContent = `已生成模板 ${key}；改成自己的逻辑后点保存。`;
    const current = $("strategy-current");
    current.textContent = `${key} · 未保存`;
    current.dataset.tone = "warn";
    setStrategyButtons({ save: true, validate: true, run: true, del: false });
    updateStrategyLines();
    renderStrategyList();
    toast(`已生成模板 ${key}，保存后生效`, "info");
  }

  async function saveStrategy() {
    clearStrategyFeedback();
    const key = strategyDraftKey();
    if (!STRATEGY_KEY_PATTERN.test(key)) {
      showError(
        "strategy-error",
        new Error(`策略名不合法：${key || "空"}；需匹配 ^[a-z][a-z0-9_-]{1,39}$`),
        "保存失败",
      );
      return;
    }
    await withButton($("strategy-save"), "保存中…", async () => {
      try {
        const source = readStrategyDraft();
        const data = await api(`/strategies/${encodeURIComponent(key)}`, {
          method: "PUT",
          body: { source },
          timeout: 60000,
        });
        state.selectedStrategy = key;
        state.selectedStrategyReadonly = false;
        state.strategyLoadedKey = key;
        state.strategyDirty = false;
        const current = $("strategy-current");
        current.textContent = `${key} · 已保存`;
        current.dataset.tone = "ok";
        toast(`已保存 ${key}`, "ok");
        await loadStrategies();
        if (data && data.strategy && data.strategy.params) {
          renderStrategyPreview(null);
        }
      } catch (error) {
        showError("strategy-error", error, "保存失败");
      }
    });
  }

  async function validateStrategy() {
    clearStrategyFeedback();
    await withButton($("strategy-validate"), "校验中…", async () => {
      try {
        const source = readStrategyDraft();
        const data = await api("/strategies/validate", {
          method: "POST",
          body: { source },
          timeout: 60000,
        });
        renderStrategyErrors(data.errors);
        const warnings = Array.isArray(data.warnings) ? data.warnings : [];
        if (warnings.length) renderWarnings("strategy-warnings", warnings);
        renderStrategyPreview(data.preview);
        if (data.ok) {
          toast(`校验通过 · 预览 ${fmtInt(data.preview && data.preview.trades)} 笔成交`, "ok");
        } else {
          toast("校验未通过，见下方错误", "bad");
        }
      } catch (error) {
        showError("strategy-error", error, "校验失败");
      }
    });
  }

  async function runStrategy() {
    clearStrategyFeedback();
    await withButton($("strategy-run"), "运行中…", async () => {
      setLoading("bt-loading", true);
      try {
        const source = readStrategyDraft();
        const name = strategyDraftKey();
        const body = backtestBody(
          { name: STRATEGY_KEY_PATTERN.test(name) ? name : "inline", source },
          {
            universe: $("strategy-universe").value,
            start: $("strategy-start").value,
            end: $("strategy-end").value,
            initial_cash: "",
            adjust: "default",
          },
        );
        const data = await api("/backtest/run", { method: "POST", body, timeout: 300000 });
        renderBacktestResult(data);
        if (state.route !== "backtest") window.location.hash = "#/backtest";
        $("bt-result").scrollIntoView({ behavior: "smooth", block: "start" });
        toast(`回测完成 · ${(data.trades || []).length} 笔成交`, "ok");
        loadHistory({ silent: true, force: true });
      } catch (error) {
        showError("strategy-error", error, "运行失败");
      } finally {
        setLoading("bt-loading", false);
      }
    });
  }

  async function deleteStrategy() {
    clearStrategyFeedback();
    const key = state.selectedStrategy;
    if (!key) return;
    if (state.selectedStrategyReadonly) {
      toast("内置策略不能删除", "warn");
      return;
    }
    if (!window.confirm(`删除策略 ${key}？会删除 strategies/${key}.py，且不可撤销。`)) return;
    await withButton($("strategy-delete"), "删除中…", async () => {
      try {
        await api(`/strategies/${encodeURIComponent(key)}`, { method: "DELETE", timeout: 60000 });
        toast(`已删除 ${key}`, "ok");
        state.selectedStrategy = null;
        state.selectedStrategyReadonly = false;
        state.strategyLoadedKey = null;
        $("strategy-key").value = "";
        $("strategy-source").value = "";
        const current = $("strategy-current");
        current.textContent = "未选择";
        current.dataset.tone = "muted";
        setStrategyButtons({ save: false, validate: false, run: false, del: false });
        updateStrategyLines();
        await loadStrategies();
      } catch (error) {
        showError("strategy-error", error, "删除失败");
      }
    });
  }

  function bindStrategies() {
    $("strategies-refresh").addEventListener("click", () => {
      state.strategiesLoaded = false;
      loadStrategies().catch((error) => showError("strategy-error", error, "策略列表加载失败"));
    });
    $("strategy-new").addEventListener("click", newStrategy);
    $("strategy-save").addEventListener("click", saveStrategy);
    $("strategy-validate").addEventListener("click", validateStrategy);
    $("strategy-run").addEventListener("click", runStrategy);
    $("strategy-delete").addEventListener("click", deleteStrategy);
    for (const hostId of ["strategies-builtin", "strategies-user"]) {
      const host = $(hostId);
      if (!host) continue;
      host.addEventListener("click", (event) => {
        const button = event.target.closest("[data-strategy-key]");
        if (!button) return;
        selectStrategy(button.dataset.strategyKey, button.dataset.readonly === "1").catch((error) =>
          showError("strategy-error", error, "选择策略失败"),
        );
      });
    }
    bindCodeEditor();
    updateStrategyLines();
  }

  // ==========================================================================
  // 选股页
  // ==========================================================================

  function bindScreener() {
    $("screener-form").addEventListener("submit", (event) => {
      event.preventDefault();
      runScreener("screen");
    });
    $("sc-preview").addEventListener("click", () => runScreener("preview"));
  }

  function buildScreenerBody() {
    const tradeDate = requireDate($("sc-date").value, "交易日");
    const codes = $("sc-universe")
      .value.split(/[\s,，;；]+/)
      .map((item) => item.trim().toUpperCase())
      .filter(Boolean);
    if (!codes.length) throw new Error("股票池不能为空；manual 模式至少需要一个代码");
    for (const code of codes) {
      if (!/^[0-9]{6}(\.[A-Za-z]{2})?$/.test(code)) throw new Error(`股票代码格式不正确：${code}`);
    }
    const limit = Number($("sc-limit").value);
    if (!Number.isInteger(limit) || limit < 1 || limit > 500) throw new Error("返回条数必须是 1~500 的整数");
    const template = SCREENER_TEMPLATES[$("sc-template").value];
    if (!template) throw new Error("未知的因子模板");
    return {
      trade_date: tradeDate,
      universe: { type: "manual", codes },
      factors: template.factors,
      indicators: [],
      filters: [],
      sort: template.sort,
      limit,
    };
  }

  async function runScreener(mode) {
    hideError("sc-error");
    const isPreview = mode === "preview";
    const button = $(isPreview ? "sc-preview" : "sc-run");
    await withButton(button, isPreview ? "预览中…" : "筛选中…", async () => {
      setLoading("sc-loading", true);
      try {
        const body = buildScreenerBody();
        if (isPreview) body.limit = Math.min(20, body.limit);
        const data = await api(isPreview ? "/factors/preview" : "/screener/run", {
          method: "POST",
          body,
          timeout: 180000,
        });
        renderScreenerResult(data, mode);
      } catch (error) {
        showError("sc-error", error, isPreview ? "因子预览失败" : "选股失败");
      } finally {
        setLoading("sc-loading", false);
      }
    });
  }

  function renderScreenerResult(data, mode) {
    $("sc-result").hidden = false;
    const isPreview = mode === "preview";
    const rows = isPreview
      ? (Array.isArray(data.rows) ? data.rows : [])
      : (Array.isArray(data.results) ? data.results : []);
    const returnCount = isPreview ? data.returned_count ?? rows.length : data.candidate_count ?? rows.length;

    $("sc-mode").textContent = isPreview ? "因子预览" : "筛选结果";
    $("sc-mode").dataset.tone = isPreview ? "info" : "ok";
    $("sc-table-title").textContent = isPreview ? "因子预览" : "筛选结果";
    $("sc-table-sub").textContent = isPreview
      ? "POST /factors/preview · rows[].fields"
      : "POST /screener/run · 按排名展示 factors";

    renderSummary("sc-summary", [
      ["交易日", fmtDate(data.trade_date)],
      ["股票池", `${fmtInt(data.universe_count)} 只`],
      ["候选", `${fmtInt(isPreview ? data.row_count : data.candidate_count)} 只`],
      ["返回", `${fmtInt(returnCount)} 行`],
      ["模式", isPreview ? "因子矩阵" : "筛选排序"],
    ]);
    renderWarnings("sc-warnings", data.warnings);

    const table = $("sc-table");
    const empty = $("sc-empty");
    const thead = $("sc-thead");
    const tbody = $("sc-tbody");

    if (!rows.length) {
      table.hidden = true;
      empty.hidden = false;
      empty.textContent = isPreview
        ? "没有可预览的因子行：股票池为空或本地缺少行情数据。"
        : "没有符合条件的标的（候选数为 0）。";
      return;
    }
    empty.hidden = true;
    table.hidden = false;

    const keys = [];
    for (const row of rows) {
      for (const key of Object.keys(row.fields || {})) {
        if (!keys.includes(key)) keys.push(key);
      }
    }
    const columns = keys.slice(0, 16);

    thead.innerHTML = `<tr><th>${isPreview ? "资产" : "排名"}</th>${isPreview ? "" : "<th>资产</th>"}${columns
      .map((key) => `<th class="num">${escapeHtml(key)}</th>`)
      .join("")}</tr>`;

    tbody.innerHTML = rows
      .map((row, index) => {
        const rank = isPreview ? "" : `<td class="num">${escapeHtml(row.rank ?? index + 1)}</td>`;
        const asset = `<td>${escapeHtml(fmtAsset(row.asset))}</td>`;
        const cells = columns
          .map((key) => {
            const value = row.fields ? row.fields[key] : undefined;
            return `<td class="num">${escapeHtml(formatFactorValue(key, value))}</td>`;
          })
          .join("");
        return `<tr>${isPreview ? "" : rank}${asset}${cells}</tr>`;
      })
      .join("");
  }

  function formatFactorValue(key, value) {
    if (value === null || value === undefined) return "—";
    if (typeof value === "boolean") return value ? "是" : "否";
    if (typeof value === "number") {
      if (!Number.isFinite(value)) return "—";
      if (/pct|return|_rate/.test(key)) return fmtPct(value, { signed: /return|pct_chg/.test(key) });
      if (/amount|_mv|market_value/.test(key)) return fmtMoney(value);
      if (/volume|count|rank/.test(key)) return fmtInt(value);
      if (Math.abs(value) >= 1000) return fmtNumber(value, 0);
      return fmtNumber(value, 4);
    }
    return String(value);
  }

  // ==========================================================================
  // 选股页（表达式截面筛选 POST /screen/run）
  // ==========================================================================

  const SCREEN_DRAFT_STORAGE_KEY = "qbw.screenStrategyDraft.v1";
  const SCREEN_DEFAULT_EXPRESSION = "close > MA(close,20) and volume > MA(volume,20) * 1.5";

  function screenToday() {
    const now = new Date();
    const pad = (value) => String(value).padStart(2, "0");
    return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
  }

  // 接受 20200302 或 2020-03-02，统一成后端要求的 8 位日期
  function requireScreenDate(value, label) {
    const text = String(value || "").trim();
    const compact = /^\d{8}$/.test(text)
      ? text
      : (/^\d{4}-\d{2}-\d{2}$/.test(text) ? text.replace(/-/g, "") : "");
    if (!compact) throw new Error(`${label}必须是 8 位日期 YYYYMMDD（或 YYYY-MM-DD）`);
    return requireDate(compact, label);
  }

  function screenUniverseValue() {
    const mode = $("screen-universe").value;
    if (mode !== "custom") return mode === "local" ? "local" : "all_a";
    const codes = String($("screen-custom").value || "")
      .split(/[\s,，;；]+/)
      .map((item) => item.trim().toUpperCase())
      .filter(Boolean);
    if (!codes.length) throw new Error("自定义股票池不能为空；请用逗号分隔代码，如 000001.SZ,600519.SH");
    const unique = [];
    for (const code of codes) {
      if (!/^[0-9]{6}(\.[A-Za-z]{2})?$/.test(code)) throw new Error(`股票代码格式不正确：${code}`);
      if (!unique.includes(code)) unique.push(code);
    }
    return unique;
  }

  function screenBody() {
    const preset = String(($("screen-preset") || {}).value || "").trim();
    const expression = String($("screen-expression").value || "").trim();
    if (!preset && !expression) throw new Error("请填写选股表达式，或选择一个内置选股规则");
    if (expression.length > 400) throw new Error("表达式超过 400 字符，请精简后再试");
    const boards = screenBoards();
    const body = {
      expression,
      as_of: requireScreenDate(String($("screen-asof").value || "").trim() || screenToday(), "交易日"),
      universe: screenUniverseValue(),
      order_by: String($("screen-order").value || "").trim() || "score desc",
      exclude_st: $("screen-exclude-st").checked,
      exclude_suspended: $("screen-exclude-suspended").checked,
      tradable: $("screen-tradable").checked,
      boards,
    };
    if (preset) body.preset = preset;
    return body;
  }

  const SCREEN_BOARDS = [
    ["screen-board-main", "main", "主板"],
    ["screen-board-chinext", "chinext", "创业板"],
    ["screen-board-star", "star", "科创板"],
    ["screen-board-bse", "bse", "北交所"],
  ];
  const SCREEN_BOARD_LABELS = { main: "主板", chinext: "创业板", star: "科创板", bse: "北交所", other: "其它" };

  function screenBoards() {
    const picked = SCREEN_BOARDS.filter(([id]) => {
      const node = $(id);
      return node ? node.checked : true;
    }).map(([, name]) => name);
    if (!picked.length) throw new Error("至少勾选一个板块");
    return picked;
  }

  const SCREEN_PRESET_HINT = "选内置规则会自动填好表达式，并附加无法用表达式表达的条件（如成交量结构）。";

  function currentScreenPreset() {
    const select = $("screen-preset");
    const key = select ? String(select.value || "") : "";
    if (!key) return null;
    const list = state.screenPresets || [];
    return list.find((item) => item && item.key === key) || { key, name: key, expression: "", conditions: [] };
  }

  async function loadScreenPresets() {
    const select = $("screen-preset");
    try {
      const data = await api("/screen/presets", { timeout: 30000 });
      state.screenPresets = (data && data.presets) || [];
    } catch (error) {
      console.warn("选股规则加载失败", errorDetail(error));
      state.screenPresets = [];
    }
    if (select) {
      const current = select.value;
      select.innerHTML = '<option value="">自定义表达式</option>' +
        (state.screenPresets || [])
          .map((item) => `<option value="${escapeHtml(item.key)}">${escapeHtml(item.name)}</option>`)
          .join("");
      select.value = current;
      if (!select.dataset.bound) {
        select.dataset.bound = "1";
        select.addEventListener("change", applyScreenPreset);
      }
    }
    return state.screenPresets;
  }

  function applyScreenPreset() {
    const preset = currentScreenPreset();
    const box = $("screen-expression");
    const hint = $("screen-preset-hint");
    if (!preset) {
      if (box) box.readOnly = false;
      if (hint) hint.textContent = SCREEN_PRESET_HINT;
      return;
    }
    if (box && preset.expression) {
      box.value = preset.expression;
      box.readOnly = true;
    }
    if (hint) {
      const conditions = Array.isArray(preset.conditions) ? preset.conditions : [];
      const lines = conditions.map((item, index) => `${index + 1}. ${escapeHtml(String(item))}`);
      hint.innerHTML = `<strong>${escapeHtml(preset.name || preset.key)}</strong>：`
        + escapeHtml(preset.description || "")
        + (lines.length ? `<br>${lines.join("<br>")}` : "");
    }
  }

  function renderScreenExamples() {
    const host = $("screen-examples");
    if (!host) return;
    const examples = state.screenFields && Array.isArray(state.screenFields.examples) ? state.screenFields.examples : [];
    if (!examples.length) return; // 保留 HTML 里的兜底示例按钮
    host.innerHTML = examples
      .map((item, index) => {
        const label = item && item.label ? String(item.label) : `示例 ${index + 1}`;
        const expression = item && item.expression ? String(item.expression) : "";
        const order = item && item.order_by ? ` data-order="${escapeHtml(item.order_by)}"` : "";
        const presetKey = item && item.preset ? String(item.preset) : "";
        const presetAttr = presetKey ? ` data-preset="${escapeHtml(presetKey)}"` : "";
        return `<button class="btn btn-ghost btn-sm" type="button" data-expression="${escapeHtml(expression)}"${order}${presetAttr}>${escapeHtml(label)}</button>`;
      })
      .join("");
  }

  async function loadScreenFields() {
    if (state.screenFields) {
      renderScreenExamples();
      return state.screenFields;
    }
    if (state.screenFieldsLoading) return state.screenFieldsLoading;
    state.screenFieldsLoading = (async () => {
      try {
        const data = await api("/screen/fields", { timeout: 30000 });
        if (!data || typeof data !== "object") throw new Error("字段元数据为空");
        state.screenFields = data;
        renderScreenExamples();
        return data;
      } catch (error) {
        // 字段元数据只用于提示，失败不阻断手写表达式
        console.warn("选股字段加载失败", errorDetail(error));
        return null;
      } finally {
        state.screenFieldsLoading = null;
      }
    })();
    return state.screenFieldsLoading;
  }

  function applyScreenExample(expression, orderBy) {
    const text = String(expression || "").trim();
    if (!text) return;
    $("screen-expression").value = text;
    if (orderBy) $("screen-order").value = String(orderBy);
    $("screen-expression").focus();
  }

  async function applyScreenPresetByKey(key) {
    const select = $("screen-preset");
    if (!select) return;
    if (!state.screenPresets || !state.screenPresets.length) {
      await loadScreenPresets();
    }
    select.value = key;
    if (select.value !== key) {
      toast("没有找到选股规则 " + key + "：请先刷新页面");
      return;
    }
    applyScreenPreset();
    const box = $("screen-expression");
    if (box) box.scrollIntoView({ block: "nearest" });
  }

  function screenUniverseLabel(universe) {
    if (Array.isArray(universe)) return `自定义 ${universe.length} 只`;
    if (universe === "all_a") return "全 A（PIT）";
    if (universe === "local") return "仅本地";
    return String(universe || "—");
  }

  function boardSummaryHtml(summary) {
    if (!summary || typeof summary !== "object") return "";
    const parts = Object.keys(summary)
      .filter((key) => Number(summary[key]) > 0)
      .map((key) => `${SCREEN_BOARD_LABELS[key] || key} ${fmtInt(summary[key])}`);
    if (!parts.length) return "";
    return `<p class="screen-summary screen-summary-meta">候选池板块：${escapeHtml(parts.join(" · "))}</p>`;
  }

  function renderScreenResult(data) {
    const rows = Array.isArray(data.rows) ? data.rows : [];
    const scanned = data.scanned;
    const count = data.count;

    const summary = $("screen-summary");
    summary.hidden = false;
    summary.innerHTML =
      `<p class="screen-summary">扫描 ${escapeHtml(fmtInt(scanned))} 只，命中 ${escapeHtml(fmtInt(count))} 只，返回 ${escapeHtml(fmtInt(rows.length))} 条</p>` +
      `<p class="screen-summary screen-summary-meta">交易日 ${escapeHtml(fmtDate(data.as_of))} · 股票池 ${escapeHtml(screenUniverseLabel(data.universe))} · 数据版本 ${escapeHtml(String(data.data_version || "—"))} · 本地覆盖 ${escapeHtml(fmtInt(data.local_codes))} 只</p>` +
      boardSummaryHtml(data.board_summary);

    renderWarnings("screen-warnings", data.warnings);

    const badge = $("screen-badge");
    badge.textContent = `命中 ${fmtInt(count)} 只`;
    badge.dataset.tone = rows.length ? "ok" : "warn";

    const table = $("screen-table");
    const empty = $("screen-empty");
    const body = $("screen-body");
    if (!rows.length) {
      table.hidden = true;
      body.innerHTML = "";
      empty.hidden = false;
      empty.textContent = "没有符合条件的标的：可放宽表达式，或减少过滤条件。";
      return;
    }
    empty.hidden = true;
    table.hidden = false;
    body.innerHTML = rows
      .map((row, index) => {
        const code = String(row.code || "");
        const rank = row.rank === null || row.rank === undefined ? index + 1 : row.rank;
        return `<tr data-code="${escapeHtml(code)}" data-clickable="true" tabindex="0" role="button" title="查看 ${escapeHtml(code)} 行情">
          <td class="num">${escapeHtml(rank)}</td>
          <td><code>${escapeHtml(code)}</code></td>
          <td>${escapeHtml(row.name || "—")}</td>
          <td>${escapeHtml(SCREEN_BOARD_LABELS[row.board] || row.board || "—")}</td>
          <td class="num">${escapeHtml(fmtNumber(row.score, 4))}</td>
          <td class="num">${escapeHtml(fmtPrice(row.close))}</td>
          <td class="num">${escapeHtml(fmtMoney(row.amount))}</td>
        </tr>`;
      })
      .join("");
  }

  function screenProgress(visible, text, ratio) {
    const line = $("screen-progress");
    if (!line) return;
    line.hidden = !visible;
    if (!visible) return;
    const bar = $("screen-progress-bar");
    if (bar) bar.style.width = `${Math.max(0, Math.min(100, (ratio || 0) * 100)).toFixed(1)}%`;
    const label = $("screen-progress-text");
    if (label && text) label.textContent = text;
  }

  function sleep(ms) {
    return new Promise((resolve) => window.setTimeout(resolve, ms));
  }

  async function runScreen() {
    const summary = $("screen-summary");
    summary.hidden = true;
    summary.innerHTML = "";
    renderWarnings("screen-warnings", []);
    screenProgress(true, "正在创建选股任务…", 0);
    await withButton($("screen-run"), "选股中…", async () => {
      try {
        const body = screenBody();
        const job = await api("/screen/jobs", { method: "POST", body, timeout: 30000 });
        const jobId = String((job && job.job_id) || "");
        if (!jobId) throw new Error("后端没有返回任务号");
        let data = null;
        const startedAt = Date.now();
        for (;;) {
          await sleep(400);
          const snap = await api(`/screen/jobs/${encodeURIComponent(jobId)}`, { timeout: 30000 });
          const done = num(snap.done) || 0;
          const total = num(snap.total) || 0;
          const elapsed = Math.max(0, Math.round((num(snap.elapsed_ms) || 0) / 1000));
          if (snap.status === "done") {
            screenProgress(false);
            data = snap.result;
            break;
          }
          if (snap.status === "error") throw new Error(snap.error || "选股失败");
          const ratio = total ? done / total : 0;
          screenProgress(
            true,
            total ? `正在选股… 已扫描 ${fmtInt(done)} / ${fmtInt(total)} · ${elapsed}s` : `正在选股… ${elapsed}s`,
            ratio,
          );
          if (Date.now() - startedAt > 600000) throw new Error("选股超时（10 分钟）");
        }
        renderScreenResult(data);
        screenProgress(false);
        const hits = num(data.count);
        toast(`选股完成 · 命中 ${fmtInt(hits)} 只`, hits ? "ok" : "warn");
      } catch (error) {
        screenProgress(false);
        const detail = errorDetail(error) || "选股失败";
        summary.hidden = false;
        summary.innerHTML = `<p class="screen-summary screen-summary-error">选股失败：${escapeHtml(detail)}</p>`;
        $("screen-table").hidden = true;
        $("screen-empty").hidden = false;
        $("screen-empty").textContent = "选股失败：请按上方错误修正表达式或参数后重试。";
        const badge = $("screen-badge");
        badge.textContent = "失败";
        badge.dataset.tone = "bad";
        toast(`选股失败：${detail}`, "bad");
      }
    });
  }

  function screenPythonString(value) {
    return JSON.stringify(String(value ?? ""));
  }

  function toStrategyTemplate() {
    let expression = String($("screen-expression").value || "").trim();
    if (!expression) expression = SCREEN_DEFAULT_EXPRESSION;
    const presetKey = String(($("screen-preset") || {}).value || "").trim();
    let universe;
    try {
      const value = screenUniverseValue();
      universe = Array.isArray(value) ? `[${value.map(screenPythonString).join(", ")}]` : screenPythonString(value);
    } catch (error) {
      toast(errorDetail(error), "bad");
      return;
    }
    const orderBy = String($("screen-order").value || "").trim() || "score desc";
    const pyBool = (value) => (value ? "True" : "False");
    const key = "screen_pick";
    const source = `from app.strategy.api import Strategy


class ScreenPickStrategy(Strategy):
    key = "${key}"
    label = "选股轮动"
    params = {}

    def on_bar(self, ctx):
        rows = ctx.screen(
            ${screenPythonString(expression)},
            preset=${screenPythonString(presetKey)},
            universe=${universe},
            as_of=ctx.trade_date,
            order_by=${screenPythonString(orderBy)},
            exclude_st=${pyBool($("screen-exclude-st").checked)},
            exclude_suspended=${pyBool($("screen-exclude-suspended").checked)},
            tradable=${pyBool($("screen-tradable").checked)},
            boards=${JSON.stringify(screenBoards())},
        )
        if not rows:
            return
        weights = ctx.allocate(rows, method="score")
        ctx.target_weights(weights)
`;
    try {
      window.localStorage.setItem(
        SCREEN_DRAFT_STORAGE_KEY,
        JSON.stringify({ key, source, savedAt: new Date().toISOString() }),
      );
    } catch (error) {
      console.warn("策略草稿写入 localStorage 失败", errorDetail(error));
    }

    // 策略页的草稿就是「#strategy-key + #strategy-source」；这里直接复用，
    // 不改变策略页的读取/保存逻辑。
    state.selectedStrategy = key;
    state.selectedStrategyReadonly = false;
    state.strategyDirty = true;
    state.strategyLoadedKey = key;
    $("strategy-key").value = key;
    const editor = $("strategy-source");
    editor.readOnly = false;
    editor.disabled = false;
    editor.value = source;
    const current = $("strategy-current");
    current.textContent = `${key} · 未保存`;
    current.dataset.tone = "warn";
    $("strategy-sub").textContent = "已从选股页生成模板；确认后点保存（PUT /strategies/{key}）。";
    setStrategyButtons({ save: true, validate: true, run: true, del: false });
    updateStrategyLines();
    showRoute("strategies");
    history.replaceState(null, "", "#/strategies");
    toast(`已生成策略草稿 ${key}，确认后点保存`, "ok");
  }

  function openScreenAsset(code) {
    const asset = String(code || "").trim().toUpperCase();
    if (!asset) return;
    $("market-asset").value = asset;
    showRoute("market");
    history.replaceState(null, "", "#/market");
    scheduleMarketLoad(80);
  }

  function updateScreenFilterHint() {
    const labels = [];
    if ($("screen-exclude-st").checked) labels.push("排除 ST");
    if ($("screen-exclude-suspended").checked) labels.push("排除停牌");
    if ($("screen-tradable").checked) labels.push("仅可交易");
    $("screen-filter-hint").textContent = labels.length ? `已启用：${labels.join(" · ")}` : "未启用过滤";
  }

  function bindScreen() {
    const form = $("screen-form");
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        runScreen();
      });
    }
    const universe = $("screen-universe");
    const customField = $("screen-custom-field");
    const customInput = $("screen-custom");
    const syncUniverse = () => {
      const custom = universe.value === "custom";
      customField.hidden = !custom;
      if (custom) customInput.focus();
    };
    if (universe) {
      universe.addEventListener("change", syncUniverse);
      syncUniverse();
    }
    const examples = $("screen-examples");
    if (examples) {
      examples.addEventListener("click", (event) => {
        const button = event.target.closest("button");
        if (!button) return;
        if (button.dataset.preset) {
          applyScreenPresetByKey(button.dataset.preset);
          return;
        }
        applyScreenExample(button.dataset.expression, button.dataset.order);
      });
    }
    const toStrategy = $("screen-to-strategy");
    if (toStrategy) toStrategy.addEventListener("click", () => toStrategyTemplate());

    const body = $("screen-body");
    if (body) {
      body.addEventListener("click", (event) => {
        const row = event.target.closest("tr[data-code]");
        if (row) openScreenAsset(row.dataset.code);
      });
      body.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        const row = event.target.closest("tr[data-code]");
        if (!row) return;
        event.preventDefault();
        openScreenAsset(row.dataset.code);
      });
    }

    for (const id of ["screen-exclude-st", "screen-exclude-suspended", "screen-tradable"]) {
      const element = $(id);
      if (element) element.addEventListener("change", updateScreenFilterHint);
    }
    const asof = $("screen-asof");
    if (asof && !asof.value) asof.value = screenToday();
    updateScreenFilterHint();
  }

  // ==========================================================================
  // 数据管理页
  // ==========================================================================

  function bindData() {
    $("data-form").addEventListener("submit", (event) => {
      event.preventDefault();
      loadDataStatus();
    });
    $("data-sync-refresh").addEventListener("click", () => loadSyncRuns());
    $("data-availability").addEventListener("click", () => checkAvailability());
    $("data-ensure").addEventListener("click", () => ensureScope());
    $("data-cov-search").addEventListener("click", () => loadDataCoverage({ reset: true }));
    $("data-cov-rebuild").addEventListener("click", () => loadDataCoverage({ reset: true, refresh: true }));
    $("data-cov-more").addEventListener("click", () => loadDataCoverage({ reset: false }));
    $("data-cov-type").addEventListener("change", () => loadDataCoverage({ reset: true }));
    $("data-cov-q").addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        loadDataCoverage({ reset: true });
      }
    });
    $("data-cov-body").addEventListener("click", (event) => {
      const row = event.target.closest("tr[data-code]");
      if (!row) return;
      const type = state.dataCov.assetType === "stock" ? "stock" : state.dataCov.assetType;
      $("data-assets").value = `${type}:${row.dataset.code}`;
      toast(`已填入 ${type}:${row.dataset.code}，点「检查区间覆盖」看该标的明细`);
    });
  }

  function dataCovQuery({ offset = 0, refresh = false } = {}) {
    const params = new URLSearchParams();
    params.set("asset_type", $("data-cov-type").value || "stock");
    params.set("limit", String(state.dataCov.limit || 200));
    params.set("offset", String(offset));
    if (refresh) params.set("refresh", "true");
    const keyword = $("data-cov-q").value.trim();
    if (keyword) params.set("q", keyword);
    return params.toString();
  }

  async function loadDataCoverage(options = {}) {
    const reset = options.reset !== false;
    const badge = $("data-cov-badge");
    if (badge) {
      badge.textContent = "加载中";
      badge.dataset.tone = "muted";
    }
    const offset = reset ? 0 : state.dataCov.rows.length;
    try {
      const data = await api(`/data/coverage?${dataCovQuery({ offset, refresh: !!options.refresh })}`);
      state.dataCov.assetType = data.asset_type || "stock";
      state.dataCov.total = data.total || 0;
      state.dataCov.summary = data.summary || null;
      state.dataCov.generatedAt = data.generated_at || "";
      state.dataCov.rows = reset ? data.rows || [] : state.dataCov.rows.concat(data.rows || []);
      state.dataLoaded = true;
      renderDataCoverage();
    } catch (error) {
      if (badge) {
        badge.textContent = "读取失败";
        badge.dataset.tone = "bad";
      }
      showError("data-error", error, "入库区间读取失败");
    }
  }

  function fmtBytes(value) {
    const num = Number(value || 0);
    if (!num) return "—";
    if (num >= 1024 * 1024 * 1024) return `${(num / 1024 / 1024 / 1024).toFixed(2)} GB`;
    if (num >= 1024 * 1024) return `${(num / 1024 / 1024).toFixed(1)} MB`;
    return `${Math.round(num / 1024)} KB`;
  }

  function renderDataCoverage() {
    const cov = state.dataCov;
    const summary = cov.summary || {};
    const label = { stock: "股票", etf: "ETF", index: "指数" }[cov.assetType] || cov.assetType;
    const badge = $("data-cov-badge");
    if (badge) {
      badge.textContent = `${fmtInt(summary.assets)} 只`;
      badge.dataset.tone = summary.assets ? "ok" : "muted";
    }
    $("data-cov-summary").textContent =
      `${label}：${fmtInt(summary.assets)} 只 · 区间 ${fmtDate(summary.start)} ~ ${fmtDate(summary.end)} · ` +
      `K 线 ${fmtInt(summary.bars)} 根 · ${fmtBytes(summary.bytes)} · 索引 ${cov.generatedAt || "—"}`;
    const tbody = $("data-cov-body");
    if (!cov.rows.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="empty-cell">没有匹配的标的</td></tr>';
    } else {
      tbody.innerHTML = cov.rows
        .map(
          (row) => `<tr class="clickable-row" data-code="${escapeHtml(row.code)}">
            <td class="mono">${escapeHtml(row.code)}</td>
            <td>${escapeHtml(row.name || "—")}</td>
            <td class="mono">${fmtDate(row.start)}</td>
            <td class="mono">${fmtDate(row.end)}</td>
            <td class="num">${fmtInt(row.bars)}</td>
            <td class="num">${fmtBytes(row.bytes)}</td>
          </tr>`
        )
        .join("");
    }
    $("data-cov-count").textContent = `显示 ${fmtInt(cov.rows.length)} / ${fmtInt(cov.total)} 条`;
    $("data-cov-more").hidden = cov.rows.length >= cov.total;
  }

  function buildScopeFromForm() {
    const start = requireDate($("data-start").value, "开始日期");
    const end = requireDate($("data-end").value, "结束日期");
    requireRange(start, end);
    const assets = parseAssetList($("data-assets").value);
    return { assets, start_date: start, end_date: end, frequency: "daily" };
  }

  async function loadDataStatus(options = {}) {
    const params = new URLSearchParams();
    const start = $("data-start").value.trim();
    const end = $("data-end").value.trim();
    const tradeDate = $("data-trade-date").value.trim();
    if (/^\d{8}$/.test(start)) params.set("start_date", start);
    if (/^\d{8}$/.test(end)) params.set("end_date", end);
    if (/^\d{8}$/.test(tradeDate)) params.set("trade_date", tradeDate);
    const query = params.toString();
    if (!options.silent) hideError("data-error");
    try {
      const data = await api(`/data/status${query ? `?${query}` : ""}`);
      state.dataLoaded = true;
      renderDataStatus(data);
    } catch (error) {
      const badge = $("data-health-badge");
      if (badge) {
        badge.textContent = "检测失败";
        badge.dataset.tone = "bad";
      }
      if (!options.silent) showError("data-error", error, "数据状态读取失败");
    }
  }

  function renderDataStatus(data) {
    const cards = [
      {
        label: "数据目录",
        value: data.data_dir || "—",
        meta: "parquet base dir",
        tone: "",
        small: true,
      },
      {
        label: "日线文件",
        value: fmtInt(data.daily_file_count),
        meta: `区间覆盖 ${fmtInt(data.daily_range_ready_count)} · 指定日 ${fmtInt(data.daily_exact_date_ready_count)}`,
      },
      {
        label: "daily_basic 文件",
        value: fmtInt(data.daily_basic_file_count),
        meta: `区间覆盖 ${fmtInt(data.daily_basic_range_ready_count)} · 指定日 ${fmtInt(data.daily_basic_exact_date_ready_count)}`,
      },
      {
        label: "股票基础信息",
        value: data.stock_basic ? `已就绪 · ${fmtInt(data.stock_basic_count)}` : "缺失",
        meta: "stock/basic/data.parquet",
        tone: data.stock_basic ? "ok" : "bad",
      },
      {
        label: "交易日历",
        value: data.trade_calendar_sse ? "已就绪" : "缺失",
        meta: "exchange=SSE",
        tone: data.trade_calendar_sse ? "ok" : "bad",
      },
      {
        label: "日线健康度",
        value: data.daily_health || "—",
        meta: `覆盖率 ${fmtPct(data.daily_ready_ratio, { signed: false })} · 应有 ${fmtInt(data.expected_count)} 只`,
        tone: healthTone(data.daily_health),
      },
      {
        label: "daily_basic 健康度",
        value: data.daily_basic_health || "—",
        meta: `覆盖率 ${fmtPct(data.daily_basic_ready_ratio, { signed: false })} · 应有 ${fmtInt(data.expected_count)} 只`,
        tone: healthTone(data.daily_basic_health),
      },
      {
        label: "查询区间",
        value: data.start_date ? `${fmtDate(data.start_date)} ~ ${fmtDate(data.end_date)}` : "未指定",
        meta: `指定日 ${data.trade_date ? fmtDate(data.trade_date) : "—"}`,
      },
    ];

    $("data-cards").innerHTML = cards
      .map(
        (card) => `<div class="data-card"${card.tone ? ` data-tone="${card.tone}"` : ""}>
          <div class="data-label">${escapeHtml(card.label)}</div>
          <div class="data-value"${card.small ? ' style="font-size:12px"' : ""} title="${escapeHtml(card.value)}">${escapeHtml(card.value)}</div>
          <div class="data-meta">${escapeHtml(card.meta)}</div>
        </div>`,
      )
      .join("");

    const badge = $("data-health-badge");
    badge.textContent = `日线 ${data.daily_health || "未知"}`;
    badge.dataset.tone = healthTone(data.daily_health);
    renderWarnings("data-warnings", data.warnings);

    const topBadge = $("data-badge");
    topBadge.textContent = `日线 ${fmtInt(data.daily_file_count)} 文件 · ${data.daily_health || "未知"}`;
    topBadge.dataset.tone = healthTone(data.daily_health);
  }

  async function loadSyncRuns() {
    const table = $("data-sync-table");
    const thead = $("data-sync-thead");
    const tbody = $("data-sync-body");
    const empty = $("data-sync-empty");
    try {
      const records = await api("/data/sync-runs?limit=10");
      const list = Array.isArray(records) ? records : [];
      thead.innerHTML = `<tr><th>数据集</th><th>状态</th><th class="num">请求</th><th class="num">成功</th><th class="num">失败</th><th class="num">行数</th><th>创建时间</th><th class="num">耗时</th></tr>`;
      if (!list.length) {
        table.hidden = true;
        empty.hidden = false;
        empty.textContent = "暂无同步记录";
        return;
      }
      empty.hidden = true;
      table.hidden = false;
      tbody.innerHTML = list
        .map(
          (record) => `<tr>
            <td>${escapeHtml(record.dataset || "—")}</td>
            <td>${statusBadge(record.status)}</td>
            <td class="num">${escapeHtml(fmtInt(record.requested_count))}</td>
            <td class="num">${escapeHtml(fmtInt(record.success_count))}</td>
            <td class="num ${record.failed_count ? "bad" : ""}">${escapeHtml(fmtInt(record.failed_count))}</td>
            <td class="num">${escapeHtml(fmtInt(record.row_count))}</td>
            <td class="muted">${escapeHtml(fmtDateTime(record.created_at))}</td>
            <td class="num">${escapeHtml(isNum(record.duration_seconds) ? `${record.duration_seconds.toFixed(1)} s` : "—")}</td>
          </tr>`,
        )
        .join("");
    } catch (error) {
      table.hidden = true;
      empty.hidden = false;
      empty.textContent = `同步记录加载失败：${errorDetail(error)}`;
    }
  }

  async function checkAvailability() {
    hideError("data-error");
    try {
      const scope = buildScopeFromForm();
      const result = await api("/data/availability", { method: "POST", body: scope });
      renderAvailability(result, "availability");
    } catch (error) {
      showError("data-error", error, "区间覆盖检查失败");
    }
  }

  function renderAvailability(payload, mode) {
    const table = $("data-availability-table");
    const tbody = $("data-availability-body");
    const empty = $("data-availability-empty");
    const entries = payload && typeof payload === "object" ? Object.entries(payload) : [];
    if (!entries.length) {
      table.hidden = true;
      empty.hidden = false;
      empty.textContent = "接口没有返回覆盖信息";
      return;
    }
    empty.hidden = true;
    table.hidden = false;
    tbody.innerHTML = entries
      .map(([key, item]) => {
        const asset = item.asset ? fmtAsset(item.asset) : key;
        if (mode === "ensure") {
          const covered = Boolean(item.after && item.after.covers_requested_range);
          const status = item.status || (item.synced ? "synced" : covered ? "ready" : "missing");
          const tone = status === "ready" ? "ok" : status === "synced" ? "info" : "warn";
          const rows = item.sync_rows ?? (item.sync_result && item.sync_result.row_count) ?? (item.after && item.after.rows);
          const message =
            item.message ||
            (item.sync_result && item.sync_result.message) ||
            (item.synced ? "已从远端同步" : covered ? "本地数据已覆盖请求区间" : "本地数据未覆盖请求区间");
          return `<tr>
            <td>${escapeHtml(asset)}</td>
            <td><span class="badge" data-tone="${tone}">${escapeHtml(status)}</span></td>
            <td class="num">${escapeHtml(fmtInt(rows))}</td>
            <td>${covered ? '<span class="badge" data-tone="ok">已覆盖</span>' : '<span class="badge" data-tone="warn">未覆盖</span>'}</td>
            <td class="muted">${escapeHtml(message)}</td>
          </tr>`;
        }
        const exists = Boolean(item.exists);
        const covers = Boolean(item.covers_requested_range);
        const range = item.start_date ? `${fmtDate(item.start_date)} ~ ${fmtDate(item.end_date)}` : "—";
        return `<tr>
          <td>${escapeHtml(asset)}</td>
          <td>${exists ? '<span class="badge" data-tone="ok">存在</span>' : '<span class="badge" data-tone="bad">缺失</span>'}</td>
          <td class="num">${escapeHtml(fmtInt(item.rows))}</td>
          <td>${escapeHtml(range)}</td>
          <td>${covers ? '<span class="badge" data-tone="ok">已覆盖</span>' : '<span class="badge" data-tone="warn">未覆盖</span>'}</td>
        </tr>`;
      })
      .join("");
    const headers = table.querySelector("thead");
    if (headers) {
      headers.innerHTML =
        mode === "ensure"
          ? "<tr><th>资产</th><th>状态</th><th class=\"num\">同步行数</th><th>覆盖</th><th>说明</th></tr>"
          : "<tr><th>资产</th><th>存在</th><th class=\"num\">行数</th><th>数据起止</th><th>覆盖请求区间</th></tr>";
    }
  }

  async function ensureScope() {
    hideError("data-error");
    const button = $("data-ensure");
    await withButton(button, "同步中…", async () => {
      try {
        const scope = buildScopeFromForm();
        const result = await api("/data/ensure-scope", { method: "POST", body: scope, timeout: 180000 });
        renderAvailability(result, "ensure");
        toast("同步请求已返回，正在刷新数据状态", "ok");
        await loadDataStatus({ silent: true });
        await loadSyncRuns();
      } catch (error) {
        showError("data-error", error, "同步失败（无 Tushare token 时会立即失败）");
      }
    });
  }

  // ==========================================================================
  // 设置页
  // ==========================================================================

  function bindSettings() {
    $("settings-refresh").addEventListener("click", () => loadSettings());
    $("refresh-health").addEventListener("click", async () => {
      await loadHealth();
      toast("健康检查已刷新");
    });
  }

  async function loadHealth() {
    const chip = $("global-status");
    const text = $("global-status-text");
    const badge = $("health-badge");
    try {
      const data = await api("/health", { timeout: 10000 });
      const status = data && data.status ? String(data.status) : "unknown";
      const ok = status.toLowerCase() === "ok";
      chip.dataset.state = ok ? "ok" : "bad";
      text.textContent = ok ? `服务正常 · ${data.app || "qbw"}` : `服务状态 ${status}`;
      badge.textContent = `${data.app || "qbw"} · ${status}`;
      badge.dataset.tone = ok ? "ok" : "bad";
      badge.title = `env: ${data.env || "—"}`;
      return data;
    } catch (error) {
      chip.dataset.state = "bad";
      text.textContent = "服务不可用";
      badge.textContent = "服务不可用";
      badge.dataset.tone = "bad";
      badge.title = errorDetail(error);
      throw error;
    }
  }

  async function loadSettings() {
    hideError("settings-error");
    const cards = [];
    let health = null;
    let status = null;
    try {
      health = await loadHealth();
    } catch (error) {
      showError("settings-error", error, "GET /health 失败");
    }
    try {
      status = await api("/data/status");
    } catch (error) {
      if (!health) showError("settings-error", error, "GET /data/status 失败");
      cards.push({
        label: "数据状态",
        value: "读取失败",
        meta: errorDetail(error),
        tone: "bad",
      });
    }
    if (health) {
      cards.push(
        {
          label: "服务状态",
          value: String(health.status || "unknown"),
          meta: "GET /health",
          tone: String(health.status).toLowerCase() === "ok" ? "ok" : "bad",
        },
        { label: "应用", value: String(health.app || "—"), meta: "app" },
        { label: "环境", value: String(health.env || "—"), meta: "env" },
      );
    }
    if (status) {
      cards.push(
        { label: "数据目录", value: status.data_dir || "—", meta: "paths.data_dir", small: true },
        {
          label: "日线文件",
          value: `${fmtInt(status.daily_file_count)} 个`,
          meta: `健康度 ${status.daily_health || "未知"}`,
          tone: healthTone(status.daily_health),
        },
        {
          label: "股票基础",
          value: status.stock_basic ? `${fmtInt(status.stock_basic_count)} 只` : "缺失",
          meta: "stock_basic",
          tone: status.stock_basic ? "ok" : "bad",
        },
        {
          label: "交易日历",
          value: status.trade_calendar_sse ? "已就绪" : "缺失",
          meta: "SSE",
          tone: status.trade_calendar_sse ? "ok" : "bad",
        },
        {
          label: "daily_basic",
          value: `${fmtInt(status.daily_basic_file_count)} 个`,
          meta: `健康度 ${status.daily_basic_health || "未知"}`,
          tone: healthTone(status.daily_basic_health),
        },
      );
    }
    $("settings-cards").innerHTML = cards
      .map(
        (card) => `<div class="data-card"${card.tone ? ` data-tone="${card.tone}"` : ""}>
          <div class="data-label">${escapeHtml(card.label)}</div>
          <div class="data-value"${card.small ? ' style="font-size:12px"' : ""} title="${escapeHtml(card.value)}">${escapeHtml(card.value)}</div>
          <div class="data-meta">${escapeHtml(card.meta)}</div>
        </div>`,
      )
      .join("");
    if (status) {
      const topBadge = $("data-badge");
      topBadge.textContent = `日线 ${fmtInt(status.daily_file_count)} 文件 · ${status.daily_health || "未知"}`;
      topBadge.dataset.tone = healthTone(status.daily_health);
    }
    loadSettingsConfig();
  }

  // ---------- 设置：Tushare Token / 定时任务 ----------

  const TOKEN_SOURCE_TEXT = {
    env: "环境变量 TUSHARE_TOKEN（优先级最高，设置页改不动）",
    "secrets.json": "本机 config/secrets.json",
    "settings.toml": "config/settings.toml",
    "amv_bt/.ts_token": "历史文件 ../amv_bt/.ts_token",
    none: "未配置",
  };

  async function loadSettingsConfig() {
    hideError("settings-token-error");
    try {
      const data = await api("/settings");
      renderSettingsConfig(data);
      return data;
    } catch (error) {
      showError("settings-token-error", error, "GET /settings 失败");
      return null;
    }
  }

  function renderSettingsConfig(data) {
    if (!data) return;
    const tushare = data.tushare || {};
    const scheduler = data.scheduler || {};
    const badge = $("settings-token-badge");
    if (badge) {
      badge.textContent = tushare.has_token ? `已配置 ${tushare.token_masked || ""}` : "未配置";
      badge.dataset.tone = tushare.has_token ? "ok" : "bad";
    }
    const stateEl = $("settings-token-state");
    if (stateEl) {
      const sourceText = TOKEN_SOURCE_TEXT[tushare.source] || tushare.source || "未知";
      const lockNote = tushare.locked_by_env
        ? `<div class="inline-hint">Token 来自环境变量，设置页保存不会生效；如需改请先清掉环境变量。</div>`
        : "";
      stateEl.innerHTML = `<span>当前来源：<code>${escapeHtml(sourceText)}</code></span>
        <span>存储位置：<code>${escapeHtml((data.paths && data.paths.secrets_file) || "config/secrets.json")}</code></span>
        ${lockNote}`;
    }
    const tokenInput = $("settings-token");
    if (tokenInput) {
      tokenInput.disabled = !!tushare.locked_by_env;
      tokenInput.placeholder = tushare.has_token ? "已配置；留空表示不修改" : "粘贴 tushare token";
    }
    const schedulerBox = $("settings-scheduler");
    if (schedulerBox) {
      schedulerBox.checked = scheduler.enabled !== undefined ? !!scheduler.enabled : !!scheduler.running;
    }
    const schedNote = $("settings-scheduler-state");
    if (schedNote) {
      const cron = scheduler.cron || "mon-fri 15:10";
      const next = scheduler.jobs && scheduler.jobs.length ? scheduler.jobs[0].next_run : null;
      schedNote.innerHTML = `调度：<code>${escapeHtml(cron)}</code>`
        + (scheduler.running ? ` · <span data-tone="ok">运行中</span>` : ` · <span>未运行</span>`)
        + (next ? ` · 下次 <code>${escapeHtml(String(next))}</code>` : "");
    }
    // 读到真实配置后才允许操作，避免面板还没加载就点保存把定时任务误关掉
    state.settingsLoaded = true;
    ["settings-save", "settings-test", "settings-clear"].forEach((id) => {
      const btn = $(id);
      if (btn) btn.disabled = false;
    });
  }

  async function saveSettingsConfig(opts = {}) {
    if (!state.settingsLoaded) {
      toast("设置还在加载，请稍候");
      return null;
    }
    const tokenInput = $("settings-token");
    const schedulerBox = $("settings-scheduler");
    const body = {};
    const rawToken = tokenInput ? String(tokenInput.value || "").trim() : "";
    if (opts.clear) body.tushare_token = "";
    else if (rawToken) body.tushare_token = rawToken;
    if (schedulerBox) body.scheduler_enabled = !!schedulerBox.checked;
    if (!Object.keys(body).length) {
      toast("没有要保存的改动");
      return null;
    }
    const btn = $(opts.clear ? "settings-clear" : "settings-save");
    if (btn) btn.disabled = true;
    try {
      const data = await api("/settings", { method: "PUT", body });
      if (tokenInput) tokenInput.value = "";
      renderSettingsConfig(data);
      toast(opts.clear ? "已清除 token" : "设置已保存");
      return data;
    } catch (error) {
      showError("settings-token-error", error, "PUT /settings 失败");
      return null;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function testTushareToken() {
    const tokenInput = $("settings-token");
    const rawToken = tokenInput ? String(tokenInput.value || "").trim() : "";
    const button = $("settings-test");
    if (button) button.disabled = true;
    hideError("settings-token-error");
    try {
      const data = await api("/settings/tushare/test", {
        method: "POST",
        body: rawToken ? { token: rawToken } : {},
      });
      const rows = (data && data.rows) || 0;
      toast(`Tushare 连通正常：返回 ${rows} 行交易日历`);
      return data;
    } catch (error) {
      showError("settings-token-error", error, "POST /settings/tushare/test 失败");
      return null;
    } finally {
      if (button) button.disabled = false;
    }
  }

  function bindSettingsConfig() {
    const save = $("settings-save");
    if (save) save.addEventListener("click", () => saveSettingsConfig());
    const test = $("settings-test");
    if (test) test.addEventListener("click", () => testTushareToken());
    const clear = $("settings-clear");
    if (clear) {
      clear.addEventListener("click", () => {
        if (!window.confirm("确定清除已保存的 tushare token？清除后同步行情会失败。")) return;
        saveSettingsConfig({ clear: true });
      });
    }
  }

  // ==========================================================================
  // 今日信号
  // ==========================================================================

  function signalCard(label, value, sub, tone) {
    return `<div class="metric-card"${tone ? ` data-tone="${tone}"` : ""}>
      <div class="metric-label">${escapeHtml(label)}</div>
      <div class="metric-value">${escapeHtml(value)}</div>
      <div class="metric-sub">${escapeHtml(sub)}</div>
    </div>`;
  }

  function renderSignal(record) {
    const body = $("sig-body");
    const empty = $("sig-empty");
    const badge = $("sig-position");
    if (!record) {
      if (empty) empty.hidden = false;
      if (body) body.hidden = true;
      if (badge) {
        badge.textContent = "无记录";
        badge.dataset.tone = "muted";
      }
      return;
    }

    const pos = record.position || {};
    const sig = record.signal || {};
    const inPosition = pos.in_position === true;
    if (empty) empty.hidden = true;
    if (body) body.hidden = false;
    if (badge) {
      badge.textContent = `${labelOf(record.price_code)} · ${record.as_of} · ${inPosition ? "持仓" : "空仓"}`;
      badge.dataset.tone = inPosition ? "accent" : "muted";
    }

    const actionTone = record.action === "buy" ? "accent" : record.action === "sell" ? "bad" : "";
    const cards = [
      signalCard("今日动作", record.action_text || record.action || "—", record.reason_text || "—", actionTone),
      signalCard(
        "0AMV 今日",
        isNum(sig.amv_pct) ? fmtPct(sig.amv_pct / 100, { signed: true }) : "—",
        `两日累计 ${isNum(sig.amv_two_day) ? sig.amv_two_day.toFixed(2) + "%" : "—"}`,
        isNum(sig.amv_pct) && sig.amv_pct > 0 ? "accent" : "bad",
      ),
      signalCard(
        "0AMV vs MA10",
        sig.ma_broken ? "跌破" : "在上方",
        isNum(sig.ma) ? `MA10 ${(sig.ma / 1e12).toFixed(3)} 万亿` : "—",
        sig.ma_broken ? "bad" : "",
      ),
      signalCard(
        "持有",
        inPosition && isNum(pos.holding_days) ? `${pos.holding_days} 个交易日` : "—",
        inPosition && isNum(pos.entry_price)
          ? `成本 ${fmtPrice(pos.entry_price)}（${fmtDate(pos.entry_date)}）`
          : "空仓中",
      ),
      signalCard(
        "浮动 / 距峰值",
        inPosition && isNum(pos.unrealized_return) ? fmtPct(pos.unrealized_return, { signed: true }) : "—",
        inPosition && isNum(pos.peak_drawdown) ? `距峰值 ${fmtPct(pos.peak_drawdown)}` : "—",
        inPosition && isNum(pos.unrealized_return) && pos.unrealized_return < 0 ? "bad" : "",
      ),
      signalCard(
        "下一交易日",
        record.next_order ? `${record.next_order.side === "sell" ? "卖出" : "买入"}·开盘` : "无挂单",
        record.next_order ? record.next_order.reason_text : "持仓则等收盘信号，空仓则等入场",
        record.next_order ? "bad" : "",
      ),
    ];
    const metrics = $("sig-metrics");
    if (metrics) metrics.innerHTML = cards.join("");

    const next = $("sig-next");
    if (next) {
      next.textContent = record.next_order
        ? `待执行：下一交易日开盘${record.next_order.side === "sell" ? "卖出" : "买入"}（${record.next_order.reason_text}）`
        : "待执行：无。持仓时每日收盘检查三项止损；空仓时每日收盘检查入场条件。";
    }
    const dataLine = $("sig-data");
    if (dataLine) {
      const info = record.data || {};
      dataLine.textContent = `数据：${info.message || "—"}（最后一根 ${info.last_bar || "—"}，落后 ${info.lag_days ?? "—"} 天）`;
      dataLine.dataset.tone = info.fresh === false ? "bad" : "";
    }
    const recLine = $("sig-reconcile");
    if (recLine) {
      const rec = record.reconcile || {};
      recLine.textContent = `对账：模型${rec.model_in_position ? "持仓" : "空仓"} / 账本${
        rec.ledger_in_position ? "持仓" : "空仓"
      } → ${rec.match ? "一致" : "不一致，请核对账本或成交"}`;
      recLine.dataset.tone = rec.match ? "" : "bad";
    }

    const ledger = record.ledger || {};
    const posSelect = $("sig-ledger-pos");
    if (posSelect) posSelect.value = ledger.in_position ? "true" : "false";
    const dateInput = $("sig-ledger-date");
    if (dateInput && !dateInput.value) dateInput.value = ledger.entry_date || "";
    const priceInput = $("sig-ledger-price");
    if (priceInput && !priceInput.value && isNum(ledger.entry_price)) priceInput.value = String(ledger.entry_price);
  }

  async function loadSignal() {
    try {
      const record = await api("/signals/latest");
      renderSignal(record);
    } catch (error) {
      renderSignal(null);
      console.warn("信号加载失败", errorDetail(error));
    }
  }

  async function runSignal() {
    const button = $("sig-refresh");
    if (button) button.disabled = true;
    try {
      const record = await api("/signals/run", { method: "POST", body: {} });
      renderSignal(record);
      toast(`信号已更新：${record.as_of} · ${record.action_text}`, "info");
    } catch (error) {
      toast(errorDetail(error), "bad");
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function saveLedger() {
    const inPosition = ($("sig-ledger-pos") || {}).value === "true";
    const dateText = (($("sig-ledger-date") || {}).value || "").trim();
    const priceText = (($("sig-ledger-price") || {}).value || "").trim();
    const body = {
      in_position: inPosition,
      entry_date: dateText ? dateText.replace(/-/g, "") : null,
      entry_price: priceText ? Number(priceText) : null,
    };
    if (inPosition && !body.entry_date) {
      toast("持仓状态下请填写买入日（8 位数字，如 20261127）", "bad");
      return;
    }
    try {
      await api("/signals/ledger", { method: "PUT", body });
      toast("账本已保存", "info");
      await loadSignal();
    } catch (error) {
      toast(errorDetail(error), "bad");
    }
  }

  function bindSignals() {
    const refresh = $("sig-refresh");
    if (refresh) refresh.addEventListener("click", runSignal);
    const save = $("sig-ledger-save");
    if (save) save.addEventListener("click", saveLedger);
  }

  // ==========================================================================
  // 路由与初始化
  // ==========================================================================

  function routeFromHash() {
    const raw = String(window.location.hash || "")
      .replace(/^#\/?/, "")
      .split("?")[0]
      .toLowerCase();
    const resolved = ROUTE_ALIASES[raw] || raw;
    if (ROUTES[resolved]) {
      // 旧路由 #/portfolio 已合并进 #/backtest，访问时直接改写地址栏
      if (resolved !== raw) history.replaceState(null, "", `#/${resolved}`);
      return resolved;
    }
    return "market";
  }

  function showRoute(route) {
    const meta = ROUTES[route] || ROUTES.market;
    state.route = route;
    for (const name of Object.keys(ROUTES)) {
      const section = $(`workspace-${name}`);
      if (section) section.hidden = name !== route;
    }
    document.querySelectorAll(".nav-item[data-route]").forEach((item) => {
      if (item.dataset.route === route) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    });
    $("page-eyebrow").textContent = `WORKSPACE ${meta.index}`;
    $("page-title").textContent = meta.title;
    $("page-subtitle").textContent = meta.subtitle;
    document.title = `${meta.title} · qbw`;
    window.scrollTo(0, 0);

    if (route === "market") {
      // 行情页不再要求手填日期：进入即按当前标的 + 区间按钮自动拉一次
      if (!state.marketLoadedOnce) {
        scheduleMarketLoad(60);
      } else {
        window.setTimeout(fitMarketCharts, 30);
      }
    } else if (route === "backtest") {
      if (!state.strategiesLoaded) loadStrategies();
      if (!state.historyLoaded) loadHistory();
      loadSignal();
    } else if (route === "strategies") {
      if (!state.strategiesLoaded) loadStrategies();
      renderStrategyList();
      if (!state.selectedStrategy) {
        const first = state.userStrategies[0] || state.strategies[0];
        if (first) {
          selectStrategy(first.name, !state.userStrategies.length).catch(() => {});
        }
      }
      updateStrategyLines();
    } else if (route === "screen") {
      if (!state.screenFields) loadScreenFields();
      if (!state.screenPresets) loadScreenPresets();
    } else if (route === "data") {
      if (!state.dataLoaded) loadDataStatus();
      if (!state.dataCov.rows.length) loadDataCoverage({ reset: true });
      loadSyncRuns();
    } else if (route === "settings") {
      loadSettings();
    }
  }

  function bindRouter() {
    window.addEventListener("hashchange", () => showRoute(routeFromHash()));
    if (!window.location.hash) {
      history.replaceState(null, "", "#/market");
    }
  }

  function bindGlobal() {
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        const toastEl = $("toast");
        if (toastEl) toastEl.hidden = true;
      }
    });
  }

  const BUILD = "20261203b";

  function checkBuild() {
    const meta = document.querySelector('meta[name="qbw-build"]');
    const built = meta ? String(meta.getAttribute("content") || "") : "";
    if (!built || built === BUILD) return;
    console.warn("app.js 版本 " + BUILD + " 与页面 " + built + " 不一致：浏览器可能缓存了旧脚本");
    window.setTimeout(function () { toast("页面脚本是旧缓存（app.js），请按 Ctrl+F5 强制刷新"); }, 600);
  }

  async function init() {
    checkBuild();
    bindGlobal();
    bindMarket();
    bindBacktest();
    bindSignals();
    bindStrategies();
    bindScreener();
    bindScreen();
    bindData();
    bindSettings();
    bindSettingsConfig();
    bindAssetAutocomplete();
    bindRouter();
    bindCurveRanges();

    state.customIndicators = loadCustomIndicators();
    renderCustomChips();
    bindDropdowns();
    setMarketBars("all");
    updateMarketCounts();

    loadHealth().catch(() => {});
    loadAssetCatalog().catch(() => {});
    loadStrategies().catch((error) => console.warn("策略预加载失败", errorDetail(error)));
    loadIndicatorLibrary();
    loadDataStatus({ silent: true }).catch(() => {});
    showRoute(routeFromHash());
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
