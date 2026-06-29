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
4. 成功时渲染结果，并刷新历史列表。
5. 失败时展示后端返回的 `detail` 和 `backtest_id`，并刷新历史列表，让用户可查看失败详情。

### 查看历史详情

1. 用户点击历史列表中的一条记录。
2. JS 调用 `GET /backtests/{backtest_id}`。
3. 使用 `record.result` 渲染成功结果。
4. 使用 `record.error` 渲染失败详情。

## 前端状态模型

JS 内部维护简单状态对象：

```js
{
  history: [],
  selectedBacktestId: null,
  selectedRecord: null,
  loading: false,
  error: null
}
```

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

第一期不做交易日校验，只做非空和 8 位数字校验。更深的行情可用性错误由后端返回。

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

## 错误处理

- 网络错误：显示“无法连接后端，请确认 FastAPI 服务正在运行。”
- HTTP 400：显示后端 `detail`，并在有 `backtest_id` 时提示可在历史中查看失败记录。
- HTTP 500：显示后端 `detail`，并保留 `backtest_id`。
- 历史详情 404：显示“回测记录不存在或已被删除。”
- JSON 解析失败：显示“后端返回了无法解析的数据。”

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

浏览器验证：

- 启动 FastAPI 开发服务。
- 打开 `/app`。
- 页面首屏无布局重叠。
- 历史列表可加载。
- 使用已有本地行情运行 `buy-and-hold`，页面可显示 `backtest_id` 和指标。
- 点击历史记录可加载详情。

如果本地行情不足导致运行失败，也应能展示失败信息和 `backtest_id`。

## 第一阶段实施顺序

1. 新增静态前端路由失败测试。
2. 实现 FastAPI 静态文件挂载和 `/app`。
3. 新增静态页面骨架。
4. 实现 API 客户端和表单提交。
5. 实现历史列表与详情加载。
6. 实现指标、净值曲线、交易记录和错误状态渲染。
7. 更新开发日志。
8. 运行 `pytest`、`ruff`，并用浏览器验证 `/app`。
