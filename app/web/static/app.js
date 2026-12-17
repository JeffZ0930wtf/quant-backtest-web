"use strict";

/*
 * qbw · 前端应用
 * FastAPI + 原生 JS · 无构建步骤 · 无外部 CDN
 *
 * 职责：
 *  - 六个工作区（行情 / 回测 / 策略 / 选股 / 数据 / 设置）
 *  - 契约 §4/§5 结果渲染：16 项指标、净值与回撤、成交明细、payload
 *  - 所有请求错误都把后端 detail 原样呈现，不做静默吞错
 */
(() => {
  // ==========================================================================
  // 常量
  // ==========================================================================

  const ROUTES = {
    market: {
      index: "本机工作区",
      title: "行情",
      subtitle: "查看本地日线、成交量与技术指标。",
    },
    backtest: {
      index: "本机工作区",
      title: "回测",
      subtitle: "运行策略并查看收益、回撤与交易记录。",
    },
    strategies: {
      index: "本机工作区",
      title: "策略",
      subtitle: "查看、调整并管理策略。",
    },
    screen: {
      index: "本机工作区",
      title: "选股",
      subtitle: "按交易日筛选股票，保存方案并保留结果。",
    },
    data: {
      index: "本机工作区",
      title: "数据管理",
      subtitle: "查看数据可用日期并管理本地数据。",
    },
    settings: {
      index: "本机工作区",
      title: "设置",
      subtitle: "配置数据服务与更新任务。",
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
    { key: "trade_count", label: "已平仓往返", format: "int", sub: "closed round trips" },
    { key: "win_rate", label: "已平仓胜率", format: "pct", sub: "closed round trips only" },
    { key: "avg_trade_return", label: "单笔均值", format: "pct", signed: true, tone: "auto", sub: "avg_trade_return" },
    { key: "profit_factor", label: "盈亏比", format: "ratio", sub: "profit_factor" },
    { key: "initial_value", label: "初始资金", format: "money", sub: "initial_value" },
    { key: "final_value", label: "期末权益", format: "money", tone: "accent", sub: "final_value" },
  ];

  const STRATEGY_LABELS = {
    "buy-and-hold": "买入持有",
    "ma5-cross": "MA5 交叉",
    "amv-0amv": "AMV 0AMV",
    "amv-scale": "AMV 仓位",
    "amv-v5-portfolio": "AMV v5 多指数组合",
    "b1-gate": "B1 闸门",
    "b1-gate-v5": "B1 闸门 v5",
  };

  // 参数 id → 中文含义（展示用；GET /strategies 里没带 label 时按这里兜底）
  const PARAM_LABELS = {
    initial_cash: "初始资金",
    price_code: "价格序列",
    price_source: "价格来源",
    entry_threshold: "入场单日阈值 %",
    entry_floor: "入场当日下限 %",
    peak_stop: "峰值回撤止损",
    ma_window: "均线窗口",
    amv_stop: "0AMV 单日清仓 %",
    two_day_exit: "两日累计清仓 %",
    two_day_floor: "两日清仓当日下限 %",
    tranches: "分批份数",
    rebound: "反弹加仓方式",
    sleeves: "指数权重",
    rebalance: "再平衡方式",
    max_positions: "最大持仓数",
    hold_days: "持有期限（交易日）",
    hold_days_enabled: "启用期限退出",
    min_gain: "期限内最低涨幅 %",
    stop_loss: "止损 %",
    exclude_st: "排除 ST",
    big_vol_mult: "放量倍数",
    big_drop: "长阴跌幅 %",
    white_trim: "白线减仓",
    readd_on_signal: "信号日补回",
    shadow_exit: "长阴减仓",
    shadow_bear_trim: "长阴减仓比例",
    shadow_vol_mult: "长阴放量倍数",
    shadow_range_min: "长阴振幅下限 %",
    shadow_shadow_min: "长阴下影下限 %",
    shadow_body_ratio: "长阴实体占比",
    shadow_high_ratio: "长阴高点位置",
    mv_min: "最小市值",
    mv_max: "最大市值",
    seed: "随机种子",
    amv_liquidate: "0AMV 清仓开关",
    amv_exit_timing: "0AMV 出场时点",
    amv_fast_ma: "快速均线",
    amv_crash_same_day: "暴跌当日清仓",
    amv_exit_mode: "0AMV 清仓方式",
    amv_trim_ma: "减仓均线",
    amv_path: "AMV 数据路径",
    calendar_path: "交易日历路径",
    window: "窗口长度",
  };

  // 净值曲线可叠加的指数（数据来自 /data/history/query 的 index 序列）
  const EQUITY_OVERLAYS = [
    { code: "932000.CSI", label: "中证2000" },
    { code: "000905.SH", label: "中证500" },
    { code: "000300.SH", label: "沪深300" },
    { code: "000852.SH", label: "中证1000" },
    { code: "000001.SH", label: "上证指数" },
    { code: "399006.SZ", label: "创业板指" },
    { code: "000016.SH", label: "上证50" },
  ];

  // 回测表单统一维护、不再出现在策略参数里的字段
  const GLOBAL_PARAM_KEYS = new Set(["initial_cash", "start_date", "end_date", "adjust"]);

  const SLEEVE_LABELS = {
    idx2000: "中证2000",
    idx500: "中证500",
    idx300: "沪深300",
    etf512100_qfq: "ETF 512100",
    etf510300: "ETF 510300",
    etf510500: "ETF 510500",
  };

  const REASON_LABELS = {
    signal: "信号",
    ma_break: "均线突破",
    peak_stop: "峰值止损",
    amv_stop: "AMV 止损",
    amv_two_day: "两日清仓",
    eod: "日内平仓",
    liquidate: "清仓",
    rebalance: "调仓",
    rank_exit: "排名退出",
  };

  const OVERLAY_COLORS = ["#f0b429", "#58a6ff", "#4fd1b5", "#c792ea", "#ff9f7a"];

  const state = {
    route: "market",
    strategies: [],
    strategiesLoaded: false,
    strategiesLoadingPromise: null,
    strategySource: "unavailable",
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
    marketView: null,
    marketLayout: null,
    marketLoadedOnce: false,
    marketRequestId: 0,
    customIndicators: [],
    lastBacktestCurve: null,
    lastBacktestRange: "all",
    equityPoints: null,
    equityOverlaySeries: null,
    overlayRequestId: 0,
    indexCache: Object.create(null),
    universeDrafts: Object.create(null),
    universeActiveKey: null,
    selectedStrategy: null,
    strategySelectionVersion: 0,
    backtestTaskPromise: null,
    backtestTaskSubmission: null,
    backtestLatestTask: null,
    backtestCancelRequestPending: false,
    backtestCancelRequestPromise: null,
    backtestCancelTaskId: null,
    backtestRetryRequestPromise: null,
    backtestRetryRequestPending: false,
    strategyDirty: false,
    strategyLabelOriginal: "",
    strategyLabelDirty: false,
    strategyLoadedKey: null,
    strategyListErrors: Object.create(null),
    screenFields: null,
    screenFieldsLoading: null,
    latestScreenAssets: [],
    backtestParamsDrafts: Object.create(null),
    backtestParamsActiveKey: null,
    backtestParamValuesDrafts: Object.create(null),
    backtestEngineDraft: null,
    backtestEngineTouched: Object.create(null),
    backtestEngineEnvironmentInvalid: false,
    backtestEnvironmentCurrent: null,
    settingsEngineEnvironment: null,
    settingsEngineEnvironmentSource: "",
    settingsEngineEnvironmentLoaded: false,
    backtestPreviewRequestId: 0,
    backtestPreviewHash: null,
    backtestPreviewPolicy: null,
    backtestHistoryTasks: Object.create(null),
    backtestEngineNotice: "",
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
    const raw = String(status || "unknown");
    const labels = {
      success: "成功", succeeded: "成功", failed: "失败", running: "运行中",
      queued: "排队中", interrupted: "中断", partial: "部分失败",
      "已停止": "已停止", "运行被中断": "运行被中断",
    };
    const tone = ["success", "succeeded"].includes(raw) ? "ok"
      : raw === "failed" ? "bad"
        : ["running", "queued"].includes(raw) ? "info"
          : ["interrupted", "partial", "运行被中断"].includes(raw) ? "warn" : "muted";
    return `<span class="badge" data-tone="${tone}">${escapeHtml(labels[raw] || raw)}</span>`;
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

  const AC_INPUTS = ["market-asset", "bt-asset", "data-assets"];
  const AC_MULTI_INPUTS = ["bt-asset", "data-assets"];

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
      if (input.disabled || input.dataset.locked === "1") {
        closeAc();
        return;
      }
      const query = acQuery(input);
      if (!query) {
        closeAc();
        return;
      }
      try {
        const data = await api(`/assets/search?q=${encodeURIComponent(query)}&limit=10`);
        if (input.disabled || input.dataset.locked === "1") {
          closeAc();
          return;
        }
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
    if (!/^[0-9]{6}(\.[A-Za-z]{2,3})?$/.test(code)) {
      throw new Error(`资产代码应为 6 位数字（可带 .SH / .SZ / .CSI 后缀），收到：${code}`);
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

  function chartPalette() {
    const light = document.documentElement?.dataset?.theme === "light";
    const grid = light ? "rgba(50,79,108,0.11)" : "rgba(148,163,184,0.06)";
    return {
      layout: {
        textColor: light ? "#465f79" : "#8294ab",
        panes: { separatorColor: light ? "#ccd9e7" : "#223041", separatorHoverColor: light ? "#91b7de" : "#456588" },
      },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
    };
  }

  function bindTheme() {
    const button = $("theme-toggle");
    if (!button) return;
    function apply(light) {
      document.documentElement.dataset.theme = light ? "light" : "dark";
      const label = light ? "暗色" : "亮色";
      $("theme-label").textContent = label;
      button.title = "切换到" + label + "模式";
      button.setAttribute("aria-label", button.title);
      for (const chart of Object.values(state.charts)) chart?.applyOptions?.(chartPalette());
      window.QBWConsolidation?.themeChanged?.();
    }
    apply(document.documentElement.dataset.theme === "light");
    button.addEventListener("click", () => {
      apply(document.documentElement.dataset.theme !== "light");
      try { localStorage.setItem("qbw.theme", document.documentElement.dataset.theme); } catch {}
    });
  }

  function baseChartOptions(extra = {}) {
    const palette = chartPalette();
    const localization = Object.assign({ locale: "zh-CN" }, extra.localization || {});
    const merged = Object.assign(
      {
        autoSize: true,
        layout: {
          background: { type: "solid", color: "transparent" },
          ...palette.layout,
          fontFamily: '"Inter","Microsoft YaHei",system-ui,sans-serif',
          fontSize: 11,
        },
        grid: palette.grid,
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
        // 滚轮缩放（默认滚轮可能是平移）；双指捏合同样缩放
        handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
        handleScale: { axisPressedMouseMove: true, axisDoubleClickReset: true, mouseWheel: true, pinch: true },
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
    if (key === "btEquity") {
      state.equityPoints = points.length ? points : null;
      state.equityOverlaySeries = null;
    }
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

  async function loadIndexSeries(code, start, end) {
    const cacheKey = `${code}|${start}|${end}`;
    if (state.indexCache[cacheKey]) return state.indexCache[cacheKey];
    const data = await api("/data/history/query", {
      method: "POST",
      body: {
        assets: [{ asset_type: "index", code }],
        start_date: start,
        end_date: end,
        frequency: "daily",
      },
    });
    const rows = (data && (data[`index:${code}`] || data[Object.keys(data)[0]])) || [];
    if (!Array.isArray(rows) || !rows.length) {
      throw new Error(`本地没有 ${code} 在 ${start} ~ ${end} 的行情数据`);
    }
    const points = rows
      .map((row) => ({ time: toTime(row.trade_date), value: num(row.close) }))
      .filter((row) => row.time && row.value !== null);
    if (!points.length) throw new Error(`指数 ${code} 没有可用的收盘价`);
    state.indexCache[cacheKey] = points;
    return points;
  }

  function clearEquityOverlay() {
    state.overlayRequestId += 1;
    const chart = state.charts.btEquity;
    const series = state.equityOverlaySeries;
    if (chart && series) {
      try {
        chart.removeSeries(series);
      } catch {
        /* 图表可能已重建 */
      }
    }
    state.equityOverlaySeries = null;
    const legend = $("bt-equity-legend");
    if (legend) {
      legend.hidden = true;
      legend.innerHTML = "";
    }
  }

  async function applyEquityOverlay() {
    const select = $("bt-equity-overlay");
    if (!select) return;
    const code = String(select.value || "");
    const chart = state.charts.btEquity;
    const points = state.equityPoints;
    clearEquityOverlay();
    if (!code || !chart || !points || points.length < 2) return;

    const info = EQUITY_OVERLAYS.find((item) => item.code === code) || { code, label: code };
    const legend = $("bt-equity-legend");
    if (legend) {
      legend.hidden = false;
      legend.innerHTML = `<span class="swatch" style="background:#f0b429"></span>叠加 ${escapeHtml(info.label)}（${escapeHtml(code)}）· 加载中…`;
    }
    const requestId = ++state.overlayRequestId;
    const start = points[0].time.replace(/-/g, "");
    const end = points[points.length - 1].time.replace(/-/g, "");
    try {
      const rows = await loadIndexSeries(code, start, end);
      if (
        requestId !== state.overlayRequestId ||
        state.charts.btEquity !== chart ||
        state.equityPoints !== points
      ) {
        return;
      }
      const closeByTime = new Map(rows.map((row) => [row.time, row.value]));
      let baseEquity = null;
      let baseClose = null;
      const data = [];
      for (const point of points) {
        const close = closeByTime.get(point.time);
        if (close === undefined) continue;
        if (baseClose === null) {
          baseClose = close;
          baseEquity = point.value;
        }
        data.push({ time: point.time, value: (baseEquity * close) / baseClose });
      }
      if (data.length < 2) throw new Error(`指数 ${code} 与净值曲线的重叠交易日不足`);
      const lib = chartLib();
      const series = chart.addSeries(lib.LineSeries, {
        color: "#f0b429",
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: true,
        priceFormat: { type: "price", precision: 2, minMove: 0.01 },
      });
      series.setData(data);
      state.equityOverlaySeries = series;
      if (legend) {
        legend.innerHTML = `<span class="swatch" style="background:#f0b429"></span>叠加 ${escapeHtml(info.label)}（${escapeHtml(code)}）· 与净值同起点归一`;
      }
    } catch (error) {
      if (requestId !== state.overlayRequestId) return;
      clearEquityOverlay();
      select.value = "";
      toast(`叠加指数加载失败：${errorDetail(error)}`, "bad");
    }
  }

  function zoomEquity(factor) {
    const chart = state.charts.btEquity;
    if (!chart) return;
    const timeScale = chart.timeScale();
    const range = timeScale.getVisibleLogicalRange();
    if (!range) return;
    const center = (range.from + range.to) / 2;
    const span = Math.max(5, (range.to - range.from) * factor);
    timeScale.setVisibleLogicalRange({ from: center - span / 2, to: center + span / 2 });
  }

  function resetEquityZoom() {
    const chart = state.charts.btEquity;
    if (chart) chart.timeScale().fitContent();
  }

  function bindEquityTools() {
    const overlay = $("bt-equity-overlay");
    if (overlay) {
      overlay.addEventListener("change", () => {
        applyEquityOverlay().catch(() => {});
      });
    }
    const zoomIn = $("bt-zoom-in");
    if (zoomIn) zoomIn.addEventListener("click", () => zoomEquity(0.65));
    const zoomOut = $("bt-zoom-out");
    if (zoomOut) zoomOut.addEventListener("click", () => zoomEquity(1.55));
    const reset = $("bt-zoom-reset");
    if (reset) reset.addEventListener("click", resetEquityZoom);
    const element = $("bt-equity-chart");
    if (element) element.addEventListener("dblclick", resetEquityZoom);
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

  const MARKET_LAYOUT_KEY = "qbw.marketPanes.v1";
  const PANE_TITLES = { volume: "成交量", macd: "MACD", kdj: "KDJ", amv: "活跃市值 0AMV", amount: "成交额" };

  function marketPaneChoices() {
    const choices = new Map(Object.entries(PANE_TITLES));
    for (const item of state.customIndicators) {
      if (item.location === "pane") choices.set("custom:" + item.key, item.label);
    }
    return choices;
  }

  function marketLayoutFor(choices, saved) {
    const keys = [...choices.keys()];
    // 首次打开时保留原有四张副图，以及此前已经添加的自定义副图。
    const defaults = keys.filter((id) => id !== "amount");
    const count = Number.isInteger(saved?.count)
      ? Math.max(0, Math.min(saved.count, keys.length)) : defaults.length;
    const slots = Array.isArray(saved?.slots) ? saved.slots.slice(0, keys.length) : defaults;
    const unused = keys.filter((id) => !slots.includes(id));
    for (let i = 0; i < count || i < slots.length; i++) {
      if (!choices.has(slots[i])) slots[i] = unused.shift();
    }
    return { count, slots };
  }

  function initMarketLayout() {
    let saved;
    try {
      saved = JSON.parse(localStorage.getItem(MARKET_LAYOUT_KEY));
    } catch {
      // 存储不可用时仍可在当前页调整布局。
    }
    state.marketLayout = marketLayoutFor(marketPaneChoices(), saved);
    renderPaneCount();
  }

  function renderPaneCount() {
    const select = $("market-pane-count");
    const max = marketPaneChoices().size;
    select.replaceChildren();
    for (let i = 0; i <= max; i++) select.add(new Option(i ? i + " 张" : "仅主图", String(i)));
    select.value = String(state.marketLayout.count);
  }

  function saveMarketLayout() {
    state.marketLayout = marketLayoutFor(marketPaneChoices(), state.marketLayout);
    try {
      localStorage.setItem(MARKET_LAYOUT_KEY, JSON.stringify(state.marketLayout));
    } catch (error) {
      console.warn("副图布局保存失败", error);
    }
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

  const MARKET_CANDLE_STYLE = {
    upColor: "#ff6b7f", downColor: "#3ddc97", borderVisible: false,
    wickUpColor: "#ff6b7f", wickDownColor: "#3ddc97",
    priceFormat: { type: "price", precision: 2, minMove: 0.01 },
  };

  // 唯一横轴为标的实际交易日。停牌日不插入额外刻度，指标缺失时不补零。
  function marketTimeline(candles) {
    const rows = new Map();
    for (const raw of candles) {
      const time = toTime(raw.trade_date);
      const [open, high, low, close] = [raw.open, raw.high, raw.low, raw.close].map(num);
      if (!time || [open, high, low, close].includes(null)) continue;
      rows.set(time, { time, open, high, low, close, volume: num(raw.volume), amount: num(raw.amount) });
    }
    return [...rows.values()].sort((a, b) => a.time.localeCompare(b.time));
  }

  function onMarketDays(days, points) {
    const byDate = new Map(points.map((point) => [point.time, point]));
    return days.map((day) => byDate.get(day.time)).filter(Boolean);
  }

  function indicatorSeries(days, outputs) {
    return outputs.map((output, index) => {
      const histogram = output.type === "histogram" || output.type === "bar";
      const color = output.color || (histogram ? "#528bca" : OVERLAY_COLORS[index % OVERLAY_COLORS.length]);
      const points = output.points.map((p) => ({ time: toTime(p.trade_date), value: num(p.value) }))
        .filter((p) => p.value !== null);
      return {
        kind: histogram ? "HistogramSeries" : "LineSeries",
        label: output.label || output.id,
        options: histogram ? { color } : { color, lineWidth: 1.5, crosshairMarkerRadius: 2.5 },
        data: onMarketDays(days, points),
      };
    });
  }

  function marketVolumeSeries(days, id) {
    const data = days.filter((day) => day[id] !== null).map((day) => ({
      time: day.time, value: day[id],
      color: day.close >= day.open ? "rgba(255,107,127,0.62)" : "rgba(61,220,151,0.62)",
    }));
    return [{ kind: "HistogramSeries", label: "", options: { priceFormat: { type: "volume" } }, data }];
  }

  function marketAmvSeries(days, amv) {
    const bars = [];
    const averages = [];
    let prev = null;
    // 先按完整 0AMV 序列取前收，再投影到标的交易日，保留停牌前后的正确开值。
    for (const point of amv.points) {
      const time = toTime(point.trade_date);
      if (!time) continue;
      const value = num(point.value);
      if (value !== null) {
        const close = Number((value / 1e12).toFixed(6));
        const open = prev ?? close;
        bars.push({ time, open, high: Math.max(open, close), low: Math.min(open, close), close, pct: num(point.pct) });
        prev = close;
      }
      const ma = num(point.ma);
      if (ma !== null) averages.push({ time, value: Number((ma / 1e12).toFixed(6)) });
    }
    return [
      { kind: "CandlestickSeries", label: "", options: MARKET_CANDLE_STYLE, data: onMarketDays(days, bars) },
      { kind: "LineSeries", label: "MA" + (amv.ma || 10), options: { color: "#8a93a6", lineWidth: 1 },
        data: onMarketDays(days, averages) },
    ];
  }

  function paneSeries(view, id) {
    if (id === "volume" || id === "amount") return marketVolumeSeries(view.days, id);
    if (id === "amv") return view.amv || [];
    return indicatorSeries(view.days, view.indicators.get(id) || []);
  }

  function showMarketValues(view, index) {
    const day = view.days[index] || view.days[view.visibleEnd] || view.days.at(-1);
    for (const slot of view.slots) {
      if (!slot.lines.length) continue;
      const values = slot.lines.map(({ label, points }) => {
        const point = points.get(day.time);
        if (!point) return (label ? label + " " : "") + "—";
        if (slot.id === "volume" || slot.id === "amount") return fmtCompact(point.value);
        if (point.close != null) {
          const change = point.pct === null ? "" : ` · ${point.pct >= 0 ? "+" : ""}${point.pct.toFixed(2)}%`;
          return point.close.toFixed(2) + " 万亿" + change;
        }
        return `${label} ${fmtIndicator(point.value)}`;
      });
      slot.meta.textContent = [day.time, ...values].join("  ·  ");
    }
  }

  function drawMarketPane(view, slot, id) {
    for (const line of slot.lines) view.chart.removeSeries(line.handle);
    slot.lines = [];
    slot.id = id;
    slot.select.value = id;
    slot.select.title = id === "amv" ? "0AMV 日线，开为前收，收为当日值，无影线" : slot.select.selectedOptions[0].text;
    for (const spec of paneSeries(view, id)) {
      if (!spec.data.length) continue;
      const handle = slot.pane.addSeries(view.lib[spec.kind], {
        ...spec.options, priceLineVisible: false, lastValueVisible: false,
      });
      handle.setData(spec.data);
      slot.lines.push({ handle, label: spec.label, points: new Map(spec.data.map((p) => [p.time, p])) });
    }
    view.chart.priceScale("right", slot.pane.paneIndex()).applyOptions({
      autoScale: true, scaleMargins: { top: 0.26, bottom: 0.06 },
    });
    if (!slot.lines.length) {
      slot.meta.textContent = id === "amv" && !view.amv ? "正在加载 0AMV…" : "当前区间暂无数据";
    }
  }

  async function ensureMarketAmv(view) {
    if (view.amv || view.loadingAmv || !view.slots.some((slot) => slot.id === "amv")) return;
    view.loadingAmv = true;
    const date = (day) => day.time.replaceAll("-", "");
    try {
      const data = await api(`/amv/series?start=${date(view.days[0])}&end=${date(view.days.at(-1))}`);
      if (state.marketView !== view) return;
      view.amv = marketAmvSeries(view.days, data);
      for (const slot of view.slots) {
        if (slot.id === "amv") drawMarketPane(view, slot, slot.id);
      }
      showMarketValues(view, view.cursor);
    } catch (error) {
      for (const slot of view.slots) {
        if (slot.id === "amv") slot.meta.textContent = "0AMV 加载失败，请刷新行情";
      }
      console.warn("0AMV 序列加载失败", error);
    } finally {
      view.loadingAmv = false;
    }
  }

  function addMarketPane(view, index) {
    const pane = view.chart.addPane(true);
    pane.setStretchFactor(1);
    const toolbar = document.createElement("div");
    toolbar.className = "market-pane-toolbar";
    const select = document.createElement("select");
    select.setAttribute("aria-label", `副图 ${index + 1} 指标`);
    for (const [id, label] of marketPaneChoices()) select.add(new Option(label, id));
    const meta = document.createElement("span");
    toolbar.append(select, meta);
    $("market-pane-stack").append(toolbar);
    const slot = { pane, toolbar, select, meta, lines: [] };
    view.slots.push(slot);
    select.addEventListener("change", () => {
      state.marketLayout.slots[index] = select.value;
      saveMarketLayout();
      updateMarketPanes();
    });
    return slot;
  }

  function positionMarketTools(view) {
    const top = view.element.getBoundingClientRect().top;
    for (const slot of view.slots) {
      const row = slot.pane.getHTMLElement();
      if (!row) continue;
      view.observer.observe(row);
      slot.toolbar.style.top = Math.round(row.getBoundingClientRect().top - top + 5) + "px";
    }
  }

  function updateMarketPanes() {
    const view = state.marketView;
    if (!view) return;
    const { count, slots } = state.marketLayout;
    view.element.style.setProperty("--pane-count", count);
    while (view.slots.length > count) {
      const slot = view.slots.pop();
      const row = slot.pane.getHTMLElement();
      if (row) view.observer.unobserve(row);
      for (const line of slot.lines) view.chart.removeSeries(line.handle);
      view.chart.removePane(slot.pane.paneIndex());
      slot.toolbar.remove();
    }
    for (let i = 0; i < count; i++) {
      const slot = view.slots[i] || addMarketPane(view, i);
      if (slot.id !== slots[i]) drawMarketPane(view, slot, slots[i]);
    }
    showMarketValues(view, view.cursor);
    ensureMarketAmv(view);
    requestAnimationFrame(() => {
      if (state.marketView === view) positionMarketTools(view);
    });
  }

  function renderMarketCharts(candles, overlays, panes) {
    state.marketView?.observer.disconnect();
    state.marketView = null;
    $("market-pane-stack").replaceChildren();
    const element = $("market-price-chart");
    const days = marketTimeline(candles);
    if (!days.length) {
      element.style.setProperty("--pane-count", 0);
      emptyChart("marketPrice", element, "没有可绘制的 K 线");
      return;
    }

    // 同一图表的原生 pane 共用时间轴、十字线和右侧刻度栏宽度。
    element.style.setProperty("--pane-count", state.marketLayout.count);
    const defaults = baseChartOptions();
    const chart = mountChart("marketPrice", element, {
      // 切换量额等不同刻度宽度的副图时，维持用户缩放后的日期范围。
      timeScale: { ...defaults.timeScale, minBarSpacing: 0.04, lockVisibleTimeRangeOnResize: true },
      layout: { ...defaults.layout, panes: {
        ...defaults.layout.panes, enableResize: true,
      } },
    });
    if (!chart) return;
    const lib = chartLib();
    const price = chart.addSeries(lib.CandlestickSeries, MARKET_CANDLE_STYLE);
    price.setData(days);
    chart.panes()[0].setStretchFactor(2.1);
    const lines = indicatorSeries(days, (overlays || []).flatMap((item) => item.series));
    for (const line of lines) {
      if (!line.data.length) continue;
      chart.addSeries(lib[line.kind], {
        ...line.options, priceLineVisible: false, lastValueVisible: false,
      }).setData(line.data);
    }
    const view = {
      chart, lib, days, element, slots: [],
      indicators: new Map((panes || []).map((pane) => [pane.id, pane.series])),
      observer: new ResizeObserver(() => positionMarketTools(view)),
    };
    state.marketView = view;
    view.observer.observe(element);
    chart.subscribeCrosshairMove((event) => {
      if (event.logical === view.cursor) return;
      view.cursor = event.logical;
      showMarketValues(view, view.cursor);
    });
    chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (!range || state.marketView !== view) return;
      const start = Math.max(0, Math.ceil(range.from));
      const end = Math.min(days.length - 1, Math.floor(range.to));
      if (start > end) return;
      view.visibleEnd = end;
      showMarketValues(view, view.cursor);
      $("market-price-meta").textContent = `${days[start].time} ~ ${days[end].time} · ${fmtInt(end - start + 1)} 根 K 线`;
    });
    updateMarketPanes();
    chart.timeScale().fitContent();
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
      const value = definition.key === "win_rate"
        ? completedWinRateLabel(metrics)
        : formatMetricValue(definition, raw);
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

  function renderMissingMetrics(id, metrics) {
    const el = $(id);
    if (!el) return;
    const required = METRIC_DEFS.filter((definition) => definition.key !== "initial_value" && definition.key !== "final_value");
    const missing = required.filter((definition) => !isNum(metrics[definition.key])).map((definition) => definition.label);
    if (!missing.length) {
      el.hidden = true;
      el.textContent = "";
      return;
    }
    el.hidden = false;
    el.textContent = `这次回测未记录${missing.join("、")}，相应指标显示为 —。`;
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
    saveMarketLayout();
    renderPaneCount();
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
    if ($("custom-location").value === "pane") {
      toast("已添加，可在副图左上角的下拉框中选择");
    }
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
    const customs = (state.customIndicators || []).length;
    const set = (id, value) => {
      const node = $(id);
      if (node) node.textContent = String(value);
    };
    set("market-overlay-count", overlays);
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
    // 量额已随 K 线返回。技术指标随行情计算一次，切换副图时复用。
    return ["macd", "kdj"].map((id) => ({ id, params: {} }));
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
    state.marketView?.chart.timeScale().fitContent();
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
    $("market-pane-count").addEventListener("change", (event) => {
      state.marketLayout.count = Number(event.target.value);
      saveMarketLayout();
      updateMarketPanes();
    });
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
    const request = {
      asset,
      frequency: "daily",
      overlays: marketOverlayRequests(),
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
      renderMarket(data);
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
          if (requestId === state.marketRequestId) renderMarket(data);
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
          if (requestId !== state.marketRequestId) return;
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
    renderMarketCharts(candles, data.overlays, data.panes);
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
      emptyText: "未记录净值曲线",
    });
    applyEquityOverlay().catch(() => {});
    renderDrawdownChart("btDrawdown", $("bt-drawdown-chart"), curve, {
      metaEl: $("bt-dd-meta"),
      rangeEl: $("bt-dd-range"),
      emptyText: "未记录回撤曲线",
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
    renderMarketCharts(candles, [], []);
    state.marketLoadedOnce = true;
  }

  // ==========================================================================
  // 回测页（单标的 + 组合，统一入口 POST /backtest/run）
  // ==========================================================================

  const STRATEGY_KEY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/;
  const STRATEGY_SOURCE_LIMIT = 200000;

  function selectBacktestResultView(view = "overview") {
    const available = new Set(["overview", "analysis", "trades", "positions", "config"]);
    const selected = available.has(view) ? view : "overview";
    document.querySelectorAll("#bt-result [data-result-view]").forEach((button) => {
      const active = button.dataset.resultView === selected;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll("#bt-result [data-result-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.resultPanel !== selected;
    });
    if (selected === "overview" && typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => {
        for (const chart of [state.charts.btEquity, state.charts.btDrawdown]) {
          try { chart && chart.timeScale().fitContent(); } catch { /* chart may have been replaced */ }
        }
      });
    }
  }

  function showBacktestTab(name) {
    const names = new Set(["run", "history", "compare", "result"]);
    const selected = names.has(name) ? name : "run";
    const hasResult = Boolean($("bt-result") && !$("bt-result").hidden);
    if (selected === "result" && !hasResult) return false;
    const active = selected === "result" ? "bt-tab-result" : `bt-tab-${selected}`;
    document.querySelectorAll("#workspace-backtest [data-backtest-tab]").forEach((button) => {
      const isActive = button.id === active;
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-selected", String(isActive));
      if (button.dataset.backtestTab === "result") button.hidden = !hasResult;
    });
    document.querySelectorAll("#workspace-backtest [data-backtest-tab-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.backtestTabPanel !== selected;
    });
    const workspace = $("workspace-backtest");
    if (workspace && !workspace.hidden) {
      if (typeof workspace.scrollIntoView === "function") {
        const scrollToWorkspace = () => workspace.scrollIntoView({ behavior: "smooth", block: "start" });
        if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(scrollToWorkspace);
        else scrollToWorkspace();
      }
    }
    return true;
  }

  window.showBacktestTab = showBacktestTab;

  function bindBacktest() {
    $("backtest-form").addEventListener("submit", (event) => {
      event.preventDefault();
      showBacktestTab("run");
      runBacktest();
    });
    const workspaceTabs = $("workspace-backtest").querySelector(".bt-workspace-tabs");
    if (workspaceTabs) workspaceTabs.addEventListener("click", (event) => {
      const button = event.target.closest("[data-backtest-tab]");
      if (button) showBacktestTab(button.dataset.backtestTab);
    });
    const resultTabs = $("bt-result").querySelector(".bt-result-tabs");
    if (resultTabs) resultTabs.addEventListener("click", (event) => {
      const button = event.target.closest("[data-result-view]");
      if (button) selectBacktestResultView(button.dataset.resultView);
    });
    const reuseResult = $("bt-result-reuse");
    if (reuseResult) reuseResult.addEventListener("click", () => {
      try {
        rehydrateBacktestSnapshot(state.lastBacktestResult, shortId(state.lastBacktestResult && state.lastBacktestResult.backtest_id));
        showBacktestTab("run");
      } catch (error) {
        showError("bt-error", error, "复用本次配置失败");
        showBacktestTab("run");
      }
    });
    showBacktestTab("run");
    $("history-refresh").addEventListener("click", () => loadHistory({ force: true }));
    const taskStop = $("bt-task-stop");
    if (taskStop) taskStop.addEventListener("click", () => cancelBacktestTask().catch(() => {}));
    const taskRetry = $("bt-task-retry");
    if (taskRetry) taskRetry.addEventListener("click", () => retryUnconfirmedBacktestSubmission().catch(() => {}));
    const engineRefresh = $("bt-engine-refresh");
    if (engineRefresh) engineRefresh.addEventListener("click", () => refreshBacktestPreview({ force: true }).catch(() => {}));
    const engineLoadDefault = $("bt-engine-load-default");
    if (engineLoadDefault) engineLoadDefault.addEventListener("click", () => loadBacktestDefaultEnvironment().catch((error) => {
      const status = $("bt-engine-status");
      if (status) status.textContent = "读取统一默认失败：" + errorDetail(error);
    }));
    const engineHost = $("bt-engine-settings");
    if (engineHost) {
      engineHost.addEventListener("input", (event) => {
        scheduleBacktestPreview();
        try { saveBacktestEngineDraft(true, null, event.target); }
        catch (error) { const status = $("bt-engine-status"); if (status) status.textContent = `请检查执行设置：${errorDetail(error)}`; }
        updateBacktestEngineBrief();
      });
      engineHost.addEventListener("change", updateBacktestFeeScheduleVisibility);
      const addFeeRow = $("bt-fee-add-row");
      if (addFeeRow) addFeeRow.addEventListener("click", (event) => {
        addBacktestFeeScheduleRow();
        saveBacktestEngineDraft(true, null, event.target);
        scheduleBacktestPreview();
      });
      engineHost.addEventListener("click", (event) => {
        const remove = event.target.closest("[data-fee-remove]");
        if (!remove) return;
        const row = remove.closest("[data-fee-row]");
        if (row) row.remove();
        saveBacktestEngineDraft(true, null, event.target);
        scheduleBacktestPreview();
      });
    }
    const applyJson = $("bt-params-apply-json");
    if (applyJson) applyJson.addEventListener("click", () => {
      try { applyBacktestJsonParams(); hideError("bt-error"); }
      catch (error) { showError("bt-error", error, "参数 JSON 无法应用"); }
    });
    bindExperimentHistory();
    const initialStrategy = currentStrategy();
    if (initialStrategy && !state.backtestParamsActiveKey) {
      state.backtestParamsActiveKey = universeDraftKey(initialStrategy);
    }
    $("bt-strategy").addEventListener("change", () => {
      const previousKey = state.backtestParamsActiveKey || state.universeActiveKey;
      saveBacktestParamsDraft(previousKey);
      saveBacktestEngineDraft(false, previousKey);
      const assetInput = $("bt-asset");
      const previousUniverseKey = state.universeActiveKey;
      if (previousUniverseKey && assetInput && !assetInput.disabled && assetInput.dataset.universeSummary !== "1") {
        state.universeDrafts[previousUniverseKey] = assetInput.value;
      }
      const strategy = currentStrategy();
      state.universeActiveKey = universeDraftKey(strategy);
      activateBacktestParams(state.universeActiveKey);
      renderStrategyParams();
      updateStrategyDescription();
      activateBacktestEngineDraft();
      state.backtestPreviewHash = null;
      state.backtestPreviewPolicy = null;
      refreshBacktestPreview().catch(() => {});
    });
    const saveAs = $("bt-save-as");
    if (saveAs) saveAs.addEventListener("click", cloneStrategySource);
    const paramsHost = $("bt-params");
    if (paramsHost) {
      const changed = (event) => {
        // Replacing the controls may dispatch a final change for the previous strategy.
        const owner = event.target.closest("[data-owner]")?.dataset.owner;
        if (owner && owner !== currentStrategy()?.name) return;
        syncStageControls(paramsHost, currentStrategy());
        applyUniverseMode();
        scheduleBacktestPreview();
        try { saveBacktestParamsDraft(); syncAdvancedParamsJson(); hideError("bt-error"); }
        catch (error) { showError("bt-error", error, "参数无效"); }
      };
      paramsHost.addEventListener("input", changed);
    }
    const assetInput = $("bt-asset");
    if (assetInput) {
      assetInput.addEventListener("focus", () => {
        if (assetInput.dataset.universeSummary === "1" && !assetInput.disabled) assetInput.select();
      });
      assetInput.addEventListener("input", () => {
        if (assetInput.disabled) return;
        const strategy = currentStrategy();
        state.universeDrafts[universeDraftKey(strategy)] = assetInput.value;
        assetInput.dataset.universeRaw = assetInput.value;
        assetInput.dataset.universeSummary = "";
        scheduleBacktestPreview();
      });
    }
    for (const id of ["bt-start", "bt-end", "bt-initial-cash", "bt-adjust"]) {
      const input = $(id);
      if (!input) continue;
      input.addEventListener("input", scheduleBacktestPreview);
      // input 已覆盖文本和下拉框。失焦再监听 change 会在鼠标按下时禁用运行按钮。
    }
    $("history-body").addEventListener("click", (event) => {
      const annotation = event.target.closest("[data-history-star], [data-history-note]");
      if (annotation) {
        editHistoryAnnotation(annotation);
        return;
      }
      const stop = event.target.closest("[data-task-cancel]");
      if (stop) {
        event.preventDefault();
        event.stopPropagation();
        cancelBacktestTask(stop.dataset.taskCancel).catch(() => {});
        return;
      }
      const taskReuse = event.target.closest("[data-history-task-reuse]");
      if (taskReuse) {
        event.preventDefault();
        event.stopPropagation();
        reuseHistoryTask(taskReuse.dataset.historyTaskReuse);
        return;
      }
      const reuse = event.target.closest("[data-history-reuse]");
      if (reuse) {
        event.stopPropagation();
        reuseHistoryRecord(reuse.dataset.historyReuse);
        return;
      }
      if (event.target.closest(".history-compare-check")) return;
      const row = event.target.closest("tr[data-backtest-id]");
      if (row) openHistoryRecord(row.dataset.backtestId);
    });
    $("history-body").addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      if (event.target.closest("button, input")) return;
      if (event.target.closest("[data-task-cancel]")) {
        event.stopPropagation();
        return;
      }
      if (event.target.closest("[data-history-task-reuse]")) {
        event.stopPropagation();
        return;
      }
      if (event.target.closest("[data-history-reuse]")) {
        event.stopPropagation();
        return;
      }
      if (event.target.matches(".history-compare-check")) {
        event.stopPropagation();
        return;
      }
      const row = event.target.closest("tr[data-backtest-id]");
      if (!row) return;
      event.preventDefault();
      openHistoryRecord(row.dataset.backtestId);
    });
  }

  // parameters 是「参数名 → 标量」的扁平字典；也兼容 {name: {default, ...}} 写法。
  // ui.parameters 可以给某个参数指定下拉选项，例如 rebalance: none/daily。
  function strategyParamDefaultValue(raw) {
    return raw && typeof raw === "object" && !Array.isArray(raw) && Object.prototype.hasOwnProperty.call(raw, "default")
      ? raw.default : raw;
  }

  function strategyParamFields(parameters, ui, strategy, values) {
    const source = parameters && typeof parameters === "object" ? parameters : {};
    const metas = ui && ui.parameters && typeof ui.parameters === "object" ? ui.parameters : {};
    return Object.keys(source)
      .filter((key) => !GLOBAL_PARAM_KEYS.has(key))
      .filter((key) => !(metas[key] && metas[key].hidden))
      .map((key) => {
        const raw = values && Object.prototype.hasOwnProperty.call(values, key) ? values[key] : source[key];
        const spec = source[key] && typeof source[key] === "object" && !Array.isArray(source[key]) ? source[key] : { default: source[key] };
        const meta = metas[key] && typeof metas[key] === "object" ? metas[key] : {};
        const hasDraftValue = !!values && Object.prototype.hasOwnProperty.call(values, key);
        const sourceDefault = !hasDraftValue || raw === source[key];
        const value = raw === source[key] ? (spec.default !== undefined ? spec.default : raw) : raw;
        const defaultValue = strategyParamDefaultValue(source[key]);
        const label =
          (typeof meta.label === "string" && meta.label.trim()) ||
          (typeof spec.label === "string" && spec.label.trim()) ||
          PARAM_LABELS[key] ||
          key;
        const type = String(meta.type || (typeof defaultValue === "boolean" ? "boolean" : typeof defaultValue === "number" ? "number" : "text"));
        const numeric = ["number", "integer", "percent", "ratio_percent", "money_yi"].includes(type);
        const scale = Number(meta.scale) > 0 ? Number(meta.scale) : 1;
        let displayValue = value === null || value === undefined ? "" : value;
        if (meta.blank_value !== undefined && Number(value) === Number(meta.blank_value)) displayValue = "";
        else if (type === "weights") displayValue = strategyWeightValues(value, meta, sourceDefault);
        else if (numeric && Number.isFinite(Number(value))) displayValue = Number(value) * scale;
        let options = Array.isArray(meta.options)
          ? meta.options
              .filter((option) => option !== null && option !== undefined)
              .map((option) =>
                option && typeof option === "object"
                  ? {
                      value: String(option.value ?? ""),
                      label: String(option.label ?? option.value ?? ""),
                    }
                  : { value: String(option), label: String(option) },
              )
          : null;
        let optionValue = value === null || value === undefined ? "" : String(value);
        if (!options && (type === "boolean" || typeof defaultValue === "boolean")) {
          options = [
            { value: "true", label: "是" },
            { value: "false", label: "否" },
          ];
        }
        if (options && options.length && type !== "weights") {
          if (!options.some((option) => option.value === optionValue)) {
            options.push({ value: optionValue, label: optionValue || "（空）" });
          }
        } else if (!options || !options.length) {
          options = null;
        }
        return {
          key,
          label,
          showKey: !meta.label && label !== key,
          value: type === "weights" ? displayValue : numeric ? String(displayValue) : optionValue,
          type: options ? "select" : numeric ? "number" : type,
          paramType: type,
          group: String(meta.group || "基础参数"),
          unit: String(meta.unit || ""),
          description: String(meta.description || ""),
          scale,
          step: meta.step === undefined ? (type === "integer" ? "1" : "any") : String(meta.step),
          min: meta.min === undefined ? null : String(meta.min),
          max: meta.max === undefined ? null : String(meta.max),
          blankValue: meta.blank_value,
          options,
        };
      });
  }

  function strategyWeightValues(value, meta = {}, sourceDefault = true) {
    const options = Array.isArray(meta.options) ? meta.options : [];
    const keys = options.map((option) => String(option && typeof option === "object" ? option.value : option));
    const weights = Object.create(null);
    for (const key of keys) weights[key] = 0;
    if (value && typeof value === "object" && !Array.isArray(value)) {
      for (const key of keys) if (Number.isFinite(Number(value[key]))) weights[key] = Number(value[key]);
    } else {
      const raw = String(value ?? "").replace(/[，；;]/g, ",");
      for (const part of raw.split(",")) {
        const [key, amount] = part.split(":").map((item) => String(item || "").trim());
        if (key && keys.includes(key) && Number.isFinite(Number(amount))) weights[key] = Number(amount);
      }
    }
    const total = Object.values(weights).reduce((sum, item) => sum + item, 0);
    const scale = Number(meta.scale) > 0 ? Number(meta.scale) : 100;
    const sourceFractions = sourceDefault && total <= 1.000000001;
    for (const key of keys) weights[key] = Number((weights[key] * (sourceFractions ? scale : 1)).toFixed(6));
    return weights;
  }

  function normalizeStrategyList(data) {
    const payload = data && typeof data === "object" ? data : {};
    const rows = Array.isArray(payload.strategies) ? payload.strategies : [];
    return rows
      .filter((item) => item && typeof (item.key || item.name) === "string")
      .map((item) => ({
        name: String(item.key || item.name),
        label: String(item.label || item.display_name || item.key || item.name),
        description: typeof item.description === "string" ? item.description : "",
        params: item.default_params || item.parameters || item.params || {},
        requirements: item.requirements && typeof item.requirements === "object" ? item.requirements : {},
        ui: item.ui && typeof item.ui === "object" ? item.ui : {},
        source_bytes: Number(item.source_bytes) || 0,
        source_hash: String(item.source_hash || ""),
        editable: item.editable !== false,
      }));
  }

  async function loadStrategies() {
    if (state.strategiesLoadingPromise) return state.strategiesLoadingPromise;
    const pending = loadStrategiesCatalog();
    state.strategiesLoadingPromise = pending;
    try {
      return await pending;
    } finally {
      if (state.strategiesLoadingPromise === pending) state.strategiesLoadingPromise = null;
    }
  }

  async function loadStrategiesCatalog() {
    const badge = $("bt-strategy-source");
    const select = $("bt-strategy");
    const previous = select ? select.value : "";
    let online = false;
    let lastError = null;
    try {
      const data = await api("/strategies");
      state.strategies = normalizeStrategyList(data);
      online = true;
    } catch (error) {
      lastError = error;
      console.warn("策略列表接口失败", errorDetail(error));
      state.strategies = [];
    }
    state.strategiesLoaded = true;
    state.strategySource = online ? "online" : "unavailable";

    if (badge) {
      if (online) {
        badge.textContent = `${state.strategies.length} 个可编辑策略源`;
        badge.dataset.tone = "ok";
        badge.title = "";
      } else {
        badge.textContent = "策略源暂不可用";
        badge.dataset.tone = "bad";
        badge.title = lastError ? `列表接口不可用：${errorDetail(lastError)}` : "";
      }
    }

    if (select) {
      const selectedAtCompletion = select.value || previous;
      select.innerHTML = state.strategies.map((item) =>
        `<option value="${escapeHtml(item.name)}">${escapeHtml(item.label)}</option>`).join("");
      if (state.strategies.some((item) => item.name === selectedAtCompletion)) select.value = selectedAtCompletion;
      else if (state.strategies.some((item) => item.name === previous)) select.value = previous;
      else if (state.strategies.length) select.value = state.strategies[0].name;
      else select.value = "";
      state.universeActiveKey = universeDraftKey(currentStrategy());
      activateBacktestParams(state.universeActiveKey);
    }

    renderStrategyParams();
    updateStrategyDescription();
    renderStrategyList();
    if ($("bt-engine-settings") && !state.backtestPreviewHash) refreshBacktestPreview().catch(() => {});

    if (state.route === "strategies" && !state.selectedStrategy && state.strategies.length) {
      selectStrategy(state.strategies[0].name).catch(() => {});
    }
  }

  function currentStrategy() {
    const name = String($("bt-strategy").value || "");
    return state.strategies.find((item) => item.name === name) || null;
  }

  function activateBacktestParams(strategyKey) {
    const input = $("bt-params-json");
    const key = String(strategyKey || "__default");
    const drafts = state.backtestParamsDrafts || (state.backtestParamsDrafts = Object.create(null));
    const previousKey = state.backtestParamsActiveKey;
    if (input && previousKey && previousKey !== key) drafts[previousKey] = input.value;
    if (input && previousKey !== key) {
      if (!previousKey && input.value) drafts[key] = input.value;
      input.value = Object.prototype.hasOwnProperty.call(drafts, key) ? drafts[key] : "";
    }
    state.backtestParamsActiveKey = key;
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
    const strategy = state.strategies.find((item) => item.name === key);
    return strategy ? strategy.label : STRATEGY_LABELS[key] || key || "—";
  }

  function syncStrategyActions(strategy) {
    const save = $("bt-save-as");
    if (save) save.hidden = !strategy;
  }

  async function cloneStrategySource() {
    const strategy = currentStrategy();
    if (!strategy) return;
    const dialog = $("strategy-save-as-dialog");
    if (!dialog) return;
    $("strategy-save-as-key").value = "my_strategy_copy";
    $("strategy-save-as-label").value = `${strategy.label || strategy.name} 副本`;
    const error = $("strategy-save-as-error");
    if (error) {
      error.hidden = true;
      error.textContent = "";
    }
    dialog.showModal();
  }

  async function submitStrategyClone(event) {
    if (event && event.preventDefault) event.preventDefault();
    const strategy = currentStrategy();
    if (!strategy) return;
    const key = String($("strategy-save-as-key").value || "").trim();
    const label = String($("strategy-save-as-label").value || "").trim();
    const errorBox = $("strategy-save-as-error");
    const reportError = (message) => {
      if (errorBox) {
        errorBox.textContent = message;
        errorBox.hidden = false;
      }
    };
    if (!STRATEGY_KEY_PATTERN.test(key) || key === "." || key === "..") {
      reportError("策略 key 格式不正确；需以字母或数字开头，可含 . _ -，最多 80 字。");
      return;
    }
    if (state.strategies.some((item) => item.name === key)) {
      reportError(`策略 KEY ${key} 已存在，请换一个新 KEY。`);
      return;
    }
    if (!label) {
      reportError("策略名称不能为空。");
      return;
    }

    await withButton($("strategy-save-as-submit"), "另存中…", async () => {
      try {
        // Capture exactly the effective UI and JSON override values before any catalog refresh.
        const params = collectParams();
        const data = await api(`/strategies/${encodeURIComponent(strategy.name)}`);
        const source = String(data && data.source || "");
        if (!source.trim()) throw new Error("策略源码为空，无法另存。");
        const validated = await api("/strategies/validate", {
          method: "POST",
          body: { source, key, label, params },
          timeout: 60000,
        });
        if (!(validated && (validated.valid === true || validated.ok === true))) {
          const errors = Array.isArray(validated && validated.errors) ? validated.errors.join("；") : "源码校验未通过";
          throw new Error(errors);
        }
        if (typeof validated.source !== "string") throw new Error("校验响应没有规范化源码。");
        const created = await api("/strategies", {
          method: "POST",
          body: { key, source: validated.source },
          timeout: 60000,
        });
        const createdKey = created && created.strategy && created.strategy.key || key;
        $("strategy-save-as-dialog").close();
        delete state.backtestParamsDrafts[createdKey];
        delete state.universeDrafts[createdKey];
        if (errorBox) {
          errorBox.hidden = true;
          errorBox.textContent = "";
        }
        await loadStrategies();
        const select = $("bt-strategy");
        if (select && state.strategies.some((item) => item.name === createdKey)) {
          select.value = createdKey;
          select.dispatchEvent(new Event("change", { bubbles: true }));
        }
        toast(`已另存策略源码 ${createdKey}`, "ok");
      } catch (error) {
        reportError(errorDetail(error));
      }
    });
  }

  function bindStrategyCloneDialog() {
    const form = $("strategy-save-as-form");
    const dialog = $("strategy-save-as-dialog");
    if (!form || !dialog || form.dataset.cloneBound === "1") return;
    form.dataset.cloneBound = "1";
    form.addEventListener("submit", submitStrategyClone);
    const cancel = $("strategy-save-as-cancel");
    if (cancel) cancel.addEventListener("click", () => dialog.close());
  }

  function syncStageControls(host, strategy) {
    const rules = strategy?.ui?.visible_when;
    if (!rules || !host) return;
    const values = new Map(Array.from(host.querySelectorAll("[data-param]"), node => [node.dataset.param, node.value]));
    for (const field of host.querySelectorAll("[data-field]")) {
      const rule = rules[field.dataset.field];
      field.hidden = !!rule && !Object.entries(rule).every(([key, choices]) => choices.includes(values.get(key)));
    }
    for (const group of host.querySelectorAll(".param-group")) {
      const count = group.querySelectorAll("[data-field]:not([hidden])").length;
      group.querySelector(".param-count").textContent = count + " 项";
    }
  }

  function renderStrategyParams() {
    const host = $("bt-params");
    if (!host) return;
    const strategy = currentStrategy();
    syncStrategyActions(strategy);
    const values = strategy && state.backtestParamValuesDrafts && state.backtestParamValuesDrafts[strategy.name];
    const fields = strategy ? strategyParamFields(strategy.params, strategy.ui, strategy, values) : [];
    if (!fields.length) {
      host.innerHTML = '<p class="inline-hint">该策略没有声明参数，将使用默认值。</p>';
      applyUniverseMode();
      return;
    }
    const groups = new Map();
    const remaining = new Map(fields.map(field => [field.key, field]));
    const stages = Array.isArray(strategy.ui?.stages) ? strategy.ui.stages : [];
    for (const stage of stages) {
      const ordered = [];
      for (const key of stage.params) {
        if (remaining.has(key)) ordered.push(remaining.get(key));
        remaining.delete(key);
      }
      if (ordered.length) groups.set(stage.label, ordered);
    }
    for (const field of remaining.values()) {
      if (!groups.has(field.group)) groups.set(field.group, []);
      groups.get(field.group).push(field);
    }
    host.innerHTML = Array.from(groups, ([group, groupFields], idx) => `
      <details class="param-group" open>
        <summary>${stages.length ? `<b class="stage-num">${String(idx + 1).padStart(2, "0")}</b>` : ""}${escapeHtml(group)} <span class="param-count">${groupFields.length} 项</span></summary>
        <div class="param-group-grid">${groupFields.map((field) => {
          let control;
          if (field.paramType === "weights") {
            control = `<div class="param-weight-list">${field.options.map((option) => {
              const weightKey = option.value;
              const weightValue = field.value && field.value[weightKey] !== undefined ? field.value[weightKey] : 0;
              return `<label class="param-weight-field"><span>${escapeHtml(option.label)}</span><span class="param-input-unit"><input data-param="${escapeHtml(field.key)}" data-param-type="weights" data-weight-key="${escapeHtml(weightKey)}" type="number" min="0" max="100" step="0.1" value="${escapeHtml(String(weightValue))}" inputmode="decimal"><em>%</em></span></label>`;
            }).join("")}</div>`;
          } else if (field.options) {
            control = `<select data-param="${escapeHtml(field.key)}" data-param-type="${escapeHtml(field.paramType)}">${field.options
              .map((option) => `<option value="${escapeHtml(option.value)}"${option.value === field.value ? " selected" : ""}>${escapeHtml(option.label)}</option>`)
              .join("")}</select>`;
          } else {
            const min = field.min === null ? "" : ` min="${escapeHtml(field.min)}"`;
            const max = field.max === null ? "" : ` max="${escapeHtml(field.max)}"`;
            control = `<span class="param-input-unit"><input data-param="${escapeHtml(field.key)}" data-param-type="${escapeHtml(field.paramType)}" data-param-scale="${field.scale}" type="${field.type}" step="${escapeHtml(field.step)}"${min}${max} value="${escapeHtml(String(field.value))}" spellcheck="false" autocomplete="off"${field.type === "number" ? ' inputmode="decimal"' : ""}>${field.unit ? `<em>${escapeHtml(field.unit)}</em>` : ""}</span>`;
          }
          return `<label class="field param-field" data-owner="${escapeHtml(strategy.name)}" data-field="${escapeHtml(field.key)}">
            <span>${escapeHtml(field.label)}${field.showKey ? ` <span class="param-key">（${escapeHtml(field.key)}）</span>` : ""}</span>
            ${control}
            ${field.description ? `<small class="param-description">${escapeHtml(field.description)}</small>` : ""}
          </label>`;
        }).join("")}</div>
      </details>`).join("");
    syncStageControls(host, strategy);
    applyUniverseMode();
  }

  // Universe behavior comes from the same DecisionStrategy.requirements() declaration as the API.
  function strategyUniverseConfig(strategy) {
    const requirements = strategy && strategy.requirements || {};
    const assets = Array.isArray(requirements.assets)
      ? requirements.assets.filter((asset) => typeof asset === "string" && asset.trim())
      : [];
    if (assets.length) {
      return {
        mode: "fixed", assets,
        hint: `使用源码固定的 ${assets.length} 个标的；回测范围仍会保留完整代码。`,
      };
    }
    if (requirements.universe === "all_a") {
      return {
        mode: "input",
        required: false,
        placeholder: "留空使用本地全 A；输入代码可限定回测子集",
        hint: "留空时使用源码声明的本地全 A；输入代码会只回测该子集。",
      };
    }
    return {
      mode: "input",
      required: true,
      placeholder: "输入代码，可用逗号分隔多个",
      hint: "当前源码声明需要显式标的。",
    };
  }

  function universeDraftKey(strategy) {
    return strategy && strategy.name ? strategy.name : "__default";
  }

  function universeDefault(config) {
    return typeof config.default === "string"
      ? config.default
      : "";
  }

  function applyUniverseMode() {
    const input = $("bt-asset");
    if (!input) return;
    const label = $("bt-universe-label");
    const hint = $("bt-asset-hint");
    const strategy = currentStrategy();
    const config = strategyUniverseConfig(strategy);
    const key = universeDraftKey(strategy);
    input.disabled = config.mode === "fixed";
    input.required = config.mode !== "fixed" && config.required !== false;
    input.placeholder = config.mode === "fixed" ? "源码固定范围" : config.placeholder;
    const hasDraft = Object.prototype.hasOwnProperty.call(state.universeDrafts, key);
    const raw = hasDraft ? state.universeDrafts[key] : universeDefault(config);
    const rawText = Array.isArray(raw) ? raw.join(",") : String(raw || "");
    input.dataset.universeRaw = config.mode === "fixed" && !rawText ? config.assets.join(",") : rawText;
    input.dataset.universeSummary = "";
    if (config.mode === "fixed") {
      input.value = `固定组合 · ${config.assets.length} 个标的`;
      input.dataset.universeSummary = "1";
    } else if (rawText.length > 180) {
      const count = rawText.split(",").filter(Boolean).length;
      input.value = `已指定 ${count} 只 · 聚焦后调整`;
      input.dataset.universeSummary = "1";
    } else {
      input.value = rawText;
    }
    if (label) label.textContent = config.mode === "fixed" ? "固定范围" : "标的范围";
    if (hint) {
      const summaryHint = input.dataset.universeSummary === "1" && config.mode !== "fixed"
        ? "已保留历史完整标的；聚焦输入框后可调整，清空后按策略默认范围运行。"
        : config.hint;
      hint.textContent = summaryHint || "";
      hint.hidden = !summaryHint;
    }
  }

  function backtestUniverse(strategy, typedValue) {
    const config = strategyUniverseConfig(strategy);
    const key = universeDraftKey(strategy);
    const draft = state.universeDrafts && state.universeDrafts[key];
    if (config.mode === "fixed") {
      const raw = draft === undefined || draft === null || draft === "" ? config.assets : draft;
      return parseUniverse(Array.isArray(raw) ? raw.join(",") : raw);
    }
    if (draft !== undefined && draft !== null && typedValue && /^已指定 \d+ 只/.test(typedValue)) {
      return parseUniverse(Array.isArray(draft) ? draft.join(",") : draft);
    }
    return parseUniverse(typedValue);
  }

  function compatibleStrategyParams(params, strategy) {
    const result = { ...params };
    const declared = (strategy && strategy.params) || {};
    // 旧历史中的服务器数据路径已由引擎统一管理，不再作为策略参数复用。
    for (const key of ["amv_path", "calendar_path"]) {
      if (!Object.prototype.hasOwnProperty.call(declared, key)) delete result[key];
    }
    return result;
  }

  function saveBacktestParamsDraft(strategyKey) {
    const key = String(strategyKey || state.backtestParamsActiveKey || currentStrategy() && currentStrategy().name || "");
    const strategy = state.strategies.find((item) => item.name === key) || currentStrategy();
    if (!strategy) return;
    const values = collectParams(strategy);
    state.backtestParamValuesDrafts = state.backtestParamValuesDrafts || Object.create(null);
    state.backtestParamValuesDrafts[key] = values;
    state.backtestParamsDrafts[key] = JSON.stringify(values, null, 2);
  }

  function syncAdvancedParamsJson() {
    const input = $("bt-params-json");
    if (!input) return;
    const params = collectParams();
    input.value = JSON.stringify(params, null, 2);
  }

  function applyBacktestJsonParams() {
    const strategy = currentStrategy();
    if (!strategy) throw new Error("请选择策略后再应用参数。");
    const input = $("bt-params-json");
    const extra = readJsonParams(input ? input.value : "") || {};
    const params = Object.assign({}, collectParams(), extra);
    const host = $("bt-params");
    if (host) {
      for (const [key, value] of Object.entries(params)) setStrategyParamControlValue(key, value, strategy);
    }
    syncStageControls(host, strategy);
    const visible = new Set(Array.from(host ? host.querySelectorAll("input[data-param], select[data-param]") : []).map((control) => control.dataset.param));
    const remainder = Object.fromEntries(Object.entries(params).filter(([key]) => !visible.has(key)));
    if (input) input.value = JSON.stringify(remainder, null, 2);
    saveBacktestParamsDraft(strategy.name);
    scheduleBacktestPreview();
  }

  function setStrategyParamControlValue(key, value, strategy = currentStrategy()) {
    const host = $("bt-params");
    if (!host) return;
    const controls = Array.from(host.querySelectorAll("input[data-param], select[data-param]")).filter((control) => control.dataset.param === key);
    if (!controls.length) return;
    const field = strategyParamFields(strategy && strategy.params, strategy && strategy.ui, strategy)
      .find((item) => item.key === key);
    if (field && field.paramType === "weights") {
      const display = strategyWeightValues(value, (strategy.ui && strategy.ui.parameters || {})[key] || {}, true);
      for (const control of controls) {
        if (control.dataset.weightKey) control.value = String(display[control.dataset.weightKey] ?? 0);
      }
      return;
    }
    if (field && field.options && !field.options.some((option) => option.value === String(value))) {
      throw new Error(`参数 ${key} 的选项无效：${value}`);
    }
    const raw = value === null || value === undefined ? "" : String(value);
    for (const control of controls) {
      if (field && field.blankValue !== undefined && Number(value) === Number(field.blankValue)) control.value = "";
      else if (field && field.scale !== 1 && Number.isFinite(Number(value))) control.value = String(Number(value) * field.scale);
      else control.value = raw;
    }
  }

  function collectParams(strategyOverride) {
    const host = $("bt-params");
    const params = Object.create(null);
    const visibleParamKeys = new Set();
    const strategy = strategyOverride || currentStrategy();
    const uiParams = strategy && strategy.ui && strategy.ui.parameters || {};
    const weightValues = Object.create(null);
    if (host) {
      for (const control of host.querySelectorAll("input[data-param], select[data-param]")) {
        const key = control.dataset.param;
        visibleParamKeys.add(key);
        const raw = String(control.value ?? "").trim();
        const meta = uiParams[key] && typeof uiParams[key] === "object" ? uiParams[key] : {};
        const type = String(control.dataset.paramType || meta.type || "");
        if (type === "weights" && control.dataset.weightKey) {
          const amount = raw === "" ? 0 : Number(raw);
          if (!Number.isFinite(amount) || amount < 0) throw new Error(`参数 ${key} 中的权重必须是非负数字，收到：${raw}`);
          (weightValues[key] || (weightValues[key] = Object.create(null)))[control.dataset.weightKey] = amount;
          continue;
        }
        if (!raw) {
          if (meta.allow_empty) params[key] = "";
          continue;
        }
        const rawOriginal = strategy && strategy.params ? strategy.params[key] : undefined;
        const original = strategyParamDefaultValue(rawOriginal);
        if (meta.blank_value !== undefined && Number(raw) === Number(meta.blank_value)) continue;
        if (type === "boolean" || typeof original === "boolean") {
          params[key] = raw === "true";
        } else if (["number", "integer", "percent", "ratio_percent", "money_yi"].includes(type) || typeof original === "number") {
          const entered = Number(raw);
          const scale = Number(meta.scale) > 0 ? Number(meta.scale) : 1;
          const value = entered / scale;
          if (!Number.isFinite(value)) throw new Error(`参数 ${key} 必须是数字，收到：${raw}`);
          if (type === "integer" && !Number.isInteger(value)) throw new Error(`参数 ${key} 必须是整数，收到：${raw}`);
          if (meta.min !== undefined && entered < Number(meta.min)) throw new Error(`参数 ${key} 不能小于 ${meta.min}`);
          if (meta.max !== undefined && entered > Number(meta.max)) throw new Error(`参数 ${key} 不能大于 ${meta.max}`);
          params[key] = value;
        } else {
          params[key] = raw;
        }
      }
    }
    for (const [key, values] of Object.entries(weightValues)) {
      const meta = uiParams[key] || {};
      const options = Array.isArray(meta.options) ? meta.options : [];
      params[key] = options.map((option) => {
        const weightKey = String(option && typeof option === "object" ? option.value : option);
        const value = Number(values[weightKey] || 0);
        return `${weightKey}:${value}`;
      }).join(",");
    }
    const extra = readJsonParams($("bt-params-json").value);
    if (extra) {
      for (const [key, value] of Object.entries(extra)) {
        if (!Object.prototype.hasOwnProperty.call(params, key) && !visibleParamKeys.has(key)) params[key] = value;
      }
    }
    // 全局字段只认表单，避免高级 JSON 又塞一份 initial_cash 进来
    for (const key of GLOBAL_PARAM_KEYS) delete params[key];
    return compatibleStrategyParams(params, strategy);
  }

  function updateStrategyDescription() {
    const el = $("bt-strategy-desc");
    if (!el) return;
    const strategy = currentStrategy();
    if (!strategy) {
      el.textContent = "暂无可用策略";
      return;
    }
    const fields = Object.keys(strategy.params || {}).length;
    const scope = strategyScopeSummary(strategy);
    el.textContent = [strategy.description || strategy.label, scope, `${fields} 个参数`].filter(Boolean).join(" · ");
  }

  function strategyScopeSummary(strategy) {
    const requirements = strategy && strategy.requirements || {};
    const assets = Array.isArray(requirements.assets) ? requirements.assets.filter(Boolean) : [];
    if (assets.length) return "组合范围由策略确定";
    if (requirements.universe === "all_a") return "全 A · 可选自选范围";
    return "需指定标的";
  }

  function parseUniverse(raw) {
    if (!String(raw || "").trim()) return [];
    return parseAssetList(raw).map((asset) => `${asset.asset_type}:${asset.code}`);
  }

  // 由回测页统一组装三块配置。
  function backtestGlobalBody(form) {
    const body = {};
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

  function backtestBody(strategyRef, form) {
    const strategy = strategyRef && state.strategies && state.strategies.find((item) => item.name === strategyRef.name);
    return Object.assign(
      { strategy: strategyRef, universe: backtestUniverse(strategy, form.universe) },
      backtestGlobalBody(form),
    );
  }

  function normalizeEngineEnvironment(value) {
    const source = value && typeof value === "object" ? value : {};
    const rawCost = source.cost && typeof source.cost === "object" ? source.cost : {};
    const number = (name, candidate) => {
      if (typeof candidate !== "number" || !Number.isFinite(candidate) || candidate < 0) {
        throw new Error(`${name} 必须是非负有限数`);
      }
      return candidate;
    };
    const cost = {
      commission_bps: number("基础佣金", rawCost.commission_bps),
      fixed_fee: number("固定费用", rawCost.fixed_fee),
      min_commission: number("最低佣金", rawCost.min_commission),
      stamp_duty_bps: number("印花税", rawCost.stamp_duty_bps),
      slippage_bps: number("价格滑点", rawCost.slippage_bps),
      lot_size: number("整手数量", rawCost.lot_size),
      allow_fractional: rawCost.allow_fractional,
    };
    if (!Number.isInteger(cost.lot_size) || cost.lot_size < 1) throw new Error("整手数量必须是正整数");
    if (typeof cost.allow_fractional !== "boolean") throw new Error("碎股设置必须是布尔值");
    if (cost.slippage_bps !== 0) throw new Error("当前成交模型只支持零价格滑点");
    const modelId = source.model_id;
    const modelVersion = source.model_version;
    if (modelId !== "daily_ohlc_exact" || modelVersion !== 1) throw new Error("当前只支持 daily_ohlc_exact v1 成交模型");
    const feeSchedule = Array.isArray(source.fee_schedule) ? source.fee_schedule.map((entry, index) => {
      const row = entry && typeof entry === "object" ? entry : {};
      const effectiveDate = String(row.effective_date || "");
      if (!/^\d{8}$/.test(effectiveDate)) throw new Error(`费率行 ${index + 1} 的生效日期必须是 YYYYMMDD`);
      return {
        effective_date: effectiveDate,
        buy_bps: number(`费率行 ${index + 1} 买入费率`, row.buy_bps),
        sell_bps: number(`费率行 ${index + 1} 卖出费率`, row.sell_bps),
      };
    }) : null;
    if (!feeSchedule) throw new Error("费率表格式无效");
    const choices = {
      insufficient_cash: ["resize", "reject"],
      settlement: ["T0", "T1"],
      missing_bar: ["wait", "reject"],
      zero_volume: ["block", "ignore"],
      missing_volume: ["allow", "block"],
      terminal: ["mark", "liquidate"],
    };
    const environment = {
      cost, fee_schedule: feeSchedule, model_id: modelId, model_version: modelVersion,
    };
    for (const [key, values] of Object.entries(choices)) {
      if (!values.includes(source[key])) throw new Error(`${key} 设置无效`);
      environment[key] = source[key];
    }
    return environment;
  }

  function serializeEngineEnvironment(environment) {
    const value = normalizeEngineEnvironment(environment);
    return {
      cost: {
        commission_bps: value.cost.commission_bps,
        fixed_fee: value.cost.fixed_fee,
        min_commission: value.cost.min_commission,
        stamp_duty_bps: value.cost.stamp_duty_bps,
        slippage_bps: value.cost.slippage_bps,
        lot_size: value.cost.lot_size,
        allow_fractional: value.cost.allow_fractional,
      },
      fee_schedule: value.fee_schedule.map((entry) => ({ ...entry })),
      model_id: value.model_id,
      model_version: value.model_version,
      insufficient_cash: value.insufficient_cash,
      settlement: value.settlement,
      missing_bar: value.missing_bar,
      zero_volume: value.zero_volume,
      missing_volume: value.missing_volume,
      terminal: value.terminal,
    };
  }

  function engineEnvironmentFromPolicy(policy) {
    const source = policy && typeof policy === "object" ? policy : {};
    const rawCost = source.cost && typeof source.cost === "object" ? source.cost : {};
    const cost = { ...rawCost };
    // Canonical schema-v2 records written before fixed_fee existed mean zero.
    if (!Object.prototype.hasOwnProperty.call(cost, "fixed_fee")) cost.fixed_fee = 0;
    return normalizeEngineEnvironment({
      cost,
      fee_schedule: source.fee_schedule,
      model_id: source.model_id,
      model_version: source.model_version,
      insufficient_cash: source.insufficient_cash,
      settlement: source.settlement,
      missing_bar: source.missing_bar,
      zero_volume: source.zero_volume,
      missing_volume: source.missing_volume,
      terminal: source.terminal,
    });
  }

  function engineOverridesFromPolicy(policy) {
    const environment = engineEnvironmentFromPolicy(policy);
    const { model_id, model_version, ...overrides } = environment;
    const { slippage_bps, ...cost } = overrides.cost;
    return { ...overrides, cost };
  }

  function readEngineEnvironmentForm(prefix, baseline) {
    const source = normalizeEngineEnvironment(baseline);
    const input = (name) => $(`${prefix}-${name}`);
    const number = (name, fallback) => {
      const node = input(name);
      const raw = String(node && node.value !== undefined ? node.value : "").trim();
      if (!raw) throw new Error(`${name} 不能为空`);
      const value = Number(raw);
      if (!Number.isFinite(value)) throw new Error(`${name} 必须是数字`);
      return value;
    };
    const mode = input("fee-mode");
    const rows = input("fee-schedule-rows");
    const schedule = mode && mode.value === "schedule" && rows
      ? Array.from(rows.querySelectorAll("[data-fee-row]")).map((row) => ({
        effective_date: String(row.querySelector("[data-fee-date]")?.value || "").trim(),
        buy_bps: Number(row.querySelector("[data-fee-buy]")?.value || 0),
        sell_bps: Number(row.querySelector("[data-fee-sell]")?.value || 0),
      }))
      : [];
    const fractional = input("allow-fractional");
    const environment = {
      ...source,
      cost: {
        ...source.cost,
        commission_bps: number("commission-bps", source.cost.commission_bps),
        fixed_fee: number("fixed-fee", source.cost.fixed_fee),
        min_commission: number("min-commission", source.cost.min_commission),
        stamp_duty_bps: number("stamp-duty-bps", source.cost.stamp_duty_bps),
        lot_size: number("lot-size", source.cost.lot_size),
        allow_fractional: Boolean(fractional && fractional.checked),
      },
      fee_schedule: schedule,
    };
    for (const key of ["insufficient_cash", "settlement", "missing_bar", "zero_volume", "missing_volume", "terminal"]) {
      const node = input(key.replaceAll("_", "-"));
      if (node && node.value) environment[key] = String(node.value);
    }
    return normalizeEngineEnvironment(environment);
  }

  function engineOverridesForTouchedFields(overrides, touched) {
    const source = overrides && typeof overrides === "object" ? overrides : {};
    const keys = new Set(Array.isArray(touched) ? touched : Object.keys(touched || {}).filter((key) => touched[key]));
    const all = keys.has("*");
    const result = {};
    const cost = {};
    for (const key of ["commission_bps", "fixed_fee", "min_commission", "stamp_duty_bps", "lot_size", "allow_fractional"]) {
      if (all || keys.has("cost") || keys.has(`cost.${key}`)) {
        if (source.cost && Object.prototype.hasOwnProperty.call(source.cost, key)) cost[key] = source.cost[key];
      }
    }
    if (Object.keys(cost).length) result.cost = cost;
    if (all || keys.has("fee_schedule")) result.fee_schedule = Array.isArray(source.fee_schedule) ? source.fee_schedule : [];
    for (const key of ["insufficient_cash", "settlement", "missing_bar", "zero_volume", "missing_volume", "terminal"]) {
      if ((all || keys.has(key)) && Object.prototype.hasOwnProperty.call(source, key)) result[key] = source[key];
    }
    return result;
  }

  function mergeEngineOverrides(base, draft, touched) {
    const original = base && typeof base === "object" ? base : {};
    const merged = Object.assign({}, original, { cost: Object.assign({}, original.cost || {}) });
    const partial = engineOverridesForTouchedFields(draft, touched);
    if (partial.cost) Object.assign(merged.cost, partial.cost);
    if (Object.prototype.hasOwnProperty.call(partial, "fee_schedule")) merged.fee_schedule = partial.fee_schedule;
    for (const key of ["insufficient_cash", "settlement", "missing_bar", "zero_volume", "missing_volume", "terminal"]) {
      if (Object.prototype.hasOwnProperty.call(partial, key)) merged[key] = partial[key];
    }
    return merged;
  }

  function engineOverrideFieldFromTarget(target) {
    if (!target) return "*";
    if (target.id === "bt-fee-mode" || target.id === "bt-fee-add-row" || target.closest && target.closest("[data-fee-row]")) return "fee_schedule";
    const fields = {
      "bt-commission-bps": "cost.commission_bps", "bt-fixed-fee": "cost.fixed_fee", "bt-min-commission": "cost.min_commission",
      "bt-stamp-duty-bps": "cost.stamp_duty_bps", "bt-lot-size": "cost.lot_size",
      "bt-allow-fractional": "cost.allow_fractional", "bt-insufficient-cash": "insufficient_cash",
      "bt-settlement": "settlement", "bt-missing-bar": "missing_bar", "bt-zero-volume": "zero_volume",
      "bt-missing-volume": "missing_volume", "bt-terminal": "terminal",
    };
    return fields[target.id] || "*";
  }

  function engineOverridesFromForm() {
    if (!state.backtestEnvironmentCurrent) throw new Error("请先加载完整的引擎环境。");
    return engineOverridesFromPolicy(readEngineEnvironmentForm("bt", state.backtestEnvironmentCurrent));
  }
  function setBacktestEngineForm(overrides, explicitFeeMode, prefix = "bt") {
    const value = overrides && typeof overrides === "object" ? overrides : {};
    const cost = value.cost && typeof value.cost === "object" ? value.cost : {};
    for (const [id, key] of [
      ["commission-bps", "commission_bps"], ["fixed-fee", "fixed_fee"], ["min-commission", "min_commission"],
      ["stamp-duty-bps", "stamp_duty_bps"], ["lot-size", "lot_size"],
    ]) {
      const input = $(prefix + "-" + id);
      if (input && Object.prototype.hasOwnProperty.call(cost, key)) input.value = String(cost[key]);
    }
    const fractional = $(prefix + "-allow-fractional");
    if (fractional && Object.prototype.hasOwnProperty.call(cost, "allow_fractional")) fractional.checked = cost.allow_fractional === true;
    for (const [id, key] of [
      ["insufficient-cash", "insufficient_cash"], ["settlement", "settlement"], ["missing-bar", "missing_bar"],
      ["zero-volume", "zero_volume"], ["missing-volume", "missing_volume"], ["terminal", "terminal"],
    ]) {
      const input = $(prefix + "-" + id);
      if (input && value[key] !== undefined) input.value = String(value[key]);
    }
    const schedule = Array.isArray(value.fee_schedule) ? value.fee_schedule : [];
    const mode = $(prefix + "-fee-mode");
    if (mode) mode.value = explicitFeeMode === "schedule" || explicitFeeMode === "basic"
      ? explicitFeeMode : schedule.length ? "schedule" : "basic";
    const rows = $(prefix + "-fee-schedule-rows");
    if (rows) {
      renderBacktestFeeScheduleRows(rows, schedule);
    }
    updateBacktestFeeScheduleVisibility(prefix);
    if (prefix === "bt") updateBacktestEngineBrief(overrides);
  }

  function backtestFeeScheduleRowHtml(entry = {}) {
    const date = escapeHtml(String(entry.effective_date || ""));
    const buy = escapeHtml(String(entry.buy_bps ?? ""));
    const sell = escapeHtml(String(entry.sell_bps ?? ""));
    return `<tr data-fee-row><td><input data-fee-date inputmode="numeric" pattern="\\d{8}" maxlength="8" value="${date}" aria-label="生效日期"></td><td><input data-fee-buy type="number" min="0" step="any" value="${buy}" aria-label="买入费率，万分之"></td><td><input data-fee-sell type="number" min="0" step="any" value="${sell}" aria-label="卖出费率，万分之"></td><td><button class="btn btn-ghost btn-sm" type="button" data-fee-remove aria-label="删除费率行">删除</button></td></tr>`;
  }

  function renderBacktestFeeScheduleRows(rowsHost, schedule) {
    const entries = Array.isArray(schedule) ? schedule : [];
    const currentRows = Array.from(rowsHost.querySelectorAll("[data-fee-row]"));
    if (currentRows.length === entries.length) {
      let compatible = true;
      const assign = (input, value, numeric) => {
        if (!input) { compatible = false; return; }
        const current = String(input.value ?? "");
        const next = String(value ?? "");
        const same = numeric
          ? current === next || (current !== "" && next !== "" && Number(current) === Number(next))
          : current === next;
        if (!same) input.value = next;
      };
      entries.forEach((entry, index) => {
        const row = currentRows[index];
        assign(row.querySelector("[data-fee-date]"), entry.effective_date, false);
        assign(row.querySelector("[data-fee-buy]"), entry.buy_bps, true);
        assign(row.querySelector("[data-fee-sell]"), entry.sell_bps, true);
      });
      if (compatible) return;
    }
    rowsHost.innerHTML = entries.map((entry) => backtestFeeScheduleRowHtml(entry)).join("");
  }

  function addBacktestFeeScheduleRow(entry = {}, prefix = "bt") {
    const rows = $(prefix + "-fee-schedule-rows");
    if (!rows) return;
    rows.insertAdjacentHTML("beforeend", backtestFeeScheduleRowHtml(entry));
    const mode = $(prefix + "-fee-mode");
    if (mode) mode.value = "schedule";
    updateBacktestFeeScheduleVisibility(prefix);
  }

  function updateBacktestFeeScheduleVisibility(prefix = "bt") {
    const rows = $(prefix + "-fee-schedule-wrap");
    if (rows) rows.hidden = !($(prefix + "-fee-mode") && $(prefix + "-fee-mode").value === "schedule");
  }

  function clearEngineEnvironmentForm(prefix = "bt") {
    for (const name of ["commission-bps", "fixed-fee", "min-commission", "stamp-duty-bps", "lot-size"]) {
      const input = $(prefix + "-" + name);
      if (input) input.value = "";
    }
    const fractional = $(prefix + "-allow-fractional");
    if (fractional) fractional.checked = false;
    for (const name of ["insufficient-cash", "settlement", "missing-bar", "zero-volume", "missing-volume", "terminal"]) {
      const input = $(prefix + "-" + name);
      if (input) input.value = "";
    }
    const mode = $(prefix + "-fee-mode");
    if (mode) mode.value = "basic";
    const rows = $(prefix + "-fee-schedule-rows");
    if (rows) renderBacktestFeeScheduleRows(rows, []);
    updateBacktestFeeScheduleVisibility(prefix);
  }

  function saveBacktestEngineDraft(markDirty = true, strategyKey, target) {
    if (!$("bt-engine-settings")) return;
    if (!state.backtestEnvironmentCurrent) return;
    state.backtestEngineDraft = engineOverridesFromForm();
    if (markDirty) {
      state.backtestEngineTouched = state.backtestEngineTouched || Object.create(null);
      const touchedField = engineOverrideFieldFromTarget(target);
      state.backtestEngineTouched[touchedField] = true;
      if (touchedField === "fee_schedule") {
        const mode = $("bt-fee-mode");
        state.backtestFeeModeDraft = mode && mode.value === "schedule" ? "schedule" : "basic";
      }
      state.backtestEngineNotice = "";
    }
  }

  function activateBacktestEngineDraft() {
    if (!state.backtestEngineDraft) return;
    setBacktestEngineForm(state.backtestEngineDraft, state.backtestFeeModeDraft);
  }

  function updateBacktestEngineBrief(source) {
    const brief = $("bt-engine-brief");
    if (!brief) return;
    const policy = source && typeof source === "object" ? source
      : state.backtestEngineDraft || state.backtestEnvironmentCurrent || {};
    const cost = policy.cost && typeof policy.cost === "object" ? policy.cost : {};
    const fieldValue = (id, fallback) => {
      const input = $(id);
      const raw = input && String(input.value || "").trim();
      const parsed = raw === "" ? Number.NaN : Number(raw);
      return Number.isFinite(parsed) ? parsed : Number.isFinite(Number(fallback)) ? Number(fallback) : null;
    };
    const formatNumber = (value) => value === null ? "—" : Number(value).toLocaleString("zh-CN", { maximumFractionDigits: 4 });
    const settlement = $("bt-settlement")?.value || policy.settlement;
    const settlementText = settlement === "T0" ? "T+0" : settlement === "T1" ? "T+1" : "结算未载入";
    const fractional = $("bt-allow-fractional") ? $("bt-allow-fractional").checked : cost.allow_fractional === true;
    const lotSize = fieldValue("bt-lot-size", cost.lot_size);
    const commission = fieldValue("bt-commission-bps", cost.commission_bps);
    const fixedFee = fieldValue("bt-fixed-fee", cost.fixed_fee);
    const minFee = fieldValue("bt-min-commission", cost.min_commission);
    const stamp = fieldValue("bt-stamp-duty-bps", cost.stamp_duty_bps);
    const mode = $("bt-fee-mode")?.value || "basic";
    const feeRows = Array.isArray(policy.fee_schedule) ? policy.fee_schedule.length
      : document.querySelectorAll("#bt-fee-schedule-rows [data-fee-row]").length;
    const feeMode = mode === "schedule" ? `按日期费率 ${fmtInt(feeRows)} 段`
      : `买卖佣金万分之 ${formatNumber(commission)}`;
    const parts = [settlementText, fractional ? "允许碎股" : `整手 ${formatNumber(lotSize)} 股`];
    if (fixedFee !== null) parts.push(`固定 ${formatNumber(fixedFee)} 元`);
    parts.push(feeMode);
    if (minFee !== null && minFee > 0) parts.push(`最低佣金 ${formatNumber(minFee)} 元`);
    if (stamp !== null) parts.push(`卖出印花税万分之 ${formatNumber(stamp)}`);
    brief.textContent = parts.join(" · ");
  }

  function renderBacktestPolicySummary(policy) {
    const node = $("bt-engine-model");
    const booksNode = $("bt-engine-books");
    if (node) {
      const identity = policy && policy.model_id ? `${policy.model_id}${policy.model_version ? ` v${policy.model_version}` : ""}` : "";
      node.textContent = "日线开盘/收盘价成交 · 零价格滑点 · 暂不支持真实日内撮合";
      node.title = [identity, policy && policy.assumptions ? JSON.stringify(policy.assumptions) : ""].filter(Boolean).join(" · ");
    }
    if (booksNode) {
      const books = policy && Array.isArray(policy.books) ? policy.books : [];
      booksNode.textContent = books.length
        ? `策略分账 · ${books.map((book) => `${SLEEVE_LABELS[book.book_id] || (book.book_id === "main" ? "主账户" : book.book_id)} ${fmtPct(book.weight, { signed: false })}`).join("、")}`
        : "策略分账由所选源码决定。";
    }
    updateBacktestEngineBrief(state.backtestEngineDraft || policy);
  }

  function applyPreparedBacktest(prepared, options = {}) {
    if (!prepared || !prepared.strategy) return;
    const key = String(options.strategyKey || $("bt-strategy") && $("bt-strategy").value || "");
    const policy = prepared.execution_policy;
    if (key && key === String($("bt-strategy") && $("bt-strategy").value || "")) {
      state.backtestPreviewHash = prepared.strategy.source_hash || null;
      state.backtestPreviewPolicy = policy || null;
      state.backtestPreviewStrategyKey = key;
      state.backtestPreviewRequest = prepared.request || null;
      const scopeInput = $("bt-asset");
      const fixed = prepared.requirements?.assets;
      if (scopeInput?.disabled && Array.isArray(fixed) && fixed.length) {
        scopeInput.value = fixed.length <= 5 ? fixed.map(fmtAsset).join("、") : `本轮 ${fmtInt(fixed.length)} 个标的`;
        const hint = $("bt-asset-hint");
        if (hint) hint.textContent = "本次范围按当前策略参数确定。";
      }
      const touched = state.backtestEngineTouched || {};
      if (policy) {
        const fullBase = engineEnvironmentFromPolicy(policy);
        const base = engineOverridesFromPolicy(policy);
        const draft = state.backtestEngineDraft || base;
        const overrides = mergeEngineOverrides(base, draft, touched);
        state.backtestEnvironmentCurrent = {
          ...fullBase,
          ...overrides,
          cost: { ...fullBase.cost, ...overrides.cost },
        };
        state.backtestEngineDraft = state.backtestEnvironmentCurrent;
        setBacktestEngineForm(state.backtestEngineDraft, state.backtestFeeModeDraft);
      }
      renderBacktestPolicySummary(policy);
      const status = $("bt-engine-status");
      if (status) {
        const notices = Array.isArray(prepared.notices) ? prepared.notices.map((notice) => notice && notice.message).filter(Boolean) : [];
        status.textContent = notices.length ? notices.join(" ") : state.backtestEngineNotice || "运行时将保存通用、策略和引擎设置。";
        status.title = prepared.strategy.source_hash ? `当前源码身份 ${prepared.strategy.source_hash}` : "";
      }
      const run = $("bt-run");
      if (run) run.disabled = !prepared.strategy.source_hash || state.backtestEngineEnvironmentInvalid === true;
    }
  }

  async function prepareBacktestRunBody(body, options = {}) {
    const requestBody = Object.assign({}, body);
    if (options.executionPolicy) requestBody.execution_policy = options.executionPolicy;
    else if (options.includeEngineOverrides !== false) {
      requestBody.engine_overrides = options.engineOverrides || engineOverridesFromForm();
    }
    const prepared = await api("/backtest/prepare", { method: "POST", body: requestBody, timeout: 30000 });
    if (typeof options.onPrepared === "function") options.onPrepared(prepared);
    if (options.apply !== false) applyPreparedBacktest(prepared, options);
    const hash = prepared && prepared.strategy && prepared.strategy.source_hash;
    if (!hash) throw new Error("执行设置预览没有返回策略源码身份，请刷新后重试。");
    const effectiveParams = prepared.request && prepared.request.strategy && prepared.request.strategy.params;
    if (requestBody.strategy && typeof requestBody.strategy === "object" && effectiveParams && typeof effectiveParams === "object") {
      requestBody.strategy = Object.assign({}, requestBody.strategy, { params: effectiveParams });
    }
    return Object.assign({}, requestBody, { expected_source_hash: hash });
  }

  function currentBacktestBody() {
    const selected = String($("bt-strategy").value || "");
    if (!selected) throw new Error("请选择策略");
    return backtestBody({ name: selected, params: collectParams() }, {
      universe: $("bt-asset").value,
      start: $("bt-start").value,
      end: $("bt-end").value,
      initial_cash: $("bt-initial-cash").value,
      adjust: $("bt-adjust").value,
    });
  }

  async function refreshBacktestPreview(options = {}) {
    if (!$("bt-engine-settings")) return null;
    const key = String($("bt-strategy") && $("bt-strategy").value || "");
    if (!key) return null;
    const requestId = (state.backtestPreviewRequestId || 0) + 1;
    state.backtestPreviewRequestId = requestId;
    state.backtestPreviewHash = null;
    const run = $("bt-run");
    if (run) run.disabled = true;
    const status = $("bt-engine-status");
    if (status) status.textContent = "正在刷新执行设置…";
    try {
      if (state.backtestEngineEnvironmentInvalid) {
        if (status) status.textContent = state.backtestEngineNotice || "请在引擎设置中载入统一默认值。";
        return null;
      }
      const draft = currentBacktestBody();
      const touched = state.backtestEngineTouched || {};
      const hasOverrides = Object.keys(touched).length > 0;
      const pendingMigration = state.backtestHistoryPolicyForMigration;
      const executionPolicy = options.executionPolicy ||
        (pendingMigration && pendingMigration.strategyKey === key ? pendingMigration.policy : null);
      const overrides = hasOverrides && !executionPolicy
        ? engineOverridesForTouchedFields(engineOverridesFromForm(), touched) : undefined;
      let preparedResponse = null;
      const runBody = await prepareBacktestRunBody(draft, {
        executionPolicy,
        engineOverrides: overrides,
        includeEngineOverrides: !executionPolicy && hasOverrides,
        apply: false,
        onPrepared: (response) => { preparedResponse = response; },
      });
      if (requestId !== state.backtestPreviewRequestId || key !== String($("bt-strategy").value || "")) return null;
      const removedLegacyFees = Array.isArray(preparedResponse && preparedResponse.notices) &&
        preparedResponse.notices.some((notice) => notice && notice.code === "legacy_execution_params_removed");
      if (removedLegacyFees && preparedResponse.request && preparedResponse.request.strategy &&
          preparedResponse.request.strategy.params && typeof preparedResponse.request.strategy.params === "object") {
        const cleanParams = preparedResponse.request.strategy.params;
        state.backtestParamValuesDrafts = state.backtestParamValuesDrafts || Object.create(null);
        state.backtestParamValuesDrafts[key] = cleanParams;
        const strategy = state.strategies.find((item) => item.name === key);
        const visible = new Set(strategyParamFields(strategy && strategy.params, strategy && strategy.ui, strategy).map((field) => field.key));
        state.backtestParamsDrafts = state.backtestParamsDrafts || Object.create(null);
        state.backtestParamsDrafts[key] = JSON.stringify(
          Object.fromEntries(Object.entries(cleanParams).filter(([name]) => !visible.has(name))),
          null,
          2,
        );
        if (key === String($("bt-strategy").value || "")) {
          renderStrategyParams();
          const json = $("bt-params-json");
          if (json) json.value = state.backtestParamsDrafts[key];
        }
        state.backtestHistoryPolicyForMigration = null;
      }
      if (executionPolicy) state.backtestHistoryPolicyForMigration = null;
      applyPreparedBacktest(preparedResponse, { strategyKey: key });
      if (options.sourceChanged) {
        const note = $("bt-engine-status");
        if (note) note.textContent = "源码已变化，执行设置已刷新；请检查后再次运行。";
      } else if (options.savedSourceHash && preparedResponse && preparedResponse.strategy &&
          options.savedSourceHash !== String(preparedResponse.strategy.source_hash || "")) {
        const note = $("bt-engine-status");
        if (note) note.textContent = "当前策略源码已变化；本次复用将使用新源码与新预览设置。";
      }
      return runBody;
    } catch (error) {
      if (requestId === state.backtestPreviewRequestId && key === String($("bt-strategy").value || "")) {
        if (status) status.textContent = `执行设置预览失败：${errorDetail(error)}`;
        const run = $("bt-run");
        if (run) run.disabled = true;
      }
      throw error;
    }
  }

  function scheduleBacktestPreview() {
    if (!$("bt-engine-settings") || !window || typeof window.setTimeout !== "function") return;
    state.backtestPreviewRequestId = (state.backtestPreviewRequestId || 0) + 1;
    state.backtestPreviewHash = null;
    const run = $("bt-run");
    if (run) run.disabled = true;
    const status = $("bt-engine-status");
    if (status) status.textContent = "设置已更改，等待刷新执行设置…";
    if (state.backtestPreviewTimer) window.clearTimeout(state.backtestPreviewTimer);
    state.backtestPreviewTimer = window.setTimeout(() => {
      state.backtestPreviewTimer = null;
      refreshBacktestPreview().catch(() => {});
    }, 300);
  }

  async function loadBacktestDefaultEnvironment() {
    const response = await api("/settings/engine-environment", { timeout: 30000 });
    const environment = serializeEngineEnvironment(response && response.environment);
    state.backtestEnvironmentCurrent = environment;
    state.backtestEngineDraft = null;
    state.backtestEngineTouched = Object.create(null);
    state.backtestFeeModeDraft = null;
    state.backtestEngineEnvironmentInvalid = false;
    state.backtestHistoryPolicyForMigration = null;
    state.backtestEngineNotice = "";
    setBacktestEngineForm(environment, environment.fee_schedule.length ? "schedule" : "basic");
    const status = $("bt-engine-status");
    if (status) status.textContent = "已载入默认执行设置，正在刷新策略预览…";
    state.backtestPreviewHash = null;
    const run = $("bt-run");
    if (run) run.disabled = true;
    return refreshBacktestPreview({ force: true });
  }

  async function runBacktest() {
    hideError("bt-error");
    const previewHash = state.backtestPreviewHash;
    await withButton($("bt-run"), "运行中…", async () => {
      setLoading("bt-loading", true);
      try {
        const body = currentBacktestBody();
        let preparedResponse = null;
        const runBody = await prepareBacktestRunBody(body, {
          engineOverrides: engineOverridesFromForm(),
          apply: false,
          onPrepared: (response) => { preparedResponse = response; },
        });
        const strategyKey = String(body.strategy && body.strategy.name || "");
        if (strategyKey !== String($("bt-strategy").value || "")) {
          showError("bt-error", new Error("策略选择已变化；请检查当前设置预览后再次运行。"), "配置已变化");
          return;
        }
        const preparedHash = String(preparedResponse && preparedResponse.strategy && preparedResponse.strategy.source_hash || "");
        if (previewHash && preparedHash !== previewHash) {
          applyPreparedBacktest(preparedResponse, { strategyKey });
          const note = $("bt-engine-status");
          if (note) note.textContent = "策略源码已变化，执行设置预览已刷新。请检查后再次点击“运行回测”。";
          showError("bt-error", new Error("策略源码自上次预览后已变化，本次没有提交运行。请检查新的执行设置。"), "源码已变化");
          return;
        }
        const record = await startBacktestTask("/backtest/run", runBody, { origin: "backtest", label: "回测" });
        renderBacktestRecord(record);
        const trades = record.result && Array.isArray(record.result.trades) ? record.result.trades : [];
        toast(`回测完成 · ${trades.length} 笔成交`, "ok");
      } catch (error) {
        if (backtestErrorCode(error) === "strategy_source_changed") {
          refreshBacktestPreview({ sourceChanged: true }).catch(() => {});
          error = new Error("策略源码在预览后已变化。执行设置已刷新，请检查后再次点击“运行回测”。");
        }
        showBacktestTaskError("bt-error", error, "回测失败");
      } finally {
        setLoading("bt-loading", false);
      }
    });
    const run = $("bt-run");
    if (run) run.disabled = !state.backtestPreviewHash;
  }

  function backtestErrorCode(error) {
    const detail = error && error.payload && error.payload.detail;
    return String(error && error.code || error && error.payload && error.payload.code ||
      detail && typeof detail === "object" && detail.code || "");
  }

  function showBacktestTaskError(target, error, prefix) {
    if (error && ["user_cancelled", "task_not_found"].includes(error.code)) {
      hideError(target);
      return;
    }
    showError(target, error, error && error.code === "owner_interrupted" ? "运行被中断" : prefix);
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
    const stats = analysis.stats || {};
    if (!(Number(stats.trades) > 0)) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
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

    $("bt-hist-count").textContent = `${fmtInt(stats.trades || 0)} 个已平仓往返`;
    $("bt-hist-count").dataset.tone = "info";
    const pct = (value) => taPct(value);
    $("bt-hist-summary").textContent =
      `已平仓胜率 ${completedWinRateLabel(stats)} · ` +
      `均值 ${pct(stats.avg_return)} · 中位 ${pct(stats.median_return)} · ` +
      `P5 ${pct(stats.p05)} / P95 ${pct(stats.p95)} · ` +
      `平均赢 ${pct(stats.avg_win)} / 平均亏 ${pct(stats.avg_loss)} · ` +
      `盈亏比 ${stats.profit_factor === null || stats.profit_factor === undefined ? "—" : Number(stats.profit_factor).toFixed(2)}`;

    $("bt-best-trade").innerHTML = taBlotter(analysis.best_trade, "tone-up");
    $("bt-worst-trade").innerHTML = taBlotter(analysis.worst_trade, "tone-down");
  }

  function renderOpenPositions(payload) {
    const panel = $("bt-open-positions");
    const body = $("bt-open-positions-body");
    const count = $("bt-open-position-count");
    const summary = $("bt-open-position-summary");
    const positions = Array.isArray(payload && payload.open_positions)
      ? payload.open_positions.filter((position) => Number(position && position.quantity) > 0)
      : [];

    if (panel) panel.hidden = positions.length === 0;
    if (count) {
      count.textContent = `${fmtInt(positions.length)} 个`;
      count.dataset.tone = positions.length ? "info" : "muted";
    }
    if (!positions.length) {
      if (body) body.innerHTML = "";
      if (summary) summary.textContent = "";
      return 0;
    }

    const knownPnl = positions.filter((position) => isNum(position.unrealized_pnl));
    const totalPnl = knownPnl.reduce((sum, position) => sum + Number(position.unrealized_pnl), 0);
    if (summary) {
      const pnlSummary = knownPnl.length === positions.length
        ? `未实现盈亏合计 ${totalPnl >= 0 ? "+" : ""}${fmtMoney(totalPnl)} 元`
        : `未实现盈亏 ${knownPnl.length}/${positions.length} 个标的有数据`;
      summary.textContent = `期末仍有 ${fmtInt(positions.length)} 个持仓；${pnlSummary}。按期末可用价格估值，不生成强制卖出成交。`;
    }
    if (body) {
      body.innerHTML = positions.map((position) => {
        const pnl = isNum(position.unrealized_pnl) ? Number(position.unrealized_pnl) : null;
        const pnlClass = pnl === null ? "num muted" : pnl >= 0 ? "num up" : "num down";
        const pnlText = pnl === null ? "—" : `${pnl >= 0 ? "+" : ""}${fmtMoney(pnl)}`;
        return `<tr>
          <td>${escapeHtml(fmtAsset(position.asset))}</td>
          <td>${escapeHtml(position.book_id || "main")}</td>
          <td class="num">${escapeHtml(fmtInt(position.quantity))}</td>
          <td class="num">${escapeHtml(fmtPrice(position.last_price))}</td>
          <td class="num">${escapeHtml(fmtMoney(position.cost_basis))}</td>
          <td class="${pnlClass}">${escapeHtml(pnlText)}</td>
        </tr>`;
      }).join("");
    }
    return positions.length;
  }

  function tradeEmptyText(openPositionCount) {
    const count = Number(openPositionCount) || 0;
    return count > 0
      ? `本次回测没有成交行；期末仍有 ${fmtInt(count)} 个持仓，见上方期末持仓。`
      : "本次回测没有成交。";
  }

  function completedWinRateLabel(summary) {
    const trips = Number(summary && (summary.trade_count ?? summary.trades));
    const rawRate = summary && summary.win_rate;
    const rate = rawRate === null || rawRate === undefined ? Number.NaN : Number(rawRate);
    return Number.isFinite(trips) && trips > 0 && Number.isFinite(rate)
      ? `${(rate * 100).toFixed(1)}%`
      : "—";
  }
  function executionAssumptionText(data) {
    const payload = data && data.payload && typeof data.payload === "object" ? data.payload : {};
    const snapshot = data && data.request_snapshot && typeof data.request_snapshot === "object"
      ? data.request_snapshot
      : {};
    const snapshotPolicy = snapshot.policy && typeof snapshot.policy === "object" ? snapshot.policy.value : null;
    const policy = payload.execution_policy || snapshotPolicy;
    if (!policy || policy.schema_version !== 2) return "旧记录未保存执行假设";
    const settlement = policy.settlement === "T1" ? "T+1" : policy.settlement === "T0" ? "T+0" : "结算规则未记录";
    const terminal = policy.terminal === "liquidate"
      ? "期末尝试卖出持仓"
      : policy.terminal === "mark" ? "期末保留持仓估值" : "期末处理规则未记录";
    return `执行假设：日线开/收盘价成交（研究近似），零滑点，费用单独扣除，${settlement}，${terminal}`;
  }

  function resultAssets(data) {
    const scope = data && data.scope && typeof data.scope === "object" ? data.scope : {};
    const payload = data && data.payload && typeof data.payload === "object" ? data.payload : {};
    const assets = Array.isArray(scope.assets) && scope.assets.length
      ? scope.assets
      : Array.isArray(payload.universe) ? payload.universe : [];
    const snapshot = data && data.request_snapshot && typeof data.request_snapshot === "object" ? data.request_snapshot : {};
    const originalRequest = snapshot.request && typeof snapshot.request === "object" ? snapshot.request : {};
    const rawUniverse = originalRequest.universe ?? (originalRequest.scope && originalRequest.scope.assets);
    const explicit = Array.isArray(rawUniverse) ? rawUniverse.length > 0
      : typeof rawUniverse === "string" ? Boolean(rawUniverse.trim())
        : Boolean(rawUniverse && typeof rawUniverse === "object");
    if (!assets.length) return { count: 0, label: "—" };
    const count = assets.length;
    if (!explicit || count > 5) return { count, label: `本轮 ${fmtInt(count)} 个标的` };
    return { count, label: assets.slice(0, 5).map(fmtAsset).join("、") };
  }

  function backtestDateRange(data) {
    const curveDates = seriesFromCurve(data && data.equity_curve, "value");
    if (curveDates.length) return `${fmtDate(curveDates[0].time)} ~ ${fmtDate(curveDates[curveDates.length - 1].time)}`;
    const scope = data && data.scope && typeof data.scope === "object" ? data.scope : {};
    const start = scope.start_date;
    const end = scope.end_date;
    if (start && end) return `${fmtDate(start)} ~ ${fmtDate(end)}`;
    return "实际日期未返回";
  }

  function configValueText(value) {
    if (value === null || value === undefined || value === "") return "未记录";
    if (typeof value === "boolean") return value ? "是" : "否";
    if (Array.isArray(value)) return `共 ${fmtInt(value.length)} 项`;
    if (typeof value === "object") return `共 ${fmtInt(Object.keys(value).length)} 项`;
    return String(value);
  }

  function configRowHtml(label, value) {
    return `<div class="bt-config-row"><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(configValueText(value))}</dd></div>`;
  }

  function configCardHtml(title, rows) {
    return `<section class="bt-config-card"><h3>${escapeHtml(title)}</h3><dl class="bt-config-list">${rows.join("")}</dl></section>`;
  }

  function formatStrategyConfigParam(value, meta = {}) {
    if (value === null || value === undefined) return "未记录";
    if (meta.blank_value !== undefined && Number(value) === Number(meta.blank_value)) return "不限";
    const type = String(meta.type || "");
    let text;
    if (type === "weights") {
      const weights = strategyWeightValues(value, meta);
      const options = Array.isArray(meta.options) ? meta.options : [];
      text = options.map((option) => {
        const key = String(option && typeof option === "object" ? option.value : option);
        const label = String(option && typeof option === "object" ? option.label || key : option);
        return `${label} ${Number(weights[key] || 0).toLocaleString("zh-CN", { maximumFractionDigits: 2 })}%`;
      }).join("、");
    } else if (Array.isArray(meta.options)) {
      const option = meta.options.find((item) => String(item && typeof item === "object" ? item.value : item) === String(value));
      text = option === undefined ? configValueText(value)
        : String(option && typeof option === "object" ? option.label ?? option.value : option);
    } else if (type === "boolean" || typeof value === "boolean") {
      text = value === true || value === "true" ? "是" : value === false || value === "false" ? "否" : configValueText(value);
    } else if (["number", "integer", "percent", "ratio_percent", "money_yi"].includes(type) && Number.isFinite(Number(value))) {
      const scale = Number(meta.scale) > 0 ? Number(meta.scale) : 1;
      text = (Number(value) * scale).toLocaleString("zh-CN", { maximumFractionDigits: 6 });
    } else {
      text = configValueText(value);
    }
    if (meta.unit && type !== "weights" && text !== "未记录" && !text.endsWith(meta.unit)) text += ` ${meta.unit}`;
    return text;
  }

  function renderBacktestConfiguration(data) {
    const host = $("bt-config-summary");
    if (!host) return;
    const snapshot = data && data.request_snapshot && typeof data.request_snapshot === "object" ? data.request_snapshot : {};
    const request = snapshot.effective_request && typeof snapshot.effective_request === "object"
      ? snapshot.effective_request
      : snapshot.request && typeof snapshot.request === "object" ? snapshot.request : {};
    const strategy = request.strategy && typeof request.strategy === "object" ? request.strategy : {};
    const snapshotStrategy = snapshot.strategy && typeof snapshot.strategy === "object" ? snapshot.strategy : {};
    const strategyName = String(snapshotStrategy.key || strategy.key || strategy.name || data.strategy_name || "");
    const catalogStrategy = (state.strategies || []).find((item) => item && item.name === strategyName);
    const params = snapshotStrategy.params && typeof snapshotStrategy.params === "object"
      ? snapshotStrategy.params
      : strategy.params && typeof strategy.params === "object" ? strategy.params : {};
    const scope = data && data.scope && typeof data.scope === "object" ? data.scope : {};
    const policyNode = snapshot.policy && typeof snapshot.policy === "object" ? snapshot.policy : {};
    const policy = policyNode.value || request.execution_policy || data.payload && data.payload.execution_policy || {};
    const cost = policy.cost && typeof policy.cost === "object" ? policy.cost : {};
    const capital = snapshot.capital && typeof snapshot.capital === "object" ? snapshot.capital : {};
    const assets = resultAssets(data);
    const initialCash = request.initial_cash ?? capital.initial_cash;
    const dateRange = backtestDateRange(data);
    const generalRows = [
      configRowHtml("回测区间", dateRange),
      configRowHtml("初始资金", initialCash === undefined ? "未记录" : `${fmtMoney(initialCash)} 元`),
      configRowHtml("复权方式", scope.adjust || request.adjust ? adjustLabel(scope.adjust || request.adjust) : "未记录"),
      configRowHtml("本轮标的", assets.label),
    ];
    const paramEntries = Object.entries(params);
    const strategyRows = [
      configRowHtml("策略", strategyLabel(strategyName || "未知策略")),
      configRowHtml("参数数量", `${fmtInt(paramEntries.length)} 项`),
    ];
    const uiParams = catalogStrategy && catalogStrategy.ui && catalogStrategy.ui.parameters || {};
    for (const [key, value] of paramEntries) {
      const metadata = uiParams[key] && typeof uiParams[key] === "object" ? uiParams[key] : {};
      const label = String(metadata.label || PARAM_LABELS[key] || key);
      strategyRows.push(configRowHtml(label, formatStrategyConfigParam(value, metadata)));
    }

    const settlement = policy.settlement === "T1" ? "T+1 下一交易日可卖"
      : policy.settlement === "T0" ? "T+0 当日可卖" : "未记录";
    const feeSchedule = Array.isArray(policy.fee_schedule) ? policy.fee_schedule : [];
    const modelLabel = policy.model_id === "daily_ohlc_exact"
      ? `日线开收盘成交模型${policy.model_version ? ` v${policy.model_version}` : ""}`
      : policy.model_id ? `${policy.model_id}${policy.model_version ? ` v${policy.model_version}` : ""}` : "未记录";
    const engineRows = [
      configRowHtml("成交模型", modelLabel),
      configRowHtml("可卖时间", settlement),
      configRowHtml("下单单位", cost.allow_fractional ? "允许碎股" : cost.lot_size ? `整手 ${cost.lot_size} 股` : "未记录"),
      configRowHtml("基础佣金", cost.commission_bps === undefined ? "未记录" : `买卖万分之 ${cost.commission_bps}`),
      configRowHtml("固定 / 最低费用", `${configValueText(cost.fixed_fee)} 元 / ${configValueText(cost.min_commission)} 元`),
      configRowHtml("卖出印花税", cost.stamp_duty_bps === undefined ? "未记录" : `万分之 ${cost.stamp_duty_bps}`),
      configRowHtml("日期费率", !Array.isArray(policy.fee_schedule) ? "未记录" : feeSchedule.length ? `${fmtInt(feeSchedule.length)} 段` : "使用基础费率"),
      ...feeSchedule.map(row => configRowHtml(fmtDate(row.effective_date), `买入万分之 ${row.buy_bps}，卖出万分之 ${row.sell_bps}`)),
      configRowHtml("资金不足", ({ resize: "缩减数量", reject: "拒单" })[policy.insufficient_cash]),
      configRowHtml("行情缺失", ({ wait: "等待", reject: "拒单", cancel: "取消订单" })[policy.missing_bar]),
      configRowHtml("成交量为零", ({ block: "阻止成交", ignore: "忽略成交量" })[policy.zero_volume]),
      configRowHtml("成交量缺失", ({ allow: "允许成交", block: "阻止成交" })[policy.missing_volume]),
      configRowHtml("期末持仓", policy.terminal === "liquidate" ? "尝试清仓" : policy.terminal === "mark" ? "保留并估值" : "未记录"),
    ];
    host.innerHTML = [
      configCardHtml("通用设置", generalRows),
      configCardHtml("策略设置", strategyRows),
      configCardHtml("引擎设置", engineRows),
    ].join("");
    const tech = $("bt-tech-meta");
    if (tech) {
      const strategyHash = snapshot.strategy && snapshot.strategy.source_hash || snapshot.source_fingerprint || "";
      const engineHash = snapshot.engine_fingerprint || "";
      tech.textContent = [
        executionAssumptionText(data),
        data.backtest_id ? `运行编号 ${data.backtest_id}` : "",
        strategyHash ? `源码指纹 ${strategyHash}` : "",
        engineHash ? `引擎指纹 ${engineHash}` : "",
        snapshot.schema_version ? `快照版本 ${snapshot.schema_version}` : "",
      ].filter(Boolean).join(" · ") || "该历史记录没有保存技术指纹。";
    }
  }

  function renderBacktestResult(data) {
    if (!data || typeof data !== "object") {
      showError("bt-error", new Error("回测接口返回了空响应"), "回测结果不可用");
      return;
    }
    hideError("bt-error");
    $("bt-result").hidden = false;
    state.lastBacktestResult = data;
    const hasSnapshot = Boolean(data.request_snapshot && (data.request_snapshot.request || data.request_snapshot.effective_request));
    const reuse = $("bt-result-reuse");
    if (reuse) reuse.disabled = !hasSnapshot;
    const resultTitle = $("bt-result-title");
    if (resultTitle) resultTitle.textContent = `${strategyLabel(data.strategy_name || "未知策略")} · ${backtestDateRange(data)}`;
    showBacktestTab("result");
    selectBacktestResultView("overview");
    const metrics = normalizeMetrics(data);
    const scope = data.scope || {};
    const snapshot = data.request_snapshot && typeof data.request_snapshot === "object" ? data.request_snapshot : {};
    const request = snapshot.effective_request && typeof snapshot.effective_request === "object"
      ? snapshot.effective_request : snapshot.request && typeof snapshot.request === "object" ? snapshot.request : {};
    const actualAdjust = scope.adjust || request.adjust;
    const payload = data.payload || {};
    const trades = Array.isArray(data.trades) ? data.trades : [];

    const openPositionCount = renderOpenPositions(payload);

    const assets = resultAssets(data);

    renderSummary("bt-summary", [
      ["运行 ID", shortId(data.backtest_id)],
      ["标的", assets.label],
      ["复权", actualAdjust ? adjustLabel(actualAdjust) : "未记录"],
      ["成交行", `${fmtInt(trades.length)} 行`],
      ["已平仓往返", `${isNum(metrics.trade_count) ? fmtInt(metrics.trade_count) : "—"} 笔`],
    ]);
    renderMetrics($("bt-metrics"), metrics);
    renderMissingMetrics("bt-missing-note", metrics);

    state.lastBacktestCurve = data.equity_curve;
    renderBacktestCurves();


    $("bt-trade-count").textContent = `${fmtInt(trades.length)} 行成交`;
    $("bt-trade-count").dataset.tone = trades.length ? "info" : "muted";
    renderTrades({
      tbodyId: "bt-trades-body",
      tableId: "bt-trades-table",
      emptyId: "bt-trades-empty",
      trades,
      emptyText: tradeEmptyText(openPositionCount),
    });

    renderPayload("bt-payload-json", data.payload);
    renderTradeAnalysis(data.trade_analysis);
    const analysisEmpty = $("bt-analysis-empty");
    if (analysisEmpty) analysisEmpty.hidden = !$("bt-analysis").hidden;
    const positionsEmpty = $("bt-positions-empty");
    if (positionsEmpty) positionsEmpty.hidden = openPositionCount > 0;
    renderBacktestConfiguration(data);
    renderWarnings("bt-warnings", collectWarnings(data));
  }

  function renderBacktestRecord(record) {
    if (!record || !record.result || typeof record.result !== "object") {
      throw new Error("回测任务已结束，但没有可读取的结果。");
    }
    renderBacktestResult(Object.assign({}, record.result, {
      backtest_id: record.backtest_id,
      status: record.status,
      request_snapshot: record.request_snapshot,
    }));
  }

  function newBacktestSubmission(options = {}) {
    const crypto = window.crypto;
    let id;
    if (crypto && typeof crypto.randomUUID === "function") {
      id = String(crypto.randomUUID()).toLowerCase();
    } else if (crypto && typeof crypto.getRandomValues === "function") {
      const bytes = new Uint8Array(16);
      crypto.getRandomValues(bytes);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
      id = `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
    } else {
      throw new Error("当前浏览器无法生成安全的回测编号，请使用支持 Web Crypto 的浏览器。");
    }
    return {
      submission_id: id,
      task_id: id.replace(/-/g, ""),
      origin: options.origin || "backtest",
      label: options.label || "回测",
      started_at: Date.now(),
    };
  }

  function readBacktestSubmission() {
    try {
      const raw = window.localStorage.getItem("qbw.backtestSubmission.v1");
      if (!raw) return null;
      const submission = JSON.parse(raw);
      const id = String(submission && submission.submission_id || "").toLowerCase();
      if (!/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(id) ||
          submission.task_id !== id.replace(/-/g, "")) {
        window.localStorage.removeItem("qbw.backtestSubmission.v1");
        return null;
      }
      return submission;
    } catch {
      return null;
    }
  }

  function saveBacktestSubmission(submission) {
    window.localStorage.setItem("qbw.backtestSubmission.v1", JSON.stringify(submission));
  }

  function clearBacktestSubmission(taskId) {
    const pending = readBacktestSubmission();
    if (taskId && pending && pending.task_id !== taskId) return;
    window.localStorage.removeItem("qbw.backtestSubmission.v1");
    if (!taskId || !state.backtestTaskSubmission || state.backtestTaskSubmission.task_id === taskId) {
      state.backtestTaskSubmission = null;
    }
  }

  function backtestTaskCancelCode(task) {
    const error = task && task.error && typeof task.error === "object" ? task.error : {};
    return String(error.code || error.type || "");
  }

  function updateBacktestTaskProgress(task, submission, connectionMessage = "") {
    const banner = $("bt-task-progress");
    const title = $("bt-task-progress-title");
    const statusNode = $("bt-task-progress-status");
    const bar = $("bt-task-progress-bar");
    const valueNode = $("bt-task-progress-value");
    const detailNode = $("bt-task-progress-detail");
    const stopButton = $("bt-task-stop");
    const retryButton = $("bt-task-retry");
    if (!banner || !statusNode || !bar || !detailNode) return;
    banner.hidden = false;
    if (title) title.textContent = submission && submission.label || "回测任务";
    const status = String(task && task.status || "queued");
    const code = backtestTaskCancelCode(task);
    const progress = task && task.progress && typeof task.progress === "object" ? task.progress : {};
    const total = Number(progress.total);
    const doneValue = Number(progress.done);
    const hasTotal = Number.isFinite(total) && total > 0;
    const done = Number.isFinite(doneValue) ? Math.max(0, Math.min(hasTotal ? total : doneValue, doneValue)) : 0;
    const terminal = ["succeeded", "failed", "interrupted"].includes(status);
    banner.dataset.running = String(!terminal);
    const cancelRequested = Boolean(submission && submission.cancel_requested) ||
      /正在停止/.test(String(progress.message || ""));
    if (bar.classList) {
      if (hasTotal || terminal) bar.classList.remove("is-indeterminate");
      else bar.classList.add("is-indeterminate");
    }
    bar.style.width = hasTotal ? `${(done / total * 100).toFixed(1)}%` : "";
    if (valueNode) valueNode.textContent = hasTotal ? `交易日进度 ${(done / total * 100).toFixed(1)}%`
      : terminal ? "—" : "等待进度";
    const elapsedSeconds = Math.max(0, Math.floor((Date.now() - Number(submission && submission.started_at || Date.now())) / 1000));
    const elapsed = `已用时 ${Math.floor(elapsedSeconds / 60)}分${elapsedSeconds % 60}秒`;
    const errorMessage = task && task.error && task.error.message ? String(task.error.message).trim() : "";
    let message = code === "user_cancelled" ? (errorMessage || "用户已停止回测") : String(progress.message || "").trim();
    if (!message && errorMessage) message = errorMessage;
    let statusText = status === "succeeded" ? "已完成"
      : code === "user_cancelled" ? "已停止"
        : status === "interrupted" ? "运行被中断"
          : status === "failed" ? "运行失败"
            : cancelRequested ? "正在停止"
              : status === "queued" ? "排队中"
                : hasTotal && done >= total ? "正在整理/保存结果" : "运行中";
    statusNode.textContent = statusText;
    detailNode.textContent = [message, hasTotal ? `${fmtInt(done)}/${fmtInt(total)} 个交易日` : "", elapsed, connectionMessage]
      .filter(Boolean).join(" · ");
    if (stopButton) {
      stopButton.hidden = terminal;
      stopButton.disabled = terminal || state.backtestCancelRequestPending || cancelRequested;
      stopButton.textContent = state.backtestCancelRequestPending ? "正在请求…"
        : cancelRequested ? "正在停止…" : "停止回测";
    }
    if (retryButton) {
      const available = Boolean(submission && submission.request && submission.not_found_confirmed);
      retryButton.hidden = !available;
      retryButton.disabled = state.backtestRetryRequestPending;
      retryButton.textContent = state.backtestRetryRequestPending ? "正在重试…" : "重试本次提交";
    }
    if (task) {
      state.backtestLatestTask = task;
      updateBacktestHistoryTaskRow(task);
    }
  }

  function showBacktestSubmissionRecovery(submission) {
    submission.not_found_confirmed = true;
    saveBacktestSubmission(submission);
    const banner = $("bt-task-progress");
    const title = $("bt-task-progress-title");
    const status = $("bt-task-progress-status");
    const detail = $("bt-task-progress-detail");
    const stopButton = $("bt-task-stop");
    const retryButton = $("bt-task-retry");
    const bar = $("bt-task-progress-bar");
    const valueNode = $("bt-task-progress-value");
    if (valueNode) valueNode.textContent = "等待进度";
    if (banner) {
      banner.hidden = false;
      banner.dataset.running = "true";
    }
    if (title) title.textContent = submission.label || "回测任务";
    if (status) status.textContent = "尚未确认服务端收到本次请求";
    if (detail) detail.textContent = "仍在查找本次运行；可重试原提交，继续使用相同运行编号。";
    if (bar) {
      bar.style.width = "";
      if (bar.classList) bar.classList.add("is-indeterminate");
    }
    if (stopButton) stopButton.hidden = true;
    if (retryButton) {
      retryButton.hidden = !submission.request;
      retryButton.disabled = state.backtestRetryRequestPending;
      retryButton.textContent = state.backtestRetryRequestPending ? "正在重试…" : "重试本次提交";
    }
  }

  async function retryUnconfirmedBacktestSubmission() {
    if (state.backtestRetryRequestPromise) return state.backtestRetryRequestPromise;
    const submission = state.backtestTaskSubmission || readBacktestSubmission();
    if (!submission || !submission.request || !submission.not_found_confirmed) {
      throw new Error("没有可重试的本次提交。");
    }
    state.backtestTaskSubmission = submission;
    state.backtestRetryRequestPending = true;
    showBacktestSubmissionRecovery(submission);
    const request = Promise.resolve().then(() => api(submission.request.endpoint, {
      method: "POST", body: submission.request.body, timeout: 30000,
    })).then((accepted) => {
      if (accepted && accepted.task_id && String(accepted.task_id).toLowerCase() !== submission.task_id) {
        throw new Error("服务返回的任务编号与本次运行不匹配；请稍后再试。");
      }
      return accepted;
    }).catch((error) => {
      if (typeof showError === "function") showError("bt-error", error, "重试失败");
      throw error;
    }).finally(() => {
      if (state.backtestRetryRequestPromise === request) {
        state.backtestRetryRequestPromise = null;
        state.backtestRetryRequestPending = false;
        if (readBacktestSubmission()?.task_id === submission.task_id) showBacktestSubmissionRecovery(submission);
      }
    });
    state.backtestRetryRequestPromise = request;
    return request;
  }

  async function waitForBacktestTask(submission) {
    let task = null;
    let historyLoaded = false;
    const taskUrl = `/tasks/${encodeURIComponent(submission.task_id)}`;
    while (true) {
      try {
        task = await api(taskUrl, { timeout: 15000 });
      } catch (error) {
        const status = Number(error && error.status || 0);
        if (status !== 0 && status !== 404 && status !== 408 && status !== 429 && status < 500) throw error;
        if (status === 404 && submission.request) showBacktestSubmissionRecovery(submission);
        else updateBacktestTaskProgress(task, submission, "连接暂时中断，正在继续查看任务");
        await sleep(1200);
        continue;
      }
      if (submission.request) {
        delete submission.request;
        delete submission.not_found_confirmed;
        saveBacktestSubmission(submission);
      }
      if (!historyLoaded) {
        historyLoaded = true;
        await loadHistory({ silent: true, force: true });
      }
      const newer = state.backtestLatestTask;
      if (newer && newer.task_id === submission.task_id &&
          ["succeeded", "failed", "interrupted"].includes(String(newer.status)) &&
          !["succeeded", "failed", "interrupted"].includes(String(task.status))) {
        task = Object.assign({}, task, newer, {
          progress: Object.assign({}, task.progress || {}, newer.progress || {}),
        });
      }
      if (submission.cancel_requested && task.status === "running" &&
          !/正在停止/.test(String(task.progress && task.progress.message || ""))) {
        task = Object.assign({}, task, {
          progress: Object.assign({}, task.progress || {}, { message: "正在停止，等待当前计算步骤结束" }),
        });
      }
      updateBacktestTaskProgress(task, submission);
      const status = String(task && task.status || "");
      if (status === "failed" || status === "interrupted") {
        const code = backtestTaskCancelCode(task);
        const error = task && task.error && task.error.message;
        clearBacktestSubmission(submission.task_id);
        await loadHistory({ silent: true, force: true });
        const terminalError = new Error(code === "user_cancelled" ? (error || "已停止")
          : status === "interrupted" ? (error || "运行被中断") : (error || "回测运行失败"));
        terminalError.code = code || (status === "interrupted" ? "owner_interrupted" : "task_failed");
        throw terminalError;
      }
      if (status === "succeeded") {
        const refs = [task.result_ref, task.legacy_ref];
        let resultId = "";
        for (const ref of refs) {
          if (ref && (ref.kind === "backtest" || !ref.kind) && ref.id) { resultId = String(ref.id); break; }
        }
        if (!resultId && task.backtest_id) resultId = String(task.backtest_id);
        if (!resultId) {
          updateBacktestTaskProgress(task, submission, "任务已结束，正在等待结果编号");
          await sleep(1000);
          continue;
        }
        while (true) {
          try {
            const record = await api(`/backtests/${encodeURIComponent(resultId)}?workspace=true`, { timeout: 30000 });
            if (!record || !record.result || typeof record.result !== "object") {
              throw Object.assign(new Error("回测结果仍在保存，正在继续读取"), { status: 404 });
            }
            clearBacktestSubmission(submission.task_id);
            updateBacktestTaskProgress(task, submission);
            await loadHistory({ silent: true, force: true });
            return record;
          } catch (error) {
            const readStatus = Number(error && error.status || 0);
            if (readStatus !== 0 && readStatus !== 404 && readStatus !== 408 && readStatus !== 429 && readStatus < 500) throw error;
            updateBacktestTaskProgress(task, submission, "结果正在保存，稍后继续读取");
            await sleep(1200);
          }
        }
      }
      await sleep(1000);
    }
  }

  async function startBacktestTask(endpoint, body, options = {}) {
    if (state.backtestTaskPromise) {
      if (options.resume) return state.backtestTaskPromise;
      throw new Error("已有回测任务正在运行，请等待当前任务结束后再提交。");
    }
    const existing = readBacktestSubmission();
    if (!existing && options.resume) return null;
    if (existing && !options.resume) {
      state.backtestTaskSubmission = existing;
      resumePendingBacktestTask().catch(() => {});
      throw new Error("已有回测任务正在恢复，请等待当前任务结束后再提交。");
    }
    const submission = existing || newBacktestSubmission(options);
    state.backtestTaskSubmission = submission;
    if (!state.backtestLatestTask || state.backtestLatestTask.task_id !== submission.task_id) state.backtestLatestTask = null;
    if (!existing) {
      const requestBody = Object.assign({}, body || {}, {
        background: true,
        submission_id: submission.submission_id,
      });
      if (endpoint === "/backtest/run") requestBody.persist = true;
      submission.request = { endpoint, body: requestBody };
      saveBacktestSubmission(submission);
    }
    updateBacktestTaskProgress(state.backtestLatestTask, submission);
    const taskPromise = (async () => {
      if (!existing) {
        let accepted;
        try {
          accepted = await api(submission.request.endpoint, { method: "POST", body: submission.request.body, timeout: 30000 });
        } catch (error) {
          const status = Number(error && error.status || 0);
          if (status !== 0 && status !== 408 && status !== 429 && status < 500) {
            clearBacktestSubmission(submission.task_id);
            updateBacktestTaskProgress({ status: "failed", error: { message: error.message } }, submission);
            throw error;
          }
          updateBacktestTaskProgress(null, submission, "提交响应未收到，正在按本次编号查找任务");
        }
        if (accepted && accepted.task_id && String(accepted.task_id).toLowerCase() !== submission.task_id) {
          throw new Error("服务返回的任务编号与本次运行不匹配；请保留页面并联系管理员检查任务状态。");
        }
      }
      return waitForBacktestTask(submission);
    })();
    state.backtestTaskPromise = taskPromise;
    try {
      return await taskPromise;
    } finally {
      if (state.backtestTaskPromise === taskPromise) state.backtestTaskPromise = null;
    }
  }

  async function resumePendingBacktestTask() {
    const submission = readBacktestSubmission();
    if (!submission) return null;
    state.backtestTaskSubmission = submission;
    return startBacktestTask(null, null, { resume: true });
  }

  async function cancelBacktestTask(taskId) {
    const id = String(taskId || state.backtestTaskSubmission && state.backtestTaskSubmission.task_id ||
      state.backtestLatestTask && state.backtestLatestTask.task_id || "");
    if (!id) return null;
    if (state.backtestCancelTaskId === id && state.backtestCancelRequestPromise) return state.backtestCancelRequestPromise;
    const pending = state.backtestTaskSubmission && state.backtestTaskSubmission.task_id === id
      ? state.backtestTaskSubmission
      : readBacktestSubmission() && readBacktestSubmission().task_id === id ? readBacktestSubmission()
        : { task_id: id, origin: "history", label: "回测任务", started_at: Date.now() };
    const latestForId = state.backtestLatestTask && state.backtestLatestTask.task_id === id ? state.backtestLatestTask : null;
    if (pending.cancel_requested || /正在停止/.test(String(latestForId && latestForId.progress && latestForId.progress.message || ""))) {
      return { task_id: id, status: "running", cancel_requested: true };
    }
    state.backtestCancelTaskId = id;
    state.backtestCancelRequestPending = true;
    const hasCurrentTask = state.backtestTaskSubmission && state.backtestTaskSubmission.task_id === id;
    const currentTask = state.backtestLatestTask && state.backtestLatestTask.task_id === id ? state.backtestLatestTask : null;
    if (hasCurrentTask || currentTask) updateBacktestTaskProgress(currentTask, pending);
    else updateBacktestHistoryStopButton(id, true, "正在请求…");
    const request = Promise.resolve().then(() => api(`/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST", timeout: 15000 }))
      .then((result) => {
        if (result && result.status === "running" && result.cancel_requested) {
          pending.cancel_requested = true;
          if (state.backtestTaskSubmission && state.backtestTaskSubmission.task_id === id) saveBacktestSubmission(pending);
          const current = state.backtestLatestTask && state.backtestLatestTask.task_id === id ? state.backtestLatestTask : {};
          const progress = Object.assign({}, current.progress || {}, result.progress || {}, {
            message: result.progress && result.progress.message || "正在停止，等待当前计算步骤结束",
          });
          const updated = Object.assign({}, current, result, { task_id: id, progress });
          state.backtestLatestTask = updated;
          updateBacktestTaskProgress(updated, pending);
          return result;
        }
        if (result && ["succeeded", "failed", "interrupted"].includes(result.status)) {
          const current = state.backtestLatestTask && state.backtestLatestTask.task_id === id ? state.backtestLatestTask : {};
          const merged = Object.assign({}, current, result, {
            task_id: id,
            progress: Object.assign({}, current.progress || {}, result.progress || {}),
          });
          if (merged.status === "interrupted" && !backtestTaskCancelCode(merged)) {
            merged.error = { code: "user_cancelled", message: "已停止" };
          }
          state.backtestLatestTask = merged;
          updateBacktestTaskProgress(merged, pending);
          updateBacktestHistoryTaskRow(merged);
          return result;
        }
        return result;
      })
      .catch((error) => {
        if (typeof showError === "function") showError("bt-error", error, "停止失败");
        const latest = state.backtestLatestTask && state.backtestLatestTask.task_id === id ? state.backtestLatestTask : null;
        if (hasCurrentTask || latest) updateBacktestTaskProgress(latest, pending);
        else updateBacktestHistoryStopButton(id, false, "停止");
        throw error;
      })
      .finally(() => {
        if (state.backtestCancelTaskId === id) {
          state.backtestCancelRequestPending = false;
          state.backtestCancelRequestPromise = null;
          state.backtestCancelTaskId = null;
          const latest = state.backtestLatestTask && state.backtestLatestTask.task_id === id ? state.backtestLatestTask : null;
          if (hasCurrentTask || latest) updateBacktestTaskProgress(latest, pending);
          else updateBacktestHistoryStopButton(id, false, "停止");
        }
      });
    state.backtestCancelRequestPromise = request;
    try {
      const result = await request;
      if (!state.backtestTaskPromise && result && result.status === "running" && result.cancel_requested) {
        const watches = state.backtestHistoryTaskWatches || (state.backtestHistoryTaskWatches = new Set());
        if (!watches.has(id)) {
          watches.add(id);
          waitForBacktestTask(pending).catch(() => {}).finally(() => watches.delete(id));
        }
      }
      return result;
    } finally {
      if (state.backtestCancelTaskId === id) {
        state.backtestCancelRequestPending = false;
        state.backtestCancelRequestPromise = null;
        state.backtestCancelTaskId = null;
        const latest = state.backtestLatestTask && state.backtestLatestTask.task_id === id ? state.backtestLatestTask : null;
        if (!(state.backtestTaskSubmission && state.backtestTaskSubmission.task_id === id) && !latest) {
          updateBacktestHistoryStopButton(id, false, "停止");
        }
      }
    }
  }

  function historyFilterText() {
    const input = $("history-filter");
    return input && input.value ? input.value.trim().toLowerCase() : "";
  }

  function matchesHistoryFilter(record) {
    const query = historyFilterText();
    if (!query) return true;
    const snapshot = record && record.input_snapshot && typeof record.input_snapshot === "object"
      ? record.input_snapshot
      : {};
    const haystack = [
      record && record.strategy_name,
      strategyLabel(record.strategy_name || snapshot.strategy_name),
      record.note,
      record.created_at,
      fmtDate(record.scope?.start_date),
      fmtDate(record.scope?.end_date),
      snapshot.strategy_name,
      JSON.stringify(snapshot.params || {}),
      snapshot.start_date,
      snapshot.end_date,
      scopeLabel(record && record.scope),
      record && record.backtest_id,
      record && record.task_id,
    ].filter(Boolean).join(" ").toLowerCase();
    return haystack.includes(query);
  }

  function mergeBacktestHistory(records, tasks) {
    const recordList = Array.isArray(records) ? records : [];
    const taskList = Array.isArray(tasks) ? tasks : [];
    const recordById = new Map(recordList.map((record) => [String(record.backtest_id || ""), record]));
    const matchedRecordIds = new Set();
    const entries = [];
    for (const task of taskList) {
      const references = [task.result_ref, task.legacy_ref];
      const validReferences = references.filter((item) => item && (!item.kind || item.kind === "backtest") && item.id);
      const reference = validReferences.find((item) => recordById.has(String(item.id))) || validReferences[0];
      const id = reference ? String(reference.id) : "";
      const record = id ? recordById.get(id) || null : null;
      if (record) matchedRecordIds.add(id);
      entries.push({ record, task });
    }
    for (const record of recordList) {
      const id = String(record.backtest_id || "");
      if (!matchedRecordIds.has(id)) entries.push({ record, task: null });
    }
    return entries;
  }

  function historyTaskStatus(task) {
    const code = backtestTaskCancelCode(task);
    if (code === "user_cancelled") return "已停止";
    if (String(task && task.status) === "interrupted") return "运行被中断";
    return String(task && task.status || "unknown");
  }

  function backtestRecordIsSuccessful(record) {
    if (!record || typeof record !== "object") return false;
    const status = String(record.status || "").toLowerCase();
    if (["failed", "interrupted"].includes(status) ||
        (record.error && ["user_cancelled", "owner_interrupted"].includes(record.error.code || record.error.type))) return false;
    return ["success", "succeeded"].includes(status) || Boolean(record.result && typeof record.result === "object");
  }

  function backtestEntryUsesTaskRow(entry) {
    if (!entry || !entry.task) return false;
    const record = entry.record;
    return !record || (!record.result && !backtestRecordIsSuccessful(record));
  }

  function backtestTaskInputSnapshot(task) {
    const input = task && task.input_snapshot && typeof task.input_snapshot === "object" ? task.input_snapshot : {};
    const submission = input.submission && typeof input.submission === "object" ? input.submission : {};
    const fullSnapshot = backtestTaskRequestSnapshot(task);
    const wrapped = [submission.payload, submission.request, submission.entry, input.request, input.effective_request]
      .find((value) => value && typeof value === "object" && !Array.isArray(value)) || input;
    const fallbackRequest = wrapped.body && typeof wrapped.body === "object" ? wrapped.body
      : wrapped.request && typeof wrapped.request === "object" ? wrapped.request
        : wrapped.payload && typeof wrapped.payload === "object" ? wrapped.payload : wrapped;
    const request = fullSnapshot && (fullSnapshot.request || fullSnapshot.effective_request) || fallbackRequest;
    const strategy = request.strategy || request.strategy_name || input.strategy_name || "";
    const strategyName = strategy && typeof strategy === "object"
      ? strategy.name || strategy.key || strategy.label || "回测" : String(strategy || "回测");
    return {
      request_snapshot: fullSnapshot,
      request,
      strategy_name: strategyName,
      params: strategy && typeof strategy === "object" && strategy.params && typeof strategy.params === "object"
        ? strategy.params : request.params && typeof request.params === "object" ? request.params
          : input.params && typeof input.params === "object" ? input.params : {},
      universe: request.universe ?? input.universe ?? [],
      start_date: request.start_date || input.start_date || "",
      end_date: request.end_date || input.end_date || "",
      initial_cash: request.initial_cash ?? input.initial_cash,
      adjust: request.adjust,
    };
  }

  function backtestTaskRequestSnapshot(task) {
    const input = task && task.input_snapshot && typeof task.input_snapshot === "object" ? task.input_snapshot : {};
    const submission = input.submission && typeof input.submission === "object" ? input.submission : {};
    const candidates = [input.request_snapshot, submission.request_snapshot, submission.payload && submission.payload.request_snapshot];
    return candidates.find((value) => value && typeof value === "object" && !Array.isArray(value)) || null;
  }

  function backtestSnapshotPolicy(record) {
    const snapshot = record && record.request_snapshot && typeof record.request_snapshot === "object"
      ? record.request_snapshot : {};
    const request = snapshot.request || snapshot.effective_request || {};
    const resultPolicy = record && record.result && record.result.payload && record.result.payload.execution_policy;
    const candidates = [snapshot.policy && snapshot.policy.value, request.execution_policy, resultPolicy];
    return candidates.find((value) => value && typeof value === "object" && !Array.isArray(value)) || null;
  }

  function backtestPolicyIsSupported(policy) {
    if (!policy || policy.schema_version !== 2 || !Array.isArray(policy.books)) return false;
    try {
      engineEnvironmentFromPolicy(policy);
      return true;
    } catch (_) {
      return false;
    }
  }

  function updateBacktestHistoryTaskRow(task) {
    if (typeof document === "undefined" || !document.querySelectorAll || !task) return;
    const taskId = String(task.task_id || "");
    if (!taskId) return;
    for (const row of document.querySelectorAll("#history-body tr")) {
      if (row.dataset.taskId !== taskId) continue;
      const statusCell = row.querySelector("[data-history-status]");
      if (statusCell) statusCell.innerHTML = statusBadge(historyTaskStatus(task));
      const stopButton = row.querySelector("[data-task-cancel]");
      if (stopButton) {
        const active = ["queued", "running"].includes(String(task.status));
        const stopping = /正在停止/.test(String(task.progress && task.progress.message || ""));
        stopButton.hidden = !active;
        stopButton.disabled = !active || stopping;
        stopButton.textContent = stopping ? "正在停止…" : "停止";
      }
    }
  }

  function updateBacktestHistoryStopButton(taskId, disabled, text) {
    if (typeof document === "undefined" || !document.querySelectorAll) return;
    for (const row of document.querySelectorAll("#history-body tr")) {
      if (row.dataset.taskId !== String(taskId)) continue;
      const button = row.querySelector("[data-task-cancel]");
      if (button) {
        button.disabled = Boolean(disabled);
        button.textContent = text || (disabled ? "正在请求…" : "停止");
      }
    }
  }

  function backtestTaskRow(task, record = null) {
    const snapshot = backtestTaskInputSnapshot(task);
    const strategy = snapshot.strategy_name || "回测";
    const taskId = String(task.task_id || "");
    const active = ["queued", "running"].includes(String(task.status));
    const reusable = Boolean(snapshot.request_snapshot && (snapshot.request_snapshot.request || snapshot.request_snapshot.effective_request) ||
      snapshot.request && typeof snapshot.request === "object" && snapshot.request.strategy);
    const stopping = /正在停止/.test(String(task.progress && task.progress.message || "")) ||
      Boolean(state.backtestTaskSubmission && state.backtestTaskSubmission.task_id === taskId && state.backtestTaskSubmission.cancel_requested);
    return `<tr class="history-task-row" data-task-id="${escapeHtml(taskId)}">
      <td></td><td></td>
      <td title="${escapeHtml(taskId)}">${escapeHtml(strategyLabel(strategy))}<small>${escapeHtml(shortId(record && record.backtest_id || taskId))} · ${escapeHtml(fmtDateTime(task.created_at))}</small></td>
      <td>${escapeHtml(fmtDate(snapshot.start_date))}<small>${escapeHtml(fmtDate(snapshot.end_date))}</small></td>
      <td class="num">—</td><td class="num">—</td><td class="num">—</td><td class="num">—</td>
      <td data-history-status>${statusBadge(historyTaskStatus(task))}</td>
      <td>${active ? `<button class="btn btn-ghost btn-sm" type="button" data-task-cancel="${escapeHtml(taskId)}"${stopping ? " disabled" : ""}>${stopping ? "正在停止…" : "停止"}</button>` : reusable ? `<button class="btn btn-ghost btn-sm" type="button" data-history-task-reuse="${escapeHtml(taskId)}">复用参数</button>` : ""}</td>
    </tr>`;
  }

  function backtestRecordRow(record, task = null) {
    const id = String(record.backtest_id || "");
    const cancelled = String(record.status) === "failed" && record.error && ["user_cancelled"].includes(record.error.code || record.error.type);
    const interrupted = String(record.status) === "interrupted" || record.error && ["owner_interrupted"].includes(record.error.code || record.error.type);
    const status = cancelled ? "已停止" : interrupted ? "运行被中断" : task && task.status || record.status;
    const showMetrics = !cancelled && !interrupted && backtestRecordIsSuccessful(record);
    const total = showMetrics ? fmtPct(record.total_return) : "—";
    const drawdown = showMetrics && isNum(record.max_drawdown) ? fmtPct(-Math.abs(record.max_drawdown)) : "—";
    const taskIdAttr = task && task.task_id ? ` data-task-id="${escapeHtml(task.task_id)}"` : "";
    const taskActive = task && ["queued", "running"].includes(String(task.status));
    const selected = id === state.selectedHistoryId;
    const taskStopping = taskActive && (/正在停止/.test(String(task.progress && task.progress.message || "")) ||
      Boolean(state.backtestTaskSubmission && state.backtestTaskSubmission.task_id === task.task_id && state.backtestTaskSubmission.cancel_requested));
    return `<tr data-backtest-id="${escapeHtml(id)}"${taskIdAttr} data-clickable="true" tabindex="0"${selected ? ' class="is-selected"' : ""}>
      <td><input class="history-compare-check" type="checkbox" value="${escapeHtml(id)}" aria-label="选择 ${escapeHtml(id)} 参与比较或复现"${state.historySelection?.has(id) ? " checked" : ""}${showMetrics ? "" : " disabled"}></td>
      <td><button class="experiment-star" type="button" data-history-star="${escapeHtml(id)}" aria-label="收藏 ${escapeHtml(shortId(id))}" aria-pressed="${Boolean(record.favorite)}">${record.favorite ? "★" : "☆"}</button></td>
      <td title="${escapeHtml(id)}"><strong>${escapeHtml(strategyLabel(record.strategy_name))}</strong><small>${escapeHtml(shortId(id))} · ${escapeHtml(fmtDateTime(record.created_at))}</small>${record.note ? `<small class="experiment-note" title="${escapeHtml(record.note)}">${escapeHtml(record.note)}</small>` : ""}</td>
      <td>${escapeHtml(fmtDate(record.scope?.start_date))}<small>${escapeHtml(fmtDate(record.scope?.end_date))}</small></td>
      <td class="num ${record.cagr > 0 ? "up" : record.cagr < 0 ? "down" : ""}">${showMetrics ? escapeHtml(fmtPct(record.cagr)) : "—"}</td>
      <td class="num ${isNum(record.total_return) ? (record.total_return > 0 ? "up" : record.total_return < 0 ? "down" : "") : ""}">${escapeHtml(total)}</td>
      <td class="num ${isNum(record.max_drawdown) ? "bad" : ""}">${escapeHtml(drawdown)}</td>
      <td class="num">${showMetrics && isNum(record.sharpe) ? record.sharpe.toFixed(2) : "—"}</td>
      <td data-history-status>${statusBadge(status)}</td>
      <td>${taskActive ? `<button class="btn btn-ghost btn-sm" type="button" data-task-cancel="${escapeHtml(task.task_id)}"${taskStopping ? " disabled" : ""}>${taskStopping ? "正在停止…" : "停止"}</button>` : `<button class="btn btn-ghost btn-sm" type="button" data-history-reuse="${escapeHtml(id)}">复用参数</button>`}
      <button class="btn btn-ghost btn-sm" type="button" data-history-note="${escapeHtml(id)}">备注</button></td>
    </tr>`;
  }

  function historyStrategyName(entry) {
    return entry.record?.strategy_name || backtestTaskInputSnapshot(entry.task).strategy_name;
  }

  function renderExperimentHistory() {
    const strategy = $("history-strategy").value;
    const favorite = $("history-favorites").checked;
    const sort = $("history-sort").value;
    const query = historyFilterText();
    const entries = (state.historyEntries || []).filter(entry => {
      if (favorite && !entry.record?.favorite) return false;
      if (strategy && strategy !== historyStrategyName(entry)) return false;
      return !query || matchesHistoryFilter({
        ...entry.record, task_id: entry.task?.task_id,
        input_snapshot: entry.record?.input_snapshot || backtestTaskInputSnapshot(entry.task),
      });
    });
    const metric = entry => {
      const value = entry.record?.[sort];
      if (!isNum(value)) return -Infinity;
      return sort === "max_drawdown" ? -Math.abs(value) : value;
    };
    const created = entry => entry.record?.created_at || entry.task?.created_at || "";
    entries.sort((a, b) => (sort === "created_at" ? 0 : metric(b) - metric(a)) || created(b).localeCompare(created(a)));
    const pageSize = 25;
    const pages = Math.max(1, Math.ceil(entries.length / pageSize));
    state.historyPage = Math.min(pages, Math.max(1, state.historyPage || 1));
    const offset = (state.historyPage - 1) * pageSize;
    $("history-body").innerHTML = entries.slice(offset, offset + pageSize).map(entry => backtestEntryUsesTaskRow(entry)
      ? backtestTaskRow(entry.task, entry.record) : backtestRecordRow(entry.record, entry.task)).join("");
    $("history-table").hidden = !entries.length;
    $("history-empty").hidden = Boolean(entries.length);
    $("history-empty").textContent = state.historyEntries?.length ? "没有匹配的记录，可更换筛选条件" : "暂无运行记录";
    $("history-pages").hidden = pages < 2;
    $("history-page").textContent = `第 ${state.historyPage} / ${pages} 页`;
    $("history-previous").disabled = state.historyPage === 1;
    $("history-next").disabled = state.historyPage === pages;
    $("history-hint").hidden = false;
    $("history-hint").textContent = `${entries.length} 条记录`;
    renderHistorySelection();
  }

  function renderHistorySelection() {
    const ids = Array.from(state.historySelection);
    $("history-picked").innerHTML = ids.map(id =>
      `<button type="button" class="btn btn-ghost btn-sm" data-unpick="${escapeHtml(id)}" aria-label="移除 ${escapeHtml(shortId(id))}">${escapeHtml(shortId(id))} ×</button>`
    ).join("");
    $("history-clear").hidden = !ids.length;
    $("history-compare").disabled = !ids.length;
    $("history-compare").textContent = ids.length === 1 ? "检查复现" : ids.length ? `对比选中 (${ids.length})` : "对比选中";
    window.QBWConsolidation?.historyChanged?.();
  }

  async function saveHistoryAnnotation(id, changes) {
    const record = state.historyRecords.get(id);
    const annotation = await api(`/backtests/${encodeURIComponent(id)}/annotation`, {
      method: "PUT", body: { favorite: record.favorite, note: record.note, ...changes },
    });
    Object.assign(state.historyRecords.get(id), annotation);
    renderExperimentHistory();
  }

  async function editHistoryAnnotation(button) {
    const id = button.dataset.historyStar || button.dataset.historyNote;
    const record = state.historyRecords.get(id);
    if (button.dataset.historyStar) {
      button.disabled = true;
      try { await saveHistoryAnnotation(id, { favorite: !record.favorite }); }
      catch (error) { button.disabled = false; toast(errorDetail(error), "warn"); }
      return;
    }
    $("history-note-title").textContent = `${strategyLabel(record.strategy_name)} · ${shortId(id)}`;
    $("history-note-form").dataset.id = id;
    $("history-note-input").value = record.note;
    $("history-note-error").hidden = true;
    $("history-note-dialog").showModal();
  }

  function bindExperimentHistory() {
    state.historySelection = new Set();
    for (const id of ["history-filter", "history-strategy", "history-sort", "history-favorites"]) {
      $(id).addEventListener(id === "history-filter" ? "input" : "change", () => {
        state.historyPage = 1;
        renderExperimentHistory();
      });
    }
    for (const [id, step] of [["history-previous", -1], ["history-next", 1]]) {
      $(id).addEventListener("click", () => {
        state.historyPage += step;
        renderExperimentHistory();
        $("bt-history-panel").scrollIntoView({ block: "start" });
      });
    }
    $("history-body").addEventListener("change", ({ target }) => {
      if (!target.matches(".history-compare-check")) return;
      if (target.checked && state.historySelection.size >= 5) {
        target.checked = false;
        toast("一次最多对比 5 条记录", "warn");
        return;
      }
      if (target.checked) state.historySelection.add(target.value);
      else state.historySelection.delete(target.value);
      renderHistorySelection();
    });
    $("history-picked").addEventListener("click", ({ target }) => {
      state.historySelection.delete(target.dataset.unpick);
      renderExperimentHistory();
    });
    $("history-clear").addEventListener("click", () => {
      state.historySelection.clear();
      renderExperimentHistory();
    });
    $("history-compare").addEventListener("click", () => {
      window.showBacktestTab("compare");
      $(state.historySelection.size === 1 ? "con-replay-check" : "con-compare-run").click();
    });
    $("history-note-cancel").addEventListener("click", () => $("history-note-dialog").close());
    $("history-note-form").addEventListener("submit", async event => {
      event.preventDefault();
      try {
        await saveHistoryAnnotation(event.currentTarget.dataset.id, { note: $("history-note-input").value });
        $("history-note-dialog").close();
      } catch (error) { showError("history-note-error", error, "备注保存失败"); }
    });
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
      const resultRequest = api("/backtests?workspace=true");
      const taskRequest = api("/tasks?kind=backtest&limit=100").catch(() => ({ tasks: [] }));
      const [data, taskData] = await Promise.all([resultRequest, taskRequest]);
      const records = Array.isArray(data) ? data : [];
      const tasks = Array.isArray(taskData && taskData.tasks) ? taskData.tasks : [];
      state.backtestHistoryTasks = Object.create(null);
      for (const task of tasks) {
        if (task && task.task_id) state.backtestHistoryTasks[String(task.task_id)] = task;
      }
      state.historyEntries = mergeBacktestHistory(records, tasks);
      state.historyRecords = new Map(records.map(record => [record.backtest_id, record]));
      state.historySelection = new Set([...state.historySelection].filter(id => backtestRecordIsSuccessful(state.historyRecords.get(id))));
      const strategy = $("history-strategy");
      const previous = strategy.value;
      const names = [...new Set(state.historyEntries.map(historyStrategyName).filter(Boolean))];
      strategy.innerHTML = '<option value="">全部策略</option>' + names.map(name =>
        `<option value="${escapeHtml(name)}">${escapeHtml(strategyLabel(name))}</option>`).join("");
      if (names.includes(previous)) strategy.value = previous;
      state.historyLoaded = true;
      renderExperimentHistory();
      if (state.historyPoll) window.clearTimeout(state.historyPoll);
      state.historyPoll = null;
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
      const record = await api(`/backtests/${encodeURIComponent(backtestId)}?workspace=true`);
      window.QBWConsolidation?.backtestRecordOpened?.(record);
      state.selectedHistoryId = backtestId;
      document.querySelectorAll("#history-body tr").forEach((row) => {
        row.classList.toggle("is-selected", row.dataset.backtestId === backtestId);
      });
      if (record.status === "failed") {
        const code = record.error && (record.error.code || record.error.type);
        if (code === "user_cancelled") throw new Error("该次运行已停止；运行快照仍可复用参数。");
        const message =
          (record.error && record.error.message) || "该次运行状态为 failed，后端没有保存结果。";
        throw new Error(message);
      }
      if (record.status === "interrupted") {
        throw new Error(record.error && record.error.code === "owner_interrupted" ? "运行被中断；没有可展示的部分结果。" : "运行已中断；没有可展示的部分结果。");
      }
      if (!record.result) {
        throw new Error("该次运行没有 result 字段，可能仍在运行或已被清理。");
      }
      renderBacktestResult(Object.assign({}, record.result, { backtest_id: record.backtest_id, status: record.status, request_snapshot: record.request_snapshot }));
    } catch (error) {
      showError("bt-error", error, "载入历史结果失败");
    }
  }

  async function reuseHistoryRecord(backtestId) {
    hideError("bt-error");
    try {
      if (!state.strategiesLoaded || state.strategiesLoadingPromise) await loadStrategies();
      const record = await api(`/backtests/${encodeURIComponent(backtestId)}?workspace=true`);
      rehydrateBacktestSnapshot(record, shortId(backtestId));
    } catch (error) {
      showError("bt-error", error, "复用历史参数失败");
    }
  }

  async function reuseHistoryTask(taskId) {
    hideError("bt-error");
    try {
      if (!state.strategiesLoaded || state.strategiesLoadingPromise) await loadStrategies();
      const task = state.backtestHistoryTasks && state.backtestHistoryTasks[String(taskId)] || await api(`/tasks/${encodeURIComponent(taskId)}`);
      const snapshot = backtestTaskRequestSnapshot(task);
      const summary = backtestTaskInputSnapshot(task);
      const request = snapshot && (snapshot.request || snapshot.effective_request) || summary.request;
      if (!request || typeof request !== "object") throw new Error("任务没有可复用的回测请求快照；仍可查看当前历史状态。");
      const record = {
        strategy_name: summary.strategy_name,
        request_snapshot: snapshot || { request },
      };
      rehydrateBacktestSnapshot(record, shortId(taskId));
    } catch (error) {
      showError("bt-error", error, "复用历史参数失败");
    }
  }

  function rehydrateBacktestSnapshot(record, label) {
    const snapshot = record && record.request_snapshot && typeof record.request_snapshot === "object"
      ? record.request_snapshot : null;
    const request = snapshot && (snapshot.request || snapshot.effective_request);
    if (!request || typeof request !== "object") {
      throw new Error("没有可复用的回测快照；这条旧历史仍可查看结果，但不能恢复运行参数。");
    }
    const strategyRequest = request.strategy && typeof request.strategy === "object" ? request.strategy : {};
    const strategyName = String(strategyRequest.name || strategyRequest.key || request.strategy_name || record.strategy_name || "");
    const strategy = state.strategies.find((item) => item.name === strategyName);
    if (!strategy) throw new Error(`历史策略 ${strategyName || "未知"} 当前不可用；历史结果仍可查看。`);

    saveBacktestParamsDraft();
    $("bt-strategy").value = strategyName;
    activateBacktestParams(strategyName);
    state.universeActiveKey = universeDraftKey(strategy);
    const params = compatibleStrategyParams(strategyRequest.params || request.params || {}, strategy);
    state.backtestParamValuesDrafts = state.backtestParamValuesDrafts || Object.create(null);
    state.backtestParamValuesDrafts[strategyName] = params;
    const visibleKeys = new Set(strategyParamFields(strategy.params, strategy.ui, strategy).map((field) => field.key));
    const jsonParams = Object.fromEntries(Object.entries(params).filter(([key]) => !visibleKeys.has(key)));
    state.backtestParamsDrafts[strategyName] = JSON.stringify(jsonParams, null, 2);
    renderStrategyParams();
    applyUniverseMode();
    updateStrategyDescription();
    const paramsJson = $("bt-params-json");
    if (paramsJson) paramsJson.value = state.backtestParamsDrafts[strategyName];

    let universe = request.universe;
    if (!Array.isArray(universe)) universe = strategyRequest.universe;
    if (!Array.isArray(universe) && record.scope && Array.isArray(record.scope.assets)) universe = record.scope.assets;
    const universeText = Array.isArray(universe)
      ? universe.map(asset => typeof asset === "string" ? asset : `${asset.asset_type}:${asset.code}`).join(",") : "";
    const assetInput = $("bt-asset");
    if (assetInput) {
      assetInput.value = universeText;
      state.universeDrafts[strategyName] = universeText;
      applyUniverseMode();
    }
    $("bt-start").value = request.start_date || request.start || "";
    $("bt-end").value = request.end_date || request.end || "";
    $("bt-initial-cash").value = request.initial_cash ?? "";
    $("bt-adjust").value = request.adjust || "default";

    const policy = backtestSnapshotPolicy(record);
    if (policy && backtestPolicyIsSupported(policy)) {
      const environment = engineEnvironmentFromPolicy(policy);
      const feeMode = environment.fee_schedule.length ? "schedule" : "basic";
      state.backtestEnvironmentCurrent = environment;
      state.backtestEngineDraft = environment;
      state.backtestEngineTouched = { "*": true };
      state.backtestFeeModeDraft = feeMode;
      state.backtestEngineEnvironmentInvalid = false;
      state.backtestHistoryPolicyForMigration = { strategyKey: strategyName, policy };
      state.backtestEngineNotice = "";
      setBacktestEngineForm(environment, feeMode);
    } else {
      state.backtestEngineDraft = null;
      state.backtestEnvironmentCurrent = null;
      state.backtestEngineTouched = Object.create(null);
      state.backtestFeeModeDraft = null;
      state.backtestEngineEnvironmentInvalid = true;
      state.backtestHistoryPolicyForMigration = null;
      state.backtestEngineNotice = policy
        ? "历史执行环境包含未知模型或缺失字段，无法完整恢复。请显式载入统一默认后再运行。"
        : "历史记录未保存完整执行环境，无法复用运行设置。请显式载入统一默认后再运行。";
      clearEngineEnvironmentForm("bt");
      const status = $("bt-engine-status");
      if (status) status.textContent = state.backtestEngineNotice;
      const run = $("bt-run");
      if (run) run.disabled = true;
    }
    state.backtestPreviewHash = null;
    state.backtestPreviewPolicy = null;
    const savedSourceHash = String(snapshot.strategy && snapshot.strategy.source_hash || strategyRequest.source_hash || request.source_hash || "");
    const notice = policy && backtestPolicyIsSupported(policy)
      ? "正在验证已保存的历史环境"
      : state.backtestEngineNotice;
    toast("已载入 " + label + " 的通用设置与策略参数。" + notice + "；再次运行会按当前源码生成新快照。",
      policy && backtestPolicyIsSupported(policy) ? "info" : "warn");
    globalThis.window?.showBacktestTab?.("run");
    if (policy && backtestPolicyIsSupported(policy)) refreshBacktestPreview({ savedSourceHash });
  }

  // ==========================================================================
  // 策略页（GET/PUT/DELETE /strategies/{key} · POST /strategies/validate）
  // ==========================================================================

  function strategyItemHtml(item) {
    const active = state.selectedStrategy === item.name ? " strategy-item-active" : "";
    const parameterCount = item.params && typeof item.params === "object" ? Object.keys(item.params).length : 0;
    const sub = [strategyScopeSummary(item), `${parameterCount} 个参数`].join(" · ");
    return `<button type="button" class="strategy-item${active}" data-strategy-key="${escapeHtml(item.name)}">
      <span class="strategy-item-name">${escapeHtml(item.label)} <code>${escapeHtml(item.name)}</code></span>
      ${item.description || item.error ? `<span class="strategy-item-description">${escapeHtml(item.description || item.error)}</span>` : ""}
      <span class="strategy-item-sub">${escapeHtml(sub)}</span>
    </button>`;
  }

  function renderStrategyList() {
    const host = $("strategies-list");
    if (!host) return;
    host.innerHTML = state.strategies.map(strategyItemHtml).join("");
    const empty = $("strategies-empty");
    if (empty) empty.hidden = state.strategies.length > 0;
  }

  function setStrategyButtons(enabled) {
    const map = {
      "strategy-save": !!enabled.save,
      "strategy-validate": !!enabled.validate,
      "strategy-go-backtest": !!enabled.run,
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



  async function selectStrategy(key) {
    clearStrategyFeedback();
    const previousKey = state.selectedStrategy;
    if (previousKey && previousKey !== key && (state.strategyDirty || state.strategyLabelDirty) &&
        !window.confirm("当前源码或名称尚未保存。继续选择会替换编辑内容，是否继续？")) return;
    const generation = ++state.strategySelectionVersion;
    state.selectedStrategy = key;
    state.strategyDirty = false;
    state.strategyLoadedKey = null;
    $("strategy-key").value = key;
    $("strategy-key").readOnly = true;
    const catalogStrategy = state.strategies.find((item) => item.name === key);
    setStrategyLabel(catalogStrategy ? catalogStrategy.label : key);

    const current = $("strategy-current");
    if (current) {
      current.textContent = `${key} · 可编辑`;
      current.dataset.tone = "ok";
    }
    const source = $("strategy-source");
    source.readOnly = false;
    source.disabled = false;
    $("strategy-sub").textContent = "保存后可前往回测配置参数。校验错误可点击跳转到对应行。";
    setStrategyButtons({ save: true, validate: true, run: true, del: true });
    try {
      const data = await api(`/strategies/${encodeURIComponent(key)}`);
      if (generation !== state.strategySelectionVersion) return;
      source.value = typeof data.source === "string" ? data.source : "";
      state.strategyLoadedKey = key;
    } catch (error) {
      if (generation !== state.strategySelectionVersion) return;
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

  function setStrategyLabel(value) {
    const label = String(value ?? "").trim();
    const input = $("strategy-label");
    if (input) input.value = label;
    state.strategyLabelOriginal = label;
    state.strategyLabelDirty = false;
  }

  function strategyLabelChanged() {
    const input = $("strategy-label");
    if (!input) return;
    state.strategyLabelDirty = String(input.value || "").trim() !== state.strategyLabelOriginal;
    if (state.strategyLabelDirty) state.strategyDirty = true;
  }

  function captureStrategyEditorSnapshot(source) {
    return {
      version: state.strategySelectionVersion,
      key: strategyDraftKey(),
      source: source === undefined ? String($("strategy-source").value || "") : source,
      label: String($("strategy-label").value || ""),
    };
  }

  function strategyEditorSnapshotMatches(snapshot) {
    return !!snapshot && snapshot.version === state.strategySelectionVersion &&
      snapshot.key === strategyDraftKey() &&
      snapshot.source === String($("strategy-source").value || "") &&
      snapshot.label === String($("strategy-label").value || "");
  }

  function strategyValidationBody(source) {
    const key = strategyDraftKey();
    if (!STRATEGY_KEY_PATTERN.test(key) || key === "." || key === "..") {
      throw new Error(`策略 key 不合法：${key || "空"}；需以字母或数字开头，可含 . _ -，最多 80 字`);
    }
    const body = { source, key };
    if (state.strategyLabelDirty) {
      const label = String($("strategy-label").value || "").trim();
      if (!label) throw new Error("策略名称不能为空");
      body.label = label;
    }
    return body;
  }

  async function requestStrategyValidation(source) {
    return api("/strategies/validate", {
      method: "POST",
      body: strategyValidationBody(source),
      timeout: 60000,
    });
  }

  function applyValidatedStrategy(data, snapshot, options = {}) {
    if (snapshot && !strategyEditorSnapshotMatches(snapshot)) return false;
    if (data && typeof data.source === "string") $("strategy-source").value = data.source;
    setStrategyLabel(data && typeof data.label === "string" ? data.label : $("strategy-label").value);
    if (options.saved) state.strategyDirty = false;
    updateStrategyLines();
    return true;
  }

  function bindStrategyLabelInput() {
    const input = $("strategy-label");
    if (!input || input.dataset.labelBound === "1") return;
    input.dataset.labelBound = "1";
    input.addEventListener("input", strategyLabelChanged);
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
      <ul class="error-list">${list.map((item) => {
        const message = String(item);
        const match = message.match(/(?:line\s+|第\s*)(\d+)/i);
        const jump = match ? `<button type="button" class="strategy-error-jump" data-strategy-error-line="${Number(match[1])}">跳到第 ${Number(match[1])} 行</button>` : "";
        return `<li>${escapeHtml(message)} ${jump}</li>`;
      }).join("")}</ul>`;
  }

  function jumpToStrategyErrorLine(line) {
    const source = $("strategy-source");
    const targetLine = Math.max(1, Number(line) || 1);
    if (!source) return;
    const rows = String(source.value || "").split("\n");
    let start = 0;
    for (let index = 1; index < targetLine && index <= rows.length; index += 1) start += rows[index - 1].length + 1;
    const end = start + (rows[targetLine - 1] || "").length;
    source.focus();
    if (typeof source.setSelectionRange === "function") source.setSelectionRange(start, end);
    const lineHeight = Number.parseFloat(window.getComputedStyle(source).lineHeight) || 18;
    source.scrollTop = Math.max(0, (targetLine - 1) * lineHeight - lineHeight * 3);
    syncEditorScroll();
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
    if (!text.trim()) throw new Error("源码为空，先写点策略代码");
    if (text.length > STRATEGY_SOURCE_LIMIT) {
      throw new Error(`源码超过 ${STRATEGY_SOURCE_LIMIT} 字节，请精简后再试`);
    }
    return text;
  }

  async function newStrategy() {
    if ((state.strategyDirty || state.strategyLabelDirty) &&
        !window.confirm("当前源码或名称尚未保存。继续新建会替换编辑内容，是否继续？")) return;
    clearStrategyFeedback();
    const answer = window.prompt("新策略 key（字母或数字开头，可含 . _ -，最多 80 字）：", "my_strategy");
    if (answer === null) return;
    const key = answer.trim();
    if (!STRATEGY_KEY_PATTERN.test(key)) {
      showError(
        "strategy-error",
        new Error(`策略 key 不合法：${key || "空"}；需以字母或数字开头，可含 . _ -，最多 80 字`),
        "新建失败",
      );
      return;
    }
    const generation = ++state.strategySelectionVersion;
    let template;
    try {
      template = await api(`/strategies/template/source?key=${encodeURIComponent(key)}`, { timeout: 30000 });
      if (generation !== state.strategySelectionVersion) return;
      if (!template || template.key !== key || typeof template.source !== "string" || !template.source.trim()) {
        throw new Error("模板接口没有返回匹配 key 的有效源码。");
      }
    } catch (error) {
      if (generation === state.strategySelectionVersion) showError("strategy-error", error, "读取新策略模板失败");
      return;
    }
    state.selectedStrategy = key;
    state.strategyDirty = true;
    state.strategyLoadedKey = null;
    $("strategy-key").value = key;
    $("strategy-key").readOnly = false;
    setStrategyLabel("我的策略");
    const source = $("strategy-source");
    source.readOnly = false;
    source.disabled = false;
    source.value = template.source;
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
        new Error(`策略 key 不合法：${key || "空"}；需以字母或数字开头，可含 . _ -，最多 80 字`),
        "保存失败",
      );
      return;
    }
    await withButton($("strategy-save"), "保存中…", async () => {
      try {
        const source = readStrategyDraft();
        const snapshot = captureStrategyEditorSnapshot(source);
        const exists = state.strategies.some((item) => item.name === key);
        const editingExisting = exists && state.strategyLoadedKey === key;
        if (exists && !editingExisting) throw new Error(`策略 key ${key} 已存在；请先从仓库载入后再编辑。`);
        const validated = await requestStrategyValidation(source);
        if (!(validated && (validated.valid === true || validated.ok === true))) {
          renderStrategyErrors(validated && validated.errors);
          throw new Error("源码校验未通过；请先修复错误。");
        }
        if (typeof validated.source !== "string") throw new Error("校验响应没有规范化源码。");
        const data = editingExisting
          ? await api(`/strategies/${encodeURIComponent(key)}`, {
              method: "PUT", body: { source: validated.source }, timeout: 60000,
            })
          : await api("/strategies", {
              method: "POST", body: { key, source: validated.source }, timeout: 60000,
            });
        const sameDraftIdentity = snapshot.version === state.strategySelectionVersion && snapshot.key === strategyDraftKey();
        if (sameDraftIdentity) {
          state.selectedStrategy = key;
          state.strategyLoadedKey = key;
          $("strategy-key").readOnly = true;
          if (strategyEditorSnapshotMatches(snapshot)) {
            applyValidatedStrategy(validated, snapshot, { saved: true });
            const current = $("strategy-current");
            current.textContent = `${key} · 已保存`;
            current.dataset.tone = "ok";
          } else {
            // The submitted snapshot was saved; keep newer edits in the same draft available for another save.
            state.strategyDirty = true;
          }
        }
        toast(`已保存 ${key}`, "ok");
        await loadStrategies();
        if (strategyEditorSnapshotMatches(snapshot)) renderStrategyPreview(null);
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
        const snapshot = captureStrategyEditorSnapshot(source);
        const data = await requestStrategyValidation(source);
        if (!strategyEditorSnapshotMatches(snapshot)) return;
        renderStrategyErrors(data.errors);
        const warnings = Array.isArray(data.warnings) ? data.warnings : [];
        if (warnings.length) renderWarnings("strategy-warnings", warnings);
        renderStrategyPreview(data.preview);
        if (data.valid === true || data.ok === true) {
          if (typeof data.source !== "string") throw new Error("校验响应没有规范化源码。");
          applyValidatedStrategy(data, snapshot);
          toast(data.preview
            ? `校验通过 · 预览 ${fmtInt(data.preview.trades)} 笔成交`
            : `源码校验通过 · ${data.label || strategyDraftKey()}`, "ok");
        } else {
          toast("校验未通过，见下方错误", "bad");
        }
      } catch (error) {
        showError("strategy-error", error, "校验失败");
      }
    });
  }

  function goToStrategyBacktest() {
    if ((state.strategyDirty || state.strategyLabelDirty) &&
        !window.confirm("当前源码或名称尚未保存。前往回测将使用仓库已保存版本，编辑草稿会保留。继续？")) return;
    const key = state.selectedStrategy;
    const select = $("bt-strategy");
    if (key && select && state.strategies.some((item) => item.name === key)) {
      select.value = key;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }
    window.showBacktestTab?.("run");
    if (!String(window.location.hash || "").startsWith("#/backtest")) window.location.hash = "#/backtest";
  }

  function bindStrategyFullscreen() {
    const panel = $("strategy-editor-panel");
    const button = $("strategy-fullscreen");
    if (!panel || !button || button.dataset.fullscreenBound === "1") return;
    button.dataset.fullscreenBound = "1";
    button.addEventListener("click", async () => {
      try {
        if (document.fullscreenElement === panel) await document.exitFullscreen();
        else await panel.requestFullscreen();
      } catch (error) {
        showError("strategy-error", error, "无法打开全屏编辑");
      }
    });
    document.addEventListener("fullscreenchange", () => {
      button.textContent = document.fullscreenElement === panel ? "退出全屏" : "全屏编辑";
    });
  }

  async function deleteStrategy() {
    clearStrategyFeedback();
    const key = state.selectedStrategy;
    if (!key) return;
    if (!window.confirm(`删除策略 ${key}？会删除 strategies/${key}.py，且不可撤销。`)) return;
    await withButton($("strategy-delete"), "删除中…", async () => {
      try {
        await api(`/strategies/${encodeURIComponent(key)}`, { method: "DELETE", timeout: 60000 });
        toast(`已删除 ${key}`, "ok");
        state.selectedStrategy = null;
        state.strategyLoadedKey = null;
        $("strategy-key").value = "";
        $("strategy-key").readOnly = false;
        setStrategyLabel("");
        state.strategyDirty = false;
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
    bindStrategyLabelInput();
    bindStrategyCloneDialog();
    $("strategies-refresh").addEventListener("click", () => {
      state.strategiesLoaded = false;
      loadStrategies().catch((error) => showError("strategy-error", error, "策略列表加载失败"));
    });
    $("strategy-new").addEventListener("click", newStrategy);
    $("strategy-save").addEventListener("click", saveStrategy);
    $("strategy-validate").addEventListener("click", validateStrategy);
    $("strategy-go-backtest").addEventListener("click", goToStrategyBacktest);
    $("strategy-delete").addEventListener("click", deleteStrategy);
    const errorBox = $("strategy-error");
    if (errorBox) errorBox.addEventListener("click", (event) => {
      const button = event.target.closest("[data-strategy-error-line]");
      if (button) jumpToStrategyErrorLine(button.dataset.strategyErrorLine);
    });
    const host = $("strategies-list");
    if (host) host.addEventListener("click", (event) => {
      const button = event.target.closest("[data-strategy-key]");
      if (!button) return;
      selectStrategy(button.dataset.strategyKey).catch((error) =>
        showError("strategy-error", error, "选择策略失败"),
      );
    });
    bindStrategyFullscreen();
    bindCodeEditor();
    updateStrategyLines();
  }

  // ==========================================================================
  // 数据管理：手动触发增量更新
  // ==========================================================================

  async function loadLastUpdate() {
    const line = $("data-last-update");
    if (!line) return;
    try {
      const [data, taskPayload] = await Promise.all([
        api("/data/last-update"),
        api("/tasks?kind=data_update&limit=100").catch(() => null),
      ]);
      const tasks = Array.isArray(taskPayload && taskPayload.tasks) ? taskPayload.tasks : [];
      const latestDailyTask = tasks.find((task) => {
        const request = task && task.input_snapshot && task.input_snapshot.request;
        return task && task.kind === "data_update" && request && request.workflow === "daily_update";
      });
      const dataTime = new Date(data && (data.finished_at || data.started_at) || 0).getTime();
      const taskTime = new Date(latestDailyTask && (latestDailyTask.finished_at || latestDailyTask.started_at || latestDailyTask.created_at) || 0).getTime();
      if (latestDailyTask && ["queued", "running"].includes(latestDailyTask.status)) {
        line.textContent = `最近更新：${latestDailyTask.status === "running" ? "正在更新" : "等待更新"}`;
        return;
      }
      if (latestDailyTask && taskTime > dataTime && latestDailyTask.status !== "succeeded") {
        const detail = latestDailyTask.error && latestDailyTask.error.message || "更新任务未完成";
        line.textContent = `上次更新：${fmtDateTime(latestDailyTask.finished_at || latestDailyTask.created_at)} · 异常：${detail}`;
        return;
      }
      if (!data || !data.available) {
        line.textContent = latestDailyTask && latestDailyTask.status === "succeeded"
          ? `上次更新：${fmtDateTime(latestDailyTask.finished_at)} · 无异常`
          : "上次更新：暂无记录";
        return;
      }
      const days = Array.isArray(data.days_updated) && data.days_updated.length
        ? data.days_updated.join(" / ")
        : "无新增";
      const amv = data.amv || {};
      const errors = [data.error, data.last_error, data.warning]
        .concat(Array.isArray(data.errors) ? data.errors : Array.isArray(data.warnings) ? data.warnings : [])
        .filter(Boolean).map((item) => typeof item === "string" ? item : item.message || item.detail || JSON.stringify(item));
      const failed = data.status && !["ok", "success", "succeeded"].includes(String(data.status).toLowerCase());
      if (failed && !errors.length && data.tail) errors.push(String(data.tail).split("\n").slice(-1)[0]);
      line.textContent = `上次更新：${fmtDateTime(data.finished_at || data.started_at)} · 交易日 ${days}` +
        (amv.amv_date ? ` · 0AMV 至 ${fmtDate(amv.amv_date)}` : "") +
        (errors.length ? ` · 异常：${errors.join("；")}` : failed ? " · 更新失败" : " · 无异常");
    } catch (error) {
      line.textContent = `上次更新状态读取失败：${error.message}`;
    }
  }

  async function runDataUpdate() {
    const button = $("data-update-now");
    await withButton(button, "更新中…（约 3 分钟）", async () => {
      hideError("data-error");
      try {
        const data = await api("/data/update-now", { method: "POST", timeout: 900000 });
        toast(`更新完成：${(data.days_updated || []).join(" ") || "无新增交易日"}`);
        await loadLastUpdate();
        await loadDataStatus({ silent: true });
        await loadDataCoverage({ reset: true, refresh: true }).catch(() => {});
      } catch (error) {
        showError("data-error", error, "更新失败");
      }
    });
  }

  // ==========================================================================
  // 选股页（表达式截面筛选 POST /screen/run）
  // ==========================================================================

  function screenLatestDate() {
    const node = $("screen-latest-date");
    return node && node.dataset ? String(node.dataset.date || "").trim() : "";
  }

  function syncScreenOrderCustom() {
    const field = $("screen-order-custom-field");
    const order = $("screen-order");
    if (field && order) field.hidden = order.value !== "custom";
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
    const expression = String($("screen-expression").value || "").trim();
    if (!expression) throw new Error("请填写选股表达式");
    if (expression.length > 400) throw new Error("表达式超过 400 字符，请精简后再试");
    const boards = screenBoards();
    const body = {
      expression,
      as_of: requireScreenDate(String($("screen-asof").value || "").trim() || screenLatestDate(), "交易日"),
      universe: screenUniverseValue(),
      order_by: $("screen-order").value === "custom"
        ? String($("screen-order-custom").value || "").trim()
        : String($("screen-order").value || "").trim() || "score desc",
      exclude_st: $("screen-exclude-st").checked,
      exclude_suspended: $("screen-exclude-suspended").checked,
      tradable: $("screen-tradable").checked,
      boards,
    };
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

  function renderScreenExamples() {
    const host = $("screen-examples");
    if (!host) return;
    const examples = state.screenFields && Array.isArray(state.screenFields.examples)
      ? state.screenFields.examples.filter((item) => item && typeof item.expression === "string" && item.expression.trim())
      : [];
    if (!examples.length) return; // 保留 HTML 里的兜底示例按钮
    host.innerHTML = examples
      .map((item, index) => {
        const label = item && item.label ? String(item.label) : `示例 ${index + 1}`;
        const expression = item && item.expression ? String(item.expression) : "";
        const order = item && item.order_by ? ` data-order="${escapeHtml(item.order_by)}"` : "";
        return `<button class="btn btn-ghost btn-sm" type="button" data-expression="${escapeHtml(expression)}"${order}>${escapeHtml(label)}</button>`;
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

  function screenUniverseLabel(universe) {
    if (Array.isArray(universe)) return `自定义 ${universe.length} 只`;
    if (universe === "all_a") return "全部 A 股";
    if (universe === "local") return "有本地行情";
    // Older screening records store the list as a string.
    if (typeof universe === "string" && universe.startsWith("[")) {
      return `自定义 ${(universe.match(/\d{6}\.[A-Z]+/gi) || []).length} 只`;
    }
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
    state.latestScreenAssets = rows.map((row) => {
      const code = String(row.code || row.asset || "").trim();
      if (!code) return "";
      return /^(stock|etf|index):/i.test(code) ? code : `stock:${code}`;
    }).filter(Boolean);
    const sendButton = $("screen-to-backtest");
    if (sendButton) sendButton.disabled = state.latestScreenAssets.length === 0;
    const scanned = data.scanned;
    const count = data.count;

    const summary = $("screen-summary");
    summary.hidden = false;
    summary.innerHTML =
      `<p class="screen-summary">扫描 ${escapeHtml(fmtInt(scanned))} 只，命中 ${escapeHtml(fmtInt(count))} 只，返回 ${escapeHtml(fmtInt(rows.length))} 条</p>` +
      `<p class="screen-summary screen-summary-meta">交易日 ${escapeHtml(fmtDate(data.as_of))} · 股票范围 ${escapeHtml(screenUniverseLabel(data.universe))}</p>` +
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
    state.latestScreenAssets = [];
    const sendButton = $("screen-to-backtest");
    if (sendButton) sendButton.disabled = true;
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
        window.QBWConsolidation?.screenCompleted?.();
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

  function sendScreenCandidatesToBacktest(assets = state.latestScreenAssets) {
    const candidates = Array.from(new Set((Array.isArray(assets) ? assets : [])
      .map((asset) => String(asset || "").trim()).filter(Boolean)));
    if (!candidates.length) {
      toast("当前选股结果没有候选标的", "warn");
      return;
    }
    const input = $("bt-asset");
    if (!input || input.disabled) {
      toast("当前策略标的由源码固定；请先在回测页选择可指定标的的策略。", "warn");
      return;
    }
    input.value = candidates.join(",");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    applyUniverseMode();
    navigateWorkspace("backtest");
    window.showBacktestTab?.("run");
    toast(`已将 ${candidates.length} 只候选标的填入回测表单`, "ok");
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
        applyScreenExample(button.dataset.expression, button.dataset.order);
      });
    }
    const send = $("screen-to-backtest");
    if (send) send.addEventListener("click", () => sendScreenCandidatesToBacktest());
    const order = $("screen-order");
    if (order) order.addEventListener("change", syncScreenOrderCustom);
    syncScreenOrderCustom();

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
    updateScreenFilterHint();
  }

  // ==========================================================================
  // 数据管理页
  // ==========================================================================

  function bindData() {
    const updateBtn = $("data-update-now");
    if (updateBtn) {
      updateBtn.addEventListener("click", () => runDataUpdate());
    }
    const refreshButton = $("data-refresh");
    if (refreshButton) refreshButton.addEventListener("click", () => loadDataStatus());
    loadLastUpdate().catch(() => {});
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
    if (!options.silent) {
      if (/^\d{8}$/.test(start)) params.set("start_date", start);
      if (/^\d{8}$/.test(end)) params.set("end_date", end);
      if (/^\d{8}$/.test(tradeDate)) params.set("trade_date", tradeDate);
    }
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
    const datasets = data.datasets || {};
    const labelByStatus = { ready: "已就绪", incomplete: "不完整", missing: "缺失", error: "读取异常", stale: "日期落后" };
    const coverageLabel = { good: "覆盖良好", warning: "覆盖待补", bad: "覆盖偏低", missing: "没有覆盖数据" };
    const definitions = [
      ["daily", "股票日线", data.daily_health],
      ["daily_basic", "每日基本指标", data.daily_basic_health],
      ["amv", "0AMV", ""],
      ["b1_panel", "B1 选股面板", ""],
      ["financials", "财报数据", ""],
    ];
    const cards = definitions.map(([key, label, coverageHealth]) => {
      const item = datasets[key] || {};
      const tone = coverageHealth ? healthTone(coverageHealth)
        : item.status === "ready" ? "ok" : item.status === "error" ? "bad" : item.status === "missing" ? "muted" : "warn";
      const period = item.latest_period ? ` · 财报期至 ${fmtDate(item.latest_period)}` : "";
      const files = Number.isFinite(Number(item.files)) ? ` · ${fmtInt(item.files)} 个文件` : "";
      return {
        label,
        value: item.latest_date ? fmtDate(item.latest_date) : item.status === "missing" ? "暂无数据" : "日期未知",
        meta: `${coverageHealth ? coverageLabel[coverageHealth] || "覆盖状态未知" : labelByStatus[item.status] || "状态未知"}${files}${period}${item.error ? ` · ${item.error}` : ""}`,
        tone,
      };
    });

    const cardsNode = $("data-cards");
    if (cardsNode) cardsNode.innerHTML = cards
      .map(
        (card) => `<div class="data-card"${card.tone ? ` data-tone="${card.tone}"` : ""}>
          <div class="data-label">${escapeHtml(card.label)}</div>
          <div class="data-value"${card.small ? ' style="font-size:12px"' : ""} title="${escapeHtml(card.value)}">${escapeHtml(card.value)}</div>
          <div class="data-meta">${escapeHtml(card.meta)}</div>
        </div>`,
      )
      .join("");

    const badDataset = definitions.some(([key]) => ["error", "incomplete", "stale"].includes((datasets[key] || {}).status));
    const daily = datasets.daily || {};
    const date = daily.latest_date || data.daily_latest_date || "";
    const latestLabel = $("screen-latest-date");
    if (latestLabel) {
      latestLabel.dataset.date = date;
      latestLabel.textContent = date ? fmtDate(date) : "暂无可用日期";
    }
    const screenDate = $("screen-asof");
    if (screenDate && !screenDate.value && date) screenDate.value = fmtDate(date);

    const badge = $("data-health-badge");
    if (badge) {
      badge.textContent = badDataset ? "数据需检查" : date ? "数据已就绪" : "暂无行情数据";
      badge.dataset.tone = badDataset ? "warn" : date ? "ok" : "muted";
    }
    const warningItems = (Array.isArray(data.warnings) ? data.warnings : []).concat(
      definitions.map(([key]) => (datasets[key] || {}).error).filter(Boolean),
    );
    renderWarnings("data-warnings", warningItems);

    const topBadge = $("data-badge");
    if (topBadge) {
      topBadge.textContent = `行情更新至 ${date ? fmtDate(date) : "—"}`;
      topBadge.dataset.tone = date ? "ok" : "muted";
    }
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
      text.textContent = ok ? "服务正常" : "服务暂不可用";
      badge.textContent = ok ? "服务正常" : "服务暂不可用";
      badge.dataset.tone = ok ? "ok" : "bad";
      badge.title = ok ? "本地服务连接正常" : status;
      renderSchedulerSummary(data.scheduler || {});
      return data;
    } catch (error) {
      chip.dataset.state = "bad";
      text.textContent = "服务不可用";
      badge.textContent = "服务不可用";
      badge.dataset.tone = "bad";
      badge.title = errorDetail(error);
      renderSchedulerSummary(null);
      throw error;
    }
  }

  function renderSchedulerSummary(snapshot) {
    const badge = $("scheduler-badge");
    const line = $("data-next-update");
    const jobs = snapshot && Array.isArray(snapshot.jobs) ? snapshot.jobs : [];
    const nextRun = jobs.find((job) => job && job.next_run)?.next_run || null;
    const running = !!(snapshot && snapshot.running);
    const value = running ? nextRun ? `自动更新 · ${fmtDateTime(nextRun)}` : "自动更新已开启" : snapshot ? "自动更新已关闭" : "自动更新状态未知";
    if (badge) {
      badge.textContent = value;
      badge.dataset.tone = running ? "ok" : snapshot ? "muted" : "warn";
    }
    if (line) {
      line.textContent = `下次自动更新：${running ? nextRun ? fmtDateTime(nextRun) : "工作日 18:30" : snapshot ? "未开启" : "状态未知"}`;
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
      showError("settings-error", error, "服务状态读取失败");
    }
    try {
      status = await api("/data/status");
    } catch (error) {
      if (!health) showError("settings-error", error, "数据状态读取失败");
      cards.push({
        label: "数据状态",
        value: "读取失败",
        meta: errorDetail(error),
        tone: "bad",
      });
    }
    if (health) {
      cards.push({ label: "服务连接", value: String(health.status).toLowerCase() === "ok" ? "正常" : "异常", meta: "本机服务", tone: String(health.status).toLowerCase() === "ok" ? "ok" : "bad" });
    }
    if (status) {
      const datasets = status.datasets || {};
      const daily = datasets.daily || {};
      const dailyBasic = datasets.daily_basic || {};
      cards.push(
        { label: "股票日线", value: fmtDate(daily.latest_date), meta: `状态 ${daily.status === "ready" ? "已就绪" : "需检查"}`, tone: daily.status === "ready" ? "ok" : "warn" },
        { label: "每日基本指标", value: fmtDate(dailyBasic.latest_date), meta: `状态 ${dailyBasic.status === "ready" ? "已就绪" : "需检查"}`, tone: dailyBasic.status === "ready" ? "ok" : "warn" },
      );
      renderDataStatus(status);
    }
    const settingsCards = $("settings-cards");
    if (settingsCards) settingsCards.innerHTML = cards
      .map(
        (card) => `<div class="data-card"${card.tone ? ` data-tone="${card.tone}"` : ""}>
          <div class="data-label">${escapeHtml(card.label)}</div>
          <div class="data-value"${card.small ? ' style="font-size:12px"' : ""} title="${escapeHtml(card.value)}">${escapeHtml(card.value)}</div>
          <div class="data-meta">${escapeHtml(card.meta)}</div>
        </div>`,
      )
      .join("");
    const developerCards = [];
    if (health) developerCards.push(
      { label: "应用名称", value: String(health.app || "—") },
      { label: "运行环境", value: String(health.env || "—") },
      { label: "自动任务计划", value: String(health.scheduler && health.scheduler.cron || "—") },
    );
    if (status) developerCards.push(
      { label: "本地数据目录", value: String(status.data_dir || "—"), small: true },
      { label: "股票基础信息", value: status.stock_basic ? `${fmtInt(status.stock_basic_count)} 只` : "缺失" },
      { label: "交易日历", value: status.trade_calendar_sse ? "已就绪" : "缺失" },
      { label: "财报日期字段", value: String((status.datasets && status.datasets.financials && status.datasets.financials.date_basis) || "—") },
    );
    const developer = $("settings-developer-cards");
    if (developer) developer.innerHTML = developerCards.map((card) => `<div class="data-card"><div class="data-label">${escapeHtml(card.label)}</div><div class="data-value"${card.small ? ' style="font-size:12px"' : ""}>${escapeHtml(card.value)}</div></div>`).join("");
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
      showError("settings-token-error", error, "设置读取失败");
      return null;
    }
  }

  async function loadSettingsEngineEnvironment() {
    const status = $("settings-env-status");
    const save = $("settings-env-save");
    hideError("settings-env-error");
    if (status) status.textContent = "正在读取默认执行设置…";
    if (save) save.disabled = true;
    try {
      const response = await api("/settings/engine-environment", { timeout: 30000 });
      const environment = serializeEngineEnvironment(response && response.environment);
      state.settingsEngineEnvironment = environment;
      state.settingsEngineEnvironmentSource = String(response.source || "unknown");
      state.settingsEngineEnvironmentLoaded = true;
      setBacktestEngineForm(environment, environment.fee_schedule.length ? "schedule" : "basic", "settings-env");
      if (status) status.textContent = "默认执行设置已加载";
      if (save) save.disabled = false;
      return environment;
    } catch (error) {
      if (status) status.textContent = "引擎环境读取失败";
      showError("settings-env-error", error, "默认执行设置读取失败");
      throw error;
    }
  }

  async function saveSettingsEngineEnvironment() {
    if (!state.settingsEngineEnvironmentLoaded || !state.settingsEngineEnvironment) {
      toast("请先读取引擎默认环境");
      return null;
    }
    const save = $("settings-env-save");
    const status = $("settings-env-status");
    hideError("settings-env-error");
    let environment;
    try {
      environment = serializeEngineEnvironment(readEngineEnvironmentForm("settings-env", state.settingsEngineEnvironment));
    } catch (error) {
      showError("settings-env-error", error, "引擎环境无效");
      return null;
    }
    if (save) save.disabled = true;
    if (status) status.textContent = "正在保存引擎默认…";
    try {
      const response = await api("/settings/engine-environment", {
        method: "PUT",
        body: { environment },
        timeout: 30000,
      });
      const saved = serializeEngineEnvironment(response && response.environment);
      state.settingsEngineEnvironment = saved;
      state.settingsEngineEnvironmentSource = String(response.source || "stored");
      setBacktestEngineForm(saved, saved.fee_schedule.length ? "schedule" : "basic", "settings-env");
      if (status) status.textContent = "默认执行设置已保存";
      toast("引擎默认环境已保存；当前回测草稿不会随之改变。", "ok");
      return saved;
    } catch (error) {
      if (status) status.textContent = "引擎环境保存失败";
      showError("settings-env-error", error, "默认执行设置保存失败");
      return null;
    } finally {
      if (save) save.disabled = false;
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
      const cron = scheduler.cron || "mon-fri 18:30";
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
      showError("settings-token-error", error, "数据源设置保存失败");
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
      showError("settings-token-error", error, "凭据连接检查失败");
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
    const envRefresh = $("settings-env-refresh");
    if (envRefresh) envRefresh.addEventListener("click", () => loadSettingsEngineEnvironment());
    const envSave = $("settings-env-save");
    if (envSave) envSave.addEventListener("click", () => saveSettingsEngineEnvironment());
    const envForm = $("settings-env-form");
    if (envForm) {
      envForm.addEventListener("change", () => updateBacktestFeeScheduleVisibility("settings-env"));
      envForm.addEventListener("click", (event) => {
        if (event.target && event.target.id === "settings-env-fee-add-row") {
          addBacktestFeeScheduleRow({}, "settings-env");
          return;
        }
        const remove = event.target && event.target.closest && event.target.closest("[data-fee-remove]");
        if (!remove) return;
        const row = remove.closest("[data-fee-row]");
        if (row) row.remove();
      });
    }
    loadSettingsEngineEnvironment().catch(() => {});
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
    $("page-eyebrow").textContent = meta.index;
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
    } else if (route === "strategies") {
      if (!state.strategiesLoaded) loadStrategies();
      renderStrategyList();
      if (!state.selectedStrategy) {
        const first = state.strategies[0];
        if (first) selectStrategy(first.name).catch(() => {});
      }
      updateStrategyLines();
    } else if (route === "screen") {
      if (!state.screenFields) loadScreenFields();
    } else if (route === "data") {
      if (!state.dataLoaded) loadDataStatus();
      if (!state.dataCov.rows.length) loadDataCoverage({ reset: true });
      loadSyncRuns();
    } else if (route === "settings") {
      loadSettings();
    }
    try {
      const routed = window.QBWConsolidation?.routeChanged?.(route);
      if (routed && typeof routed.catch === "function") {
        routed.catch((error) => {
          const target = route === "screen" ? "con-screen-plan-error"
            : route === "data" ? "con-maintenance-error" : null;
          if (target) showError(target, error, `${meta.title}读取失败`);
          else console.warn(`${meta.title}工作区载入失败`, errorDetail(error));
        });
      }
    } catch (error) {
      console.warn("增量集成初始化失败", errorDetail(error));
    }
  }

  function navigateWorkspace(route) {
    const targetHash = "#/" + route;
    if (window.location.hash === targetHash) {
      if (state.route !== route) showRoute(route);
      return;
    }
    window.location.hash = targetHash;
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

  const BUILD = "20261216b";

  function checkBuild() {
    const meta = document.querySelector('meta[name="qbw-build"]');
    const built = meta ? String(meta.getAttribute("content") || "") : "";
    if (!built || built === BUILD) return;
    console.warn("app.js 版本 " + BUILD + " 与页面 " + built + " 不一致：浏览器可能缓存了旧脚本");
    window.setTimeout(function () { toast("页面脚本是旧缓存（app.js），请按 Ctrl+F5 强制刷新"); }, 600);
  }

  async function init() {
    checkBuild();
    bindTheme();
    bindGlobal();
    bindMarket();
    bindBacktest();
    bindEquityTools();
    bindStrategies();
    bindScreen();
    bindData();
    bindSettings();
    bindSettingsConfig();
    bindAssetAutocomplete();
    bindRouter();
    bindCurveRanges();

    state.customIndicators = loadCustomIndicators();
    initMarketLayout();
    renderCustomChips();
    bindDropdowns();
    setMarketBars("all");
    updateMarketCounts();

    try {
      window.QBWConsolidation?.mount?.({
        api,
        chartPalette,
        selectedBacktests: () => Array.from(state.historySelection || []),
        strategyLabel,
        fmtAsset,
        bookLabel: key => SLEEVE_LABELS[key] || (key === "main" ? "主账户" : key),
        formatStrategyConfigParam,
        strategyParameters: (key) => state.strategies.find((item) => item.name === key)?.ui?.parameters || {},
        runBacktestTask: startBacktestTask,
        openBacktestRecord(record) {
          navigateWorkspace("backtest");
          state.selectedHistoryId = record && record.backtest_id || null;
          window.QBWConsolidation?.backtestRecordOpened?.(record);
          renderBacktestRecord(record);
        },
        showWorkspace: navigateWorkspace,
        openBacktest(backtestId) {
          navigateWorkspace("backtest");
          return openHistoryRecord(backtestId);
        },
        openBacktestResult(result, identity = {}) {
          navigateWorkspace("backtest");
          const backtestId = identity.backtestId || (result && result.backtest_id);
          if (backtestId) return openHistoryRecord(backtestId);
          window.QBWConsolidation?.backtestRecordOpened?.(result);
          renderBacktestResult(result);
        },
        getScreenRequest: screenBody,
        sendScreenCandidatesToBacktest,
        buildMaintenanceScope: buildScopeFromForm,
        refreshData() {
          return Promise.all([
            loadDataStatus({ silent: true }),
            loadDataCoverage({ reset: true, refresh: true }),
            loadSyncRuns(),
            loadLastUpdate(),
          ]);
        },
        refreshStrategies: loadStrategies,
      });
    } catch (error) {
      console.warn("增量集成挂载失败", errorDetail(error));
    }

    loadHealth().catch(() => {});
    loadAssetCatalog().catch(() => {});
    loadStrategies().catch((error) => console.warn("策略预加载失败", errorDetail(error)));
    loadIndicatorLibrary();
    loadDataStatus({ silent: true }).catch(() => {});
    showRoute(routeFromHash());
    const pendingSubmission = readBacktestSubmission();
    if (pendingSubmission) {
      state.backtestTaskSubmission = pendingSubmission;
      resumePendingBacktestTask().then((record) => {
        if (!record) return;
        renderBacktestRecord(record);
        if (pendingSubmission.origin === "replay") window.QBWConsolidation?.replayCompleted?.(record);
        loadHistory({ silent: true, force: true });
      }).catch((error) => {
        const target = pendingSubmission.origin === "editor" ? "strategy-error" : "bt-error";
        showBacktestTaskError(target, error, pendingSubmission.origin === "editor" ? "编辑器回测失败" : "回测失败");
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
