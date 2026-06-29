# 静态前端最小闭环设计

## 背景

当前后端已经具备策略运行、回测引擎、结果持久化、历史列表和历史详情能力。CLI 已经能完成回测运行与历史查询，但普通使用者仍需要通过命令行或 API 手工查看结果。下一阶段需要一个最小可用网页，把“运行策略 -> 查看结果 -> 查看历史 -> 查看详情”串成闭环。

第一期前端采用 FastAPI 挂载静态页面，不引入 React、Vite、Node.js 构建链或前端路由框架。

## 目标

- 新增浏览器页面入口 `/app`。
- 页面可直接运行策略并展示结果。
- 页面可查看历史回测列表。
- 页面可点击历史记录并展示完整详情。
- 复用现有 API，不改回测结果持久化格式。
- 保持本地单用户、轻量、可测试。

## 非目标

第一期不实现：

- 登录、权限、用户隔离。
- React/Vue/Svelte 等前端框架。
- npm 构建、打包、热更新。
- 多页面复杂路由。
- 拖拽式策略编辑器。
- 自定义指标编辑器。
- WebSocket、异步任务进度条。
- 回测记录删除、重跑、备注、标签。
- 专业图表库深度交互，如缩放、十字光标、指标叠加。

这些能力等最小页面闭环稳定后再进入后续阶段。

## 技术方案

新增静态资源目录：

```text
app/web/static/
  index.html
  styles.css
  app.js
```

FastAPI 在 `create_app()` 中挂载：

```text
/app               -> app/web/static/index.html
/static/...        -> app/web/static/...
```

第一期前端使用原生 HTML、CSS、JavaScript：

- HTML 负责页面结构。
- CSS 负责响应式布局和视觉样式。
- JavaScript 负责表单读取、API 调用、状态渲染、错误展示。

不引入外部 CDN，避免网络依赖。净值曲线第一期使用内置 SVG 折线图渲染，不使用第三方图表库。

## API 契约

前端第一期只依赖以下后端字段。字段不存在或类型异常时，页面显示“数据不完整”，不抛出未捕获 JS 错误。

### `POST /strategy/run`

请求体：

```json
{
  "strategy_name": "ma5-cross",
  "scope": {
    "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
    "start_date": "20260101",
    "end_date": "20260131",
    "frequency": "daily",
    "adjust": "none"
  }
}
```

成功响应：HTTP 200。`backtest_id` 在顶层，回测结果字段也在顶层。

```json
{
  "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
  "strategy_name": "ma5-cross",
  "scope": {
    "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
    "start_date": "20260101",
    "end_date": "20260131",
    "frequency": "daily",
    "adjust": "none"
  },
  "payload": {
    "warnings": [],
    "ignored_signals": []
  },
  "equity_curve": [
    {"trade_date": "20260105", "value": 1.02, "return_rate": 0.02}
  ],
  "trades": [
    {
      "trade_date": "20260105",
      "asset": {"asset_type": "stock", "code": "000001.SZ"},
      "side": "buy",
      "price": 10.5,
      "quantity": 0.0952380952,
      "amount": 1.0
    }
  ],
  "metrics": {
    "start_value": 1.0,
    "end_value": 1.02,
    "total_return": 0.02,
    "max_drawdown": 0.01
  }
}
```

数值语义：

- `total_return`、`max_drawdown`、`return_rate` 均为小数，不是百分比字符串。前端展示时格式化为百分比。
- `value`、`start_value`、`end_value` 是归一化净值。
- `price`、`quantity`、`amount` 是数字，前端按最多 4 到 6 位小数展示。

业务失败响应：HTTP 400。

```json
{
  "detail": "Unknown strategy: missing-strategy",
  "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421"
}
```

非预期失败响应：HTTP 500。结构与 HTTP 400 一致，`detail` 是错误消息，`backtest_id` 指向已保存的 failed 记录。

如果未来某类 500 发生在回测记录创建前，`backtest_id` 可能缺失或为 `null`。前端仅在 `backtest_id` 为非空字符串时提示“可在历史中查看”。

参数校验失败可能由 FastAPI 在进入业务逻辑前返回 HTTP 422，此时通常没有 `backtest_id`。前端只展示校验错误，不提示“可在历史中查看”。

HTTP 422 默认响应结构：

```json
{
  "detail": [
    {
      "loc": ["body", "scope", "start_date"],
      "msg": "field required",
      "type": "value_error.missing"
    }
  ]
}
```

前端解析规则：

- 如果 `detail` 是数组，逐项读取 `msg`。
- 如果存在 `loc`，取最后一段字段名作为前缀，例如 `start_date: field required`。
- 如果 `detail` 是字符串，直接展示。
- 如果结构未知，展示“请求参数未通过后端校验”。

### `GET /backtests`

成功响应：HTTP 200，返回最近回测摘要数组。

```json
[
  {
    "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
    "strategy_name": "ma5-cross",
    "status": "success",
    "created_at": "2026-06-29T02:00:00+00:00",
    "finished_at": "2026-06-29T02:00:01+00:00",
    "total_return": 0.12,
    "max_drawdown": 0.03
  }
]
```

字段类型：

- `status`: `"running" | "success" | "failed"`
- `created_at`: UTC ISO 8601 字符串。
- `finished_at`: UTC ISO 8601 字符串或 `null`。
- `total_return`: `number | null`
- `max_drawdown`: `number | null`

前端第一期只显示最近 50 条；如果后端返回超过 50 条，列表底部显示“仅显示最近 50 条”。

### `GET /backtests/{backtest_id}`

成功响应：HTTP 200，返回完整记录。

```json
{
  "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
  "strategy_name": "ma5-cross",
  "scope": {
    "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
    "start_date": "20260101",
    "end_date": "20260131",
    "frequency": "daily",
    "adjust": "none"
  },
  "status": "success",
  "created_at": "2026-06-29T02:00:00+00:00",
  "started_at": "2026-06-29T02:00:00+00:00",
  "finished_at": "2026-06-29T02:00:01+00:00",
  "result": {
    "strategy_name": "ma5-cross",
    "scope": {},
    "payload": {},
    "equity_curve": [],
    "trades": [],
    "metrics": {}
  },
  "error": null
}
```

失败记录示例：

```json
{
  "backtest_id": "9f3a5e0e713d4d9f90d0f7b4d2df3421",
  "strategy_name": "missing-strategy",
  "scope": {},
  "status": "failed",
  "created_at": "2026-06-29T02:00:00+00:00",
  "started_at": "2026-06-29T02:00:00+00:00",
  "finished_at": "2026-06-29T02:00:01+00:00",
  "result": null,
  "error": {
    "type": "ValueError",
    "message": "Unknown strategy: missing-strategy",
    "traceback": "Traceback ..."
  }
}
```

详情 404 响应：

```json
{
  "detail": "Backtest run not found: missing-id"
}
```

## 页面结构

页面首屏就是工作台，不做营销落地页。

布局：

```text
┌─────────────────────────────────────────────────────────────┐
│ 顶栏：Quant Backtest / 当前后端状态 / 刷新历史              │
├───────────────────────┬─────────────────────────────────────┤
│ 策略运行面板          │ 结果总览                            │
│ - 策略名称            │ - backtest_id                        │
│ - 标的                │ - total_return / max_drawdown         │
│ - 开始日期            │ - start_value / end_value             │
│ - 结束日期            ├─────────────────────────────────────┤
│ - 运行按钮            │ 净值曲线 SVG                         │
│                       ├─────────────────────────────────────┤
│ 历史回测列表          │ 交易记录表格                         │
│ - 状态                │                                     │
│ - 策略                ├─────────────────────────────────────┤
│ - 收益                │ payload / warnings / ignored signals │
│ - 时间                │                                     │
└───────────────────────┴─────────────────────────────────────┘
```

移动端改为单列：

```text
策略运行 -> 结果总览 -> 净值曲线 -> 交易记录 -> 历史列表
```

移动端约束：

- 历史列表放在结果内容后方，标题行提供“展开/收起历史”按钮，默认收起。
- 交易记录表格外层使用 `overflow-x: auto`，不允许撑破屏幕。
- 指标区使用两列网格；小于 420px 时退化为单列。
- 净值曲线保持固定高度 240px，宽度自适应容器。

指标区 CSS 约定：

```css
.metrics-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

@media (max-width: 420px) {
  .metrics-grid {
    grid-template-columns: 1fr;
  }
}
```

## 视觉方向

主题：个人量化研究工作台。受众是自己和后续可能协作的策略开发者，页面任务是快速提交回测、检查净值和交易结果。

视觉原则：

- 克制、密集、可扫描，接近研究终端而不是营销网页。
- 避免大面积深色蓝紫渐变、装饰光斑和卡片堆叠。
- 用清晰网格、细分隔线和数据对齐传达“研究工作台”。

颜色：

- `#F7F8F3`：页面底色，轻微暖灰，降低长时间阅读疲劳。
- `#15201B`：主文字，接近墨绿黑。
- `#D7DED2`：边框和分隔线。
- `#2F6B4F`：正向收益、主操作按钮。
- `#A33A2B`：错误、负收益。
- `#C7A64B`：选中历史记录和曲线强调色。

字体：

- 系统 UI 字体用于正文和控件，保证 Windows 本地清晰。
- `Consolas`/`Cascadia Mono` 用于 `backtest_id`、日期、数值和 JSON 片段。

标志性元素：

- 净值曲线区域使用“坐标纸”背景：细网格线和单条强调曲线。它服务于回测语义，不作为纯装饰。

## 数据流

### 初始加载

1. 浏览器访问 `/app`。
2. 加载静态 HTML/CSS/JS。
3. JS 调用 `GET /backtests`。
4. 历史列表为空时显示空状态：“暂无回测记录，先运行一次策略。”
5. 历史列表非空时默认加载最新一条详情。
6. 如果历史记录超过 50 条，前端只渲染前 50 条，并显示截断提示。
7. 如果最新记录状态为 `running`，详情区显示“回测运行中，暂无结果”，不尝试按成功结果渲染。

### 运行策略

1. 用户填写策略、标的、日期区间。
2. JS 构造请求：

```json
{
  "strategy_name": "ma5-cross",
  "scope": {
    "assets": [{"asset_type": "stock", "code": "000001.SZ"}],
    "start_date": "20260101",
    "end_date": "20260131",
    "frequency": "daily",
    "adjust": "none"
  }
}
```

3. 调用 `POST /strategy/run`。
4. 请求发出后设置 `running=true`，禁用运行按钮，按钮文案改为“回测运行中…”。
5. 使用 `AbortController` 设置 30 秒前端超时。超时后显示：“请求已超过 30 秒，回测可能仍在运行，请稍后刷新历史。”
6. 成功时渲染结果，并刷新历史列表。
7. 失败时展示后端返回的 `detail`；仅当响应包含 `backtest_id` 时，才提示用户可在历史中查看失败详情。
8. 请求结束或超时后恢复运行按钮。

### 查看历史详情

1. 用户点击历史列表中的一条记录。
2. JS 调用 `GET /backtests/{backtest_id}`。
3. 若 `record.status === "running"`，显示“回测运行中，暂无结果”。
4. 若 `record.status === "success"`，使用 `record.result` 渲染成功结果。
5. 若 `record.status === "failed"`，使用 `record.error` 渲染失败详情。

### 刷新历史

1. 用户点击顶栏“刷新历史”。
2. 清空 `selectedBacktestId` 和 `selectedRecord`。
3. 重新请求 `GET /backtests`。
4. 只更新历史列表，不自动加载最新详情，避免用户正在查看的详情被静默替换。

## 前端状态模型

JS 内部维护简单状态对象：

```js
{
  history: [],
  selectedBacktestId: null,
  selectedRecord: null,
  loading: false,
  running: false,
  error: null,
  historyLimit: 50,
  requestTimeoutMs: 30000
}
```

状态职责：

- `loading=true`：正在加载历史列表或历史详情，历史列表标题旁显示加载指示符。
- `running=true`：正在提交 `POST /strategy/run`，仅禁用运行按钮和表单提交，不阻止用户浏览历史。
- 两者相互独立，可以同时为 `true`。

不使用全局复杂状态管理。DOM 更新由几个明确函数负责：

- `loadHistory()`
- `runStrategy()`
- `loadBacktest(backtestId)`
- `renderHistory()`
- `renderResult(recordOrResult)`
- `renderChart(equityCurve)`
- `renderTrades(trades)`
- `renderError(message, backtestId)`

## 表单规则

第一期只支持单资产输入：

```text
stock:000001.SZ
```

解析规则：

- 输入先执行 `trim()`。
- `asset_type` 是冒号前缀，如 `stock`。
- `code` 是冒号后缀，如 `000001.SZ`。
- 输入不含冒号时前端直接提示：“标的格式应为 stock:000001.SZ”。

策略名称第一期提供下拉选项：

- `buy-and-hold`
- `ma5-cross`

日期仍使用项目当前后端格式：

```text
YYYYMMDD
```

日期前端校验规则：

```text
^(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$
```

第一期不做交易日校验，也不校验 2 月 30 日这类日历细节；只提前拦截明显格式、月份、日期范围错误。更深的行情可用性错误由后端返回。

策略下拉选项由 JS 常量维护：

```js
const STRATEGIES = [
  { value: "buy-and-hold", label: "Buy and hold" },
  { value: "ma5-cross", label: "MA5 cross" }
];
```

## 结果渲染

成功结果显示：

- `backtest_id`
- 策略名称
- 标的范围
- `total_return`
- `max_drawdown`
- `start_value`
- `end_value`
- 净值曲线
- 交易记录表格
- `payload.warnings`
- `payload.ignored_signals`

`renderResult()` 的输入归一化规则：

- 运行成功响应是平铺结构，直接包含 `strategy_name`、`scope`、`payload`、`equity_curve`、`trades`、`metrics`。
- 历史详情成功记录通过 `record.result` 提供同样字段。
- 调用方先归一化为：

```js
const result = recordOrResponse.result || recordOrResponse;
```

- 渲染函数只按 `result.strategy_name`、`result.scope`、`result.payload`、`result.equity_curve`、`result.trades`、`result.metrics` 读取数据。

失败结果显示：

- `backtest_id`
- 状态 `failed`
- 错误类型
- 错误消息
- `traceback` 折叠展示，默认收起

没有交易记录时显示：

```text
本次回测没有产生交易。
```

没有净值曲线时显示：

```text
暂无净值曲线数据。
```

### 净值曲线 SVG

曲线使用单个 `<path>` 的 `d` 属性绘制，不为每个点创建 DOM 节点。

坐标纸背景使用 CSS 背景实现，避免 SVG `<pattern>` 重绘成本：

```css
.chart {
  background-image:
    linear-gradient(#d7ded2 1px, transparent 1px),
    linear-gradient(90deg, #d7ded2 1px, transparent 1px);
  background-size: 48px 48px;
}
```

数据点处理：

- `equity_curve.length <= 500`：全部绘制。
- `equity_curve.length > 500`：按索引等距降采样到最多 500 个点，并保留首尾点。
- 降采样后在图表角落显示：“净值曲线已降采样显示”。
- 等距降采样可能平滑掉短期局部高低点。第一期接受这个限制；后续可替换为最大-最小保形降采样或 LTTB。

## 错误处理

- 网络错误：显示“无法连接后端，请确认 FastAPI 服务正在运行。”
- HTTP 400：显示后端 `detail`，并在有 `backtest_id` 时提示可在历史中查看失败记录。
- HTTP 500：显示后端 `detail`，并保留 `backtest_id`。
- HTTP 422：显示“请求参数未通过后端校验”，并列出后端返回的字段错误；不提示历史中查看。
- 历史详情 404：显示“回测记录不存在或已被删除。”
- 历史详情返回 200 但缺少 `status`、`result` 或 `error` 等关键字段：显示“回测记录数据不完整。”
- JSON 解析失败：显示“后端返回了无法解析的数据”，附加 HTTP 状态码和截断到 300 字符的原始响应预览。
- 请求超时：显示“请求已超过 30 秒，回测可能仍在运行，请稍后刷新历史。”
- `AbortError`：视为请求超时，不归类为网络连接失败。

所有错误都保留页面可操作，不阻塞用户刷新历史或重新运行策略。

## 后端改动

第一期仅新增静态页面挂载：

- `app/main.py` 挂载 `/static`。
- `GET /app` 返回 `index.html`。

不修改以下接口的响应结构：

- `POST /strategy/run`
- `GET /backtests`
- `GET /backtests/{backtest_id}`

## 测试策略

后端测试：

- `GET /app` 返回 HTML。
- `GET /static/app.js` 返回 JavaScript。
- `GET /static/styles.css` 返回 CSS。
- 静态路由不影响 `/health`。

前端静态测试：

- `index.html` 包含策略表单、历史列表容器、结果容器。
- `app.js` 包含对 `/strategy/run`、`/backtests`、`/backtests/{backtest_id}` 的调用。
- `app.js` 包含 `AbortController` 和 30 秒超时逻辑。
- `app.js` 包含 `running` 防重复提交逻辑。
- `app.js` 包含历史列表 50 条截断逻辑。
- `app.js` 包含净值曲线 500 点降采样逻辑。
- `app.js` 包含 `trim()` 标的解析和日期正则校验。

端到端冒烟测试：

- 使用 Playwright 或等价浏览器测试打开 `/app`。
- 检查策略下拉、标的输入、日期输入、运行按钮、历史列表、结果容器存在。
- 使用测试后端或现有测试数据触发一次 `buy-and-hold` 运行。
- 断言页面出现 `backtest_id`、指标区和历史列表记录。
- Playwright 仅作为开发者本地验证工具，不加入项目前端构建链，也不作为第一期 CI 前置依赖；如环境不可用，可用 Selenium 或手动浏览器验证清单替代。

浏览器验证：

- 启动 FastAPI 开发服务。
- 打开 `/app`。
- 页面首屏无布局重叠。
- 历史列表可加载。
- 运行按钮提交期间禁用，并显示“回测运行中…”。
- 使用已有本地行情运行 `buy-and-hold`，页面可显示 `backtest_id` 和指标。
- 点击历史记录可加载详情。
- 将浏览器宽度缩小到移动端尺寸，确认单列布局、历史折叠和交易表横向滚动正常。

如果本地行情不足导致运行失败，也应能展示失败信息和 `backtest_id`。

## 第一阶段实施顺序

1. 编写静态路由的自动化测试。
2. 实现 FastAPI 静态文件挂载和 `/app`。
3. 新增静态页面骨架。
4. 实现 API 客户端，明确处理 HTTP 200、400、422、500、404、网络错误和 JSON 解析失败。
5. 实现表单校验、运行中状态、防重复提交和 30 秒超时。
6. 实现历史列表、50 条截断和详情加载。
7. 实现指标、净值曲线、500 点降采样、交易记录和错误状态渲染。
8. 实现移动端单列、历史折叠和交易表横向滚动。
9. 更新开发日志。
10. 运行 `pytest`、`ruff`，并用浏览器验证 `/app`。
