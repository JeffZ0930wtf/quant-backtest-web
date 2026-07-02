# 前端工作区与专业 K 线查看设计

## 背景

当前 `/app` 已经具备组合回测、条件选股、回测历史和个股 K 线的最小闭环，但这些功能仍堆叠在同一个长页面中。这个结构适合早期验证接口和数据流，不适合作为长期使用的个人量化研究网站。

用户期望网站逐步形成明确的工作区：

- 默认首页展示大盘相关信息。
- 策略回测有独立展示界面。
- 条件选股有独立工作区。
- 个股 K 线图有独立工作区。
- 左侧侧边栏负责在不同工作区之间切换。

同时，当前阶段 F 的 K 线图只是原生 SVG 的静态第一版。后续个股 K 线需要升级为接近同花顺使用体验的专业行情图：默认加载全部日线数据，按页面宽度显示最近一段窗口，支持左右拖动、缩放，并保证主图和所有副图时间轴同步。

## 目标

### 第一阶段：前端工作区重构

- 在 `/app` 中建立固定左侧侧边栏。
- 通过前端 hash 路由切换工作区，不引入 React/Vite 等构建链。
- 默认进入“大盘总览”首页。
- 将现有功能拆成独立页面区域：
  - 大盘总览
  - 策略回测
  - 条件选股
  - 个股 K 线
  - 数据管理
  - 系统配置
- 保留现有后端 API，不改变组合回测、选股、图表数据接口的业务语义。
- 保留现有静态前端文件结构，先控制重构范围。

### 第二阶段：专业 K 线查看升级

- 个股 K 线页不再要求用户指定日期。
- 默认展示指定股票本地已有的全部日线数据，结束到当前最新交易日。
- 页面初始视图只显示最近一段窗口，而不是一次性把全部 K 线压缩到屏幕内。
- 支持左右拖动或滑动查看不同日期区间。
- 支持缩放，放大看更少 K 线，缩小看更长区间。
- 成交量柱颜色与当日 K 线一致：上涨红色，下跌绿色。
- MACD、KDJ、成交量、成交额等副图与主图共享时间轴，拖动和缩放必须同步。
- 日线为默认周期；周线、月线作为后续扩展。

## 非目标

第一阶段不实现：

- 真实大盘行情指标计算。
- 专业 K 线拖拽、缩放和十字光标。
- React/Vue/Vite 前端工程化迁移。
- 多标签页持久化布局。
- 用户权限、登录或多用户配置。

第二阶段不实现：

- 分钟线、tick 图。
- 画线工具。
- 自定义指标脚本编辑器。
- 买卖点叠加到 K 线。
- 多股同屏对比。
- 与同花顺完全一致的全部交互细节。

## 页面信息架构

侧边栏工作区如下：

```text
/app
  #/market      大盘总览，默认首页
  #/backtest    策略回测
  #/screener    条件选股
  #/chart       个股 K 线
  #/data        数据管理
  #/settings    系统配置
```

### 大盘总览

第一阶段先做页面壳，作为默认首页。

第一版展示：

- 页面标题：大盘总览。
- 市场状态占位区。
- 主要指数卡片占位区：上证指数、深证成指、创业板指。
- 成交额、涨跌家数、市场宽度等占位区。
- 最近数据状态摘要：股票基础信息是否存在、本地行情目录是否存在、最近一次可读取的数据日期。
- 说明当前大盘数据将在后续接入。

后续接入真实数据时，可新增 `/market/overview` API，读取本地指数日线和股票池统计。

### 策略回测

迁移当前页面中的组合回测相关内容：

- 组合回测表单。
- 回测结果总览。
- 净值曲线。
- 交易记录。
- 每日持仓。
- 每日选股。
- 回测历史。
- 诊断信息。

单资产示例策略可以保留在折叠区域或暂时保留在页面底部，但默认主入口应是组合回测。

### 条件选股

迁移当前条件选股内容：

- 选股日期。
- 股票池。
- 条件模板。
- 排序字段。
- 结果数量。
- 候选股表。
- warnings。

候选股表中的股票代码点击后，跳转到：

```text
#/chart?code=000001.SZ
```

阶段 G 中，个股 K 线页读取 hash query 并填充股票代码；如果当前图表表单已有有效日期参数，则自动按现有 `/chart/data` 语义加载行情。该行为不修改回测页面、选股页面中的任何表单状态。阶段 H 后，才改为不要求日期、默认加载本地全量日线。

### 个股 K 线

第一阶段迁移当前图表工作台内容：

- 股票代码输入。
- 周期与复权控件预留。
- 主图指标多选。
- 副图数量 1-4。
- 每个副图一个指标选择。
- 行情图展示区。

第二阶段升级为专业交互行情图。

### 数据管理

第一阶段先做只读状态页，不做同步按钮。

第一版展示：

- 本地数据目录。
- 本地是否存在日线数据文件。
- 股票基础信息文件是否存在。
- 最近更新时间或最近交易日；如果不能读取则显示“暂不可用”。

后续再增加：

- 单股行情覆盖范围查询。
- 手动同步入口。
- 批量同步入口。

### 系统配置

第一阶段先做页面壳。

展示只读配置摘要：

- 当前数据目录。
- 当前结果目录。
- 当前环境。
- Tushare token 是否已配置，不展示真实 token。

格式固定为：

```text
Tushare Token：已配置 / 未配置
数据目录：xxx
结果目录：xxx
运行环境：local / development / production
```

## 前端路由设计

继续使用单个 `/app` 静态页面，前端通过 `location.hash` 管理工作区。

```text
/app                         -> 自动改写为 /app#/market
/app#/market                 -> 大盘总览
/app#/backtest               -> 策略回测
/app#/screener               -> 条件选股
/app#/chart                  -> 个股 K 线
/app#/chart?code=000001.SZ   -> 个股 K 线并填充代码
/app#/data                   -> 数据管理
/app#/settings               -> 系统配置
```

行为规则：

- 访问 `/app` 时，如果 `location.hash` 为空，前端执行 `location.hash = "#/market"`，而不是只在内存中展示 market。
- 未知 hash 时，前端提示未知工作区，并将 `location.hash` 改写为 `#/market`。
- 点击侧边栏导航只切换页面区域，不刷新整个浏览器页面。
- 当前工作区对应的侧边栏项高亮。
- 页面刷新后保持当前 hash 工作区。
- hash route 只接受第一段路径作为工作区名称。
- query 参数只在当前工作区内生效，不影响其他工作区状态。

实现上新增：

```javascript
const ROUTES = {
  market: { label: "大盘总览", panelId: "workspace-market" },
  backtest: { label: "策略回测", panelId: "workspace-backtest" },
  screener: { label: "条件选股", panelId: "workspace-screener" },
  chart: { label: "个股 K 线", panelId: "workspace-chart" },
  data: { label: "数据管理", panelId: "workspace-data" },
  settings: { label: "系统配置", panelId: "workspace-settings" },
}
```

核心函数：

```javascript
function initializeWorkspaceRouter()
function navigateWorkspace(routeName)
function renderActiveWorkspace()
function parseHashRoute()
function parseHashQuery()
```

解析约定：

```javascript
parseHashRoute("#/chart?code=000001.SZ") // "chart"
parseHashQuery("#/chart?code=000001.SZ") // { code: "000001.SZ" }
```

`#/chart?code=000001.SZ` 只影响个股 K 线页，不应改变策略回测或条件选股页面中的任何表单状态。

第一期 hash query 中的 A 股代码只支持以下格式：

```text
^[0-9]{6}\.(SH|SZ|BJ)$
```

示例：

```text
000001.SZ
600000.SH
300750.SZ
688001.SH
```

如果未来支持指数，可另行扩展 `000001.SH`、`399001.SZ`、`399006.SZ` 等指数语义；阶段 G/H 的个股 K 线页第一期只处理股票，避免股票和指数数据源混在一起。

## 布局设计

桌面端：

```text
┌─────────────────────────────────────────────┐
│ topbar: Quant Backtest / 状态按钮            │
├──────────────┬──────────────────────────────┤
│ sidebar      │ active workspace             │
│ - 大盘总览   │                              │
│ - 策略回测   │                              │
│ - 条件选股   │                              │
│ - 个股K线    │                              │
│ - 数据管理   │                              │
│ - 系统配置   │                              │
└──────────────┴──────────────────────────────┘
```

移动端：

- 侧边栏变成顶部横向滚动导航。
- 每个工作区单列展示。
- 表格保持 `overflow-x: auto`。
- 图表宽度跟随容器，不出现页面级横向滚动。

## 现有内容迁移方案

当前页面内容按以下方式移动：

| 当前内容 | 目标工作区 |
| --- | --- |
| `portfolio-form` | `workspace-backtest` |
| `strategy-form` | `workspace-backtest` 的折叠示例区 |
| `history-panel` | `workspace-backtest` |
| `result-panel` | `workspace-backtest` |
| `equity-chart` | `workspace-backtest` |
| `trades-table` | `workspace-backtest` |
| `positions-table` | `workspace-backtest` |
| `daily-selections-table` | `workspace-backtest` |
| `diagnostics` | `workspace-backtest` |
| `screener-form` | `workspace-screener` |
| `screener-result-panel` | `workspace-screener` |
| `chart-form` | `workspace-chart` |
| `chart-workbench` | `workspace-chart` |

迁移约束：

- 迁移 DOM 时保持原有元素 `id` 不变，避免现有 `app.js` 查询失败。
- 同一个 `id` 在页面中只能出现一次，不能为了占位复制旧节点。
- `result-panel`、`history-panel`、`chart-workbench`、`screener-result-panel`、`equity-chart` 等关键 ID 必须保持唯一。
- 所有 workspace 的 DOM 在页面加载时都存在，但只有 active workspace 显示。
- 业务事件监听只在页面初始化时绑定一次，不因路由切换重复绑定。
- 图表类组件在首次进入对应 workspace 时初始化；后续切换只做 resize 或重新渲染，不重复创建。
- 切换到 `workspace-chart` 后必须调用 `resizeChart()` 或重新渲染图表，避免隐藏容器初始化时宽度为 0。

第一阶段迁移时不拆分 JS 文件，避免一次性改动过大。可以先在 `app.js` 中增加路由层和 DOM 绑定，再在后续阶段考虑拆分为：

```text
app/web/static/
  app.js
  workspace-router.js
  chart-page.js
  backtest-page.js
  screener-page.js
```

## 关键实现约束

1. 阶段 G 不修改后端 API，不引入新图表库，不重写 K 线渲染。
2. 阶段 G 只做侧边栏布局、hash router、六个 workspace 拆分、现有 DOM 迁移和选股结果跳转。
3. 所有 workspace DOM 在页面中只保留一份，禁止重复 ID。
4. hash route 使用 `#/route?key=value` 格式。
5. 股票代码第一期校验规则为 `^[0-9]{6}\.(SH|SZ|BJ)$`。
6. 阶段 G 中，选股结果点击股票后跳转到 `#/chart?code=xxxxxx.SZ`；图表页自动填充代码，如果当前图表表单已有有效日期参数，则按现有 `/chart/data` 语义加载行情。
7. 隐藏 workspace 中的图表在显示后必须调用 `resizeChart()` 或重新渲染，避免隐藏容器初始化时宽度为 0。
8. 阶段 H 中 `/chart/data` 的 `start_date`、`end_date` 可省略或为 `null`，但不接受空字符串。
9. `/chart/data` 在无本地数据时第一期不自动同步，返回明确错误并引导到数据管理页。
10. 主副图时间轴同步必须设置防递归标记。
11. 成交量 `close == open` 时按上涨处理，使用红色。
12. MACD 柱 `macd >= 0` 使用红色，`macd < 0` 使用绿色。
13. 用户修改指标选择后，第一期点击“加载行情”才重新请求 `/chart/data`，不做每次变更自动刷新。

## 个股 K 线专业升级设计

### 图表库选择

推荐在第二阶段引入 TradingView Lightweight Charts 的本地 vendor 文件。

原因：

- 天然支持 K 线、柱状图、折线图。
- 支持时间轴拖动与缩放。
- 可通过多个 chart 实例同步主图和副图时间范围。
- 更接近交易软件的交互模型。
- 适合当前“主图 + 多副图 + 指标叠加”的需求。

本地文件放置：

```text
app/web/vendor/lightweight-charts/lightweight-charts.standalone.production.js
```

HTML 引入：

```html
<script src="/vendor/lightweight-charts/lightweight-charts.standalone.production.js"></script>
```

具体路径需要和现有 FastAPI 静态资源服务方式一致。实施前必须确认：

- 如果 `app/web/vendor/` 挂载到 `/vendor`，则使用 `/vendor/lightweight-charts/...`。
- 如果不新增 `/vendor` 静态挂载，则将 vendor 文件放到 `app/web/static/vendor/lightweight-charts/`，并使用：

```html
<script src="/static/vendor/lightweight-charts/lightweight-charts.standalone.production.js"></script>
```

如果 vendor 文件无法下载或许可需要再确认，则短期继续保留原生 SVG 作为兜底，但第二阶段验收不应以 SVG 为最终目标。

阶段 G 完成后、阶段 H 开始前，单独确认图表库版本、文件来源、许可和本地引入方式。阶段 H 的多图同步、成交量颜色、K 线数据格式、时间轴格式、resize、crosshair 同步和 price scale 管理都依赖具体图表库能力，版本不定会造成返工。

vendor 文件提交到仓库后，应在文档或源码注释中记录版本号和来源链接；后续升级 Lightweight Charts 必须显式变更版本记录，便于排查图表行为差异。

### 图表数据 API 调整

当前 `/chart/data` 要求传入：

```json
{
  "start_date": "20240102",
  "end_date": "20240131"
}
```

第二阶段需要允许日期为空：

```json
{
  "asset": {"asset_type": "stock", "code": "000001.SZ"},
  "start_date": null,
  "end_date": null,
  "frequency": "daily",
  "adjust": "none",
  "overlays": [...],
  "panes": [...]
}
```

后端行为：

- `start_date`、`end_date` 可省略或为 `null`。
- 后端不接受空字符串日期。
- `start_date` 为 `null` 或省略时，使用本地该资产最早可用交易日。
- `end_date` 为 `null` 或省略时，使用本地该资产最新可用交易日。
- 响应中仍返回实际使用的 `start_date` 和 `end_date`。
- 本地无数据时返回明确错误，不在 `/chart/data` 内自动同步。

无本地数据时推荐返回：

```json
{
  "detail": "No local market data found for 000001.SZ. Please sync data first."
}
```

职责边界：

- `/chart/data`：读取本地行情并计算指标。
- `/data/sync` 或数据管理页：触发同步。
- 图表查询接口第一期不自动同步，避免页面加载变慢、多次切换股票时频繁同步和错误边界复杂化。

建议响应 `meta` 增加：

```json
{
  "data_count": 3200,
  "first_trade_date": "20100104",
  "latest_trade_date": "20260702",
  "visible_bars_hint": 120,
  "source": "local"
}
```

全量日线数据量通常为几千条，第一期可以一次返回单资产 daily 全量数据。后端需要保留上限策略：如果数据量超过 `10000` 根 K 线，返回 413 或要求用户指定日期范围。`meta.data_count` 始终返回，前端可在数据较大时提示用户。

### 默认视图

前端拿到全部数据后：

- 默认显示最新 `80-120` 根 K 线。
- 具体数量根据容器宽度计算：

```text
visibleBars = clamp(floor(containerWidth / 8), 60, 140)
```

- 实现时根据图表库 logical range API 设置最近 `visibleBars` 根 K 线，并确保最后一根 K 线可见。
- 不把闭区间或半开区间边界写死为最终实现，因为不同图表库的 range 语义可能不同。
- 如果数据不足 `visibleBars`，显示全部。

### 交互要求

主图：

- 鼠标滚轮缩放。
- 鼠标拖动左右平移。
- 触摸板横向滚动或拖动平移。
- 双击或按钮可重置到最新窗口。

副图：

- 成交量、成交额、MACD、KDJ 与主图使用同一时间范围。
- 主图时间轴变化时，副图同步更新。
- 副图不单独响应横向缩放，以主图为准。
- 只订阅主图 time scale 变化作为同步源。
- 如果副图发生用户交互，立即被主图 range 覆盖，或在图表库允许时禁用副图横向滚动和缩放。
- 时间轴同步必须使用防递归标记，避免主图同步副图、又由副图事件反向触发主图造成递归或抖动。

同步伪代码：

```javascript
let isSyncingTimeRange = false;

function syncTimeRange(sourceChart, targetCharts) {
  if (isSyncingTimeRange) return;
  isSyncingTimeRange = true;
  try {
    const range = sourceChart.timeScale().getVisibleLogicalRange();
    targetCharts.forEach((chart) => chart.timeScale().setVisibleLogicalRange(range));
  } finally {
    isSyncingTimeRange = false;
  }
}
```

成交量：

- 当日 `close >= open` 使用红色。
- 当日 `close < open` 使用绿色。
- 颜色与主图 K 线一致。
- 平盘 `close == open` 第一阶段按上涨处理，使用红色。

MACD：

- `macd` 柱状图。
- `dif`、`dea` 折线。
- 时间轴与主图同步。
- `macd >= 0` 的柱使用红色。
- `macd < 0` 的柱使用绿色。

KDJ：

- `k`、`d`、`j` 三条折线。
- 时间轴与主图同步。

### 前端状态模型

```javascript
chartState = {
  code: "",
  frequency: "daily",
  adjust: "none",
  indicators: {
    overlays: ["ma", "boll"],
    panes: ["volume", "macd"]
  },
  data: null,
  charts: {
    price: null,
    panes: []
  },
  visibleRange: null,
  initialized: false,
  vendorReady: false,
  loading: false,
  error: null,
  warnings: [],
  lastRequestKey: null
}
```

`lastRequestKey` 由 `code`、`frequency`、`adjust`、`overlays` 及其 `params`、`panes` 及其 `params` 序列化后组成，用于避免重复请求。阶段 H 中指标选择变化后，第一期不自动请求，用户点击“加载行情”时才根据当前状态重新请求 `/chart/data`。

```javascript
const requestKey = JSON.stringify({
  code,
  frequency,
  adjust,
  overlays,
  panes,
});
```

## 错误处理

工作区路由：

- 未知 route：回到大盘总览，显示提示。
- hash query 中股票代码非法：跳转个股 K 线页但显示错误，不自动请求。

图表数据：

- 无本地数据：显示“未找到本地行情数据，请到数据管理页同步该股票数据”，附后端 message。
- 股票代码不存在：显示“未找到该股票行情”。
- 指标非法：显示后端返回的 400/422。
- 数据为空：图表区域显示空状态，不绘制坐标。
- vendor 加载失败：显示“专业图表库加载失败”，保留 SVG 兜底图或提示刷新。

## 测试策略

### 第一阶段测试

`tests/test_static_frontend.py` 增加：

- 页面包含侧边栏导航。
- 页面包含六个 workspace 容器。
- JS 包含 hash router 函数。
- JS 包含 no-hash 时设置 `#/market` 的逻辑。
- JS 包含 hash query 解析逻辑。
- JS 包含股票代码校验正则。
- JS 包含未知 route 改写到 `#/market` 的处理逻辑。
- 选股结果点击股票会写入 `#/chart?code=...`。
- 现有回测、选股、图表区域仍存在，只是被移动到对应 workspace。
- CSS 包含桌面侧边栏和移动端横向导航规则。

手动验收：

- 打开 `/app` 默认显示大盘总览。
- `/app` 无 hash 时跳转到 `#/market`。
- `#/chart?code=000001.SZ` 能解析为 `route=chart`、`query.code=000001.SZ`。
- `#/chart?code=bad` 显示错误，不请求后端。
- `#/unknown` 提示未知工作区，并回到 `#/market`。
- 点击“策略回测”只显示回测相关区域。
- 点击“条件选股”只显示选股区域。
- 点击“个股 K 线”只显示图表区域。
- 刷新页面后保持当前工作区。
- 从 `/app#/market` 切到 `#/chart` 后，图表宽度正常。
- 从 `#/chart` 切到 `#/backtest` 再切回 `#/chart`，图表不重复创建、不重复请求。
- 浏览器窗口缩放后，图表自适应宽度。

### 第二阶段测试

后端：

- `/chart/data` 允许省略 `start_date/end_date`。
- 省略日期时返回实际 `start_date/end_date` 和 `meta.latest_trade_date`。
- 无数据时返回清晰错误，并提示用户先同步数据。
- 空字符串日期返回 422。
- 数据量超过上限时返回 413 或要求指定日期范围。

前端：

- 图表页默认不显示日期输入为必填。
- 默认请求不带日期或传空日期。
- K 线数据加载后默认显示最新窗口。
- 成交量颜色与 K 线涨跌一致。
- 主图缩放/拖动时副图同步时间范围。
- 时间轴同步不会递归触发或抖动。
- MACD 柱正负颜色正确。
- 成交量平盘按红色处理。
- 重置按钮恢复最新窗口。

## 实施顺序

### 阶段 G：前端工作区重构

1. 写静态前端失败测试：侧边栏、workspace 容器、hash router、默认首页。
2. 重构 `index.html`：新增 app layout、sidebar、workspace panels。
3. 迁移现有区域到对应 workspace。
4. 在 `app.js` 新增 hash router，不改变现有业务函数。
5. 修改选股股票点击行为，跳转到 `#/chart?code=...`。
6. 补充 CSS：侧边栏、active 状态、移动端横向导航。
7. 跑 `pytest tests/test_static_frontend.py`、JS 语法检查、全量 pytest、ruff。
8. 启动网站验收。

阶段 G 不做：

- 不改 `/chart/data` 日期规则。
- 不引入 Lightweight Charts。
- 不实现拖拽缩放。
- 不重写指标渲染逻辑。
- 不改变回测、选股、图表现有 API 语义。

### 阶段 H：专业 K 线图升级

1. 阶段 H 开始前确认 Lightweight Charts 版本、文件来源、许可和静态路径。
2. 修改后端 `ChartDataRequest`，允许日期为空。
3. 增加本地全量行情查询能力：当 `start_date`、`end_date` 为空时，根据本地数据自动推断最早和最新交易日；无本地数据时返回清晰错误，不在查询接口内自动同步。
4. 写 `/chart/data` 全区间测试。
5. 新增 Lightweight Charts 初始化和销毁逻辑。
6. 实现主图 K 线。
7. 实现成交量副图，颜色与 K 线同步。
8. 实现 MA/BOLL overlay。
9. 实现 MACD/KDJ 副图。
10. 实现主副图时间轴同步、缩放、拖动、重置最新窗口。
11. 保留 SVG 兜底或移除旧 SVG 逻辑。
12. 浏览器验收。

## 风险与边界

- 阶段 G 只是信息架构重构，不应同时做专业图表库替换，否则变更范围过大。
- 原生 SVG 不适合作为长期 K 线方案，后续拖动、缩放、时间轴同步会快速复杂化。
- Lightweight Charts 需要本地 vendor 文件，当前环境网络受限时可能需要用户手动提供或单独授权下载。
- `/chart/data` 返回全量日线后，数据量可能达到几千根 K 线。前端图表库可以承受，但不应在 DOM 中为每根 K 线创建大量手写 SVG 节点。
- 周线/月线和复权属于数据口径能力，不应只在前端做视觉聚合；需要后端或数据层提供稳定计算。

## 当前建议

下一步先实施阶段 G：前端工作区重构。

原因：

- 它不依赖外部图表库。
- 能马上改善网站使用体验。
- 可以把回测、选股、个股 K 线的边界整理清楚。
- 整理后再升级专业 K 线，代码位置和验收范围会更清晰。
