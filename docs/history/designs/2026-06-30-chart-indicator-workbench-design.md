# 图表与指标工作台设计

## 背景

当前系统已经完成后端回测、回测结果持久化、历史查询 CLI/API，以及一个静态前端最小闭环页面。现有前端只能展示回测净值曲线和交易记录，还不是完整的量化研究界面。

下一阶段需要把前端升级为“行情图表 + 指标库 + 回测结果”的研究工作台。核心要求是：

- 主图固定包含 K 线图。
- 主图可以通过选项叠加任意数量的指标库指标。
- 副图可以选择 1 到 4 个图框。
- 每个副图框可以选择指标库中的不同指标。
- 指标库第一期包含：均线、成交量、成交额、MACD、KDJ、布林带。

## 目标

- 建立可扩展的指标库模型，统一描述指标输入、参数、输出和可渲染位置。
- 新增行情图表数据接口，返回 K 线和指标序列。
- 前端新增图表工作台：
  - 主图固定 K 线。
  - 主图指标叠加区。
  - 1 到 4 个副图框。
  - 每个副图框选择一个指标。
- 指标计算逻辑优先放在后端 Python，避免前端与回测使用不同计算口径。
- 第一阶段支持 A 股日线单资产图表。
- 第一阶段行情口径固定为 `frequency="daily"`、`adjust="none"`；周线、月线、前复权、后复权进入后续扩展，但 API 响应必须回显当前口径。
- 保持当前静态前端路线，不立即引入 React/Vite；等图表交互复杂度超过原生 JS 可控范围后再迁移。

## 非目标

第一期不实现：

- 多资产同屏对比。
- 分钟线、Tick。
- 真实可用的周线/月线与前复权/后复权切换；第一期只保留请求/响应字段和前端控制模型。
- 用户自定义指标脚本编辑器。
- 指标参数持久化到用户账户。
- 拖拽调整副图高度。
- 画线工具、十字光标联动、区间缩放等专业交易终端级交互。
- 策略回测信号直接叠加到 K 线图。
- WebSocket 实时行情。

这些能力进入后续迭代，不阻塞第一期图表闭环。

## 总体架构

新增三个层次：

```text
app/indicators/
  registry.py      # 指标元信息注册
  calculators.py   # 指标计算
  models.py        # 指标请求/响应模型

app/api/routes/chart.py
  GET /chart/indicators
  POST /chart/data

app/web/static/
  chart-workbench UI
```

数据流：

```text
用户选择标的/日期/主图指标/副图指标
        ↓
POST /chart/data
        ↓
MarketHistoryService 读取 OHLCV
        ↓
IndicatorRegistry 分发计算
        ↓
返回 candle + overlay series + pane series
        ↓
前端渲染主图 K 线和副图指标
```

## 指标库模型

### 指标位置

指标分为两类：

- `overlay`：叠加在主图 K 线区域，例如均线、布林带。
- `pane`：渲染在副图，例如成交量、成交额、MACD、KDJ。

少数指标可同时支持两类位置，但第一期固定如下：

| 指标 | ID | 默认位置 | 可选位置 |
| --- | --- | --- | --- |
| 均线 | `ma` | 主图 | 主图 |
| 布林带 | `boll` | 主图 | 主图 |
| 成交量 | `volume` | 副图 | 副图 |
| 成交额 | `amount` | 副图 | 副图 |
| MACD | `macd` | 副图 | 副图 |
| KDJ | `kdj` | 副图 | 副图 |

### 指标元信息

每个指标注册为：

```python
IndicatorDefinition(
    id="ma",
    name="均线",
    allowed_locations=["overlay"],
    default_location="overlay",
    default_params={"windows": [5, 10, 20]},
    outputs=[
        IndicatorOutput(id="ma5", label="MA5", type="line", scale="price"),
        IndicatorOutput(id="ma10", label="MA10", type="line", scale="price"),
        IndicatorOutput(id="ma20", label="MA20", type="line", scale="price"),
    ],
)
```

字段约定：

- `id`: 前后端稳定使用的指标 ID。
- `name`: UI 展示名称。
- `allowed_locations`: 可渲染位置。
- `default_params`: 默认参数。
- `outputs`: 指标默认参数下的返回序列定义；对 MA 这类输出数量随参数变化的指标，实际返回以 `/chart/data` 响应为准。
- `type`: 第一阶段支持 `line`、`bar`、`histogram`。`band` 留给后续需要填充上下轨区域时扩展，第一阶段 BOLL 也按三条 `line` 返回。
- `scale`: `price`、`volume`、`amount`、`independent` 中的一种，用于前端决定坐标轴尺度。MA/BOLL 使用 `price`，成交量使用 `volume`，成交额使用 `amount`，MACD/KDJ 使用 `independent`。

### 第一批指标定义

#### 均线 `ma`

输入：

- `close`

参数：

- `windows`: 默认 `[5, 10, 20]`

输出：

- 每个窗口一条线，序列 ID 按实际参数动态生成，例如 `windows=[5, 20, 60]` 时返回 `ma5`、`ma20`、`ma60`。
- `GET /chart/indicators` 中的 `outputs` 只表示默认参数 `[5, 10, 20]` 下的输出示例，不代表固定输出全集。

计算：

```text
MA_N = close rolling mean N
```

#### 成交量 `volume`

输入：

- `vol` 或后端行情中的等价成交量字段。
- API 响应统一使用 `volume` 字段；数据源中的 `vol` 在 `MarketHistoryService` 或图表数据组装层归一化。

参数：

- 无。

输出：

- `volume`: 柱状序列。

#### 成交额 `amount`

输入：

- `amount`。如果行情数据没有 `amount` 字段，第一期仍返回 `amount` 指标 pane，但 `points` 固定为空数组，并在 `warnings` 中追加：`amount field is missing; amount series returned empty`。

参数：

- 无。

输出：

- `amount`: 柱状序列。

#### MACD `macd`

输入：

- `close`

参数：

- `fast`: 默认 `12`
- `slow`: 默认 `26`
- `signal`: 默认 `9`

输出：

- `dif`: 线。
- `dea`: 线。
- `macd`: 柱状图。

计算：

```text
EMA_fast = close ewm(span=fast, adjust=False)
EMA_slow = close ewm(span=slow, adjust=False)
DIF = EMA_fast - EMA_slow
DEA = DIF ewm(span=signal, adjust=False)
MACD = 2 * (DIF - DEA)
```

#### KDJ `kdj`

输入：

- `high`
- `low`
- `close`

参数：

- `period`: 默认 `9`
- `k`: 默认 `3`
- `d`: 默认 `3`

输出：

- `k`: 线。
- `d`: 线。
- `j`: 线。

计算：

```text
RSV = (close - lowest_low(period)) / (highest_high(period) - lowest_low(period)) * 100
K_0 = 50
D_0 = 50
K_t = (k - 1) / k * K_{t-1} + RSV_t / k
D_t = (d - 1) / d * D_{t-1} + K_t / d
J = 3K - 2D
```

KDJ 第一阶段采用更贴近国内行情软件的初始值口径：K、D 初始值均为 `50`，平滑公式等价于 `K_t = (k-1)/k * K_{t-1} + RSV_t/k`、`D_t = (d-1)/d * D_{t-1} + K_t/d`。分母为 0 时，该点 RSV 输出 `null`，K/D/J 也输出 `null`，直到出现有效 RSV。

#### 布林带 `boll`

输入：

- `close`

参数：

- `window`: 默认 `20`
- `std`: 默认 `2`

输出：

- `upper`: 上轨线。
- `mid`: 中轨线。
- `lower`: 下轨线。
- 三条序列均为 `type="line"`、`scale="price"`；第一阶段不使用 `type="band"`。

计算：

```text
MID = close rolling mean window
STD = close rolling std window
UPPER = MID + std * STD
LOWER = MID - std * STD
```

## 图表接口设计

### `GET /chart/indicators`

返回指标库元信息：

```json
[
  {
    "id": "ma",
    "name": "均线",
    "allowed_locations": ["overlay"],
    "default_location": "overlay",
    "default_params": {"windows": [5, 10, 20]},
    "outputs": [
      {"id": "ma5", "label": "MA5", "type": "line", "scale": "price"},
      {"id": "ma10", "label": "MA10", "type": "line", "scale": "price"},
      {"id": "ma20", "label": "MA20", "type": "line", "scale": "price"}
    ]
  }
]
```

`outputs` 是默认参数下的输出结构说明。实际运行时，输出数量和 ID 以 `POST /chart/data` 的 `series` 为准。

### `POST /chart/data`

请求体：

```json
{
  "asset": {"asset_type": "stock", "code": "000001.SZ"},
  "start_date": "20260101",
  "end_date": "20260131",
  "frequency": "daily",
  "adjust": "none",
  "overlays": [
    {"id": "ma", "params": {"windows": [5, 10, 20]}},
    {"id": "boll", "params": {"window": 20, "std": 2}}
  ],
  "panes": [
    {"id": "volume", "params": {}},
    {"id": "macd", "params": {"fast": 12, "slow": 26, "signal": 9}}
  ]
}
```

约束：

- `asset.asset_type` 第一阶段只允许 `stock`。
- `asset.code` 不能为空，后端会 `strip` 空白后校验。
- `start_date`、`end_date` 请求和响应均统一使用 `YYYYMMDD`，不混用 `YYYY-MM-DD`。
- `start_date <= end_date`。
- `frequency` 第一阶段只允许 `daily`。
- `adjust` 第一阶段只允许 `none`。
- `panes` 数量必须在 1 到 4。
- `overlays` 可以为空，也可以包含多个主图指标。
- `overlays` 只允许 `allowed_locations` 包含 `overlay` 的指标。
- `panes` 只允许 `allowed_locations` 包含 `pane` 的指标。
- 第一阶段禁止 `overlays` 中重复指标 ID，避免同一指标不同参数造成图例和坐标轴混乱。
- 第一阶段禁止 `panes` 中重复指标 ID，确保每个副图语义清晰。
- 未知指标返回 `400`。
- 请求字段类型或指标参数类型非法返回 FastAPI/Pydantic 的 `422`。
- 第一阶段只支持单个 `asset`。

响应体：

```json
{
  "asset": {"asset_type": "stock", "code": "000001.SZ"},
  "start_date": "20260101",
  "end_date": "20260131",
  "frequency": "daily",
  "adjust": "none",
  "candles": [
    {
      "trade_date": "20260105",
      "open": 10.1,
      "high": 10.8,
      "low": 9.9,
      "close": 10.5,
      "volume": 123456.0,
      "amount": 987654.0
    }
  ],
  "overlays": [
    {
      "id": "ma",
      "name": "均线",
      "series": [
        {
          "id": "ma5",
          "label": "MA5",
          "type": "line",
          "scale": "price",
          "points": [{"trade_date": "20260105", "value": 10.3}]
        }
      ]
    }
  ],
  "panes": [
    {
      "id": "volume",
      "name": "成交量",
      "series": [
        {
          "id": "volume",
          "label": "成交量",
          "type": "bar",
          "scale": "volume",
          "points": [{"trade_date": "20260105", "value": 123456.0}]
        }
      ]
    }
  ],
  "meta": {
    "data_count": 20,
    "indicator_count": 4,
    "generated_at": "2026-06-30T02:00:00+00:00",
    "source": "local"
  },
  "warnings": []
}
```

数值缺失时使用 `null`，不要用字符串 `"nan"`。

`meta.generated_at` 使用 UTC ISO 8601 字符串并带 `+00:00` 偏移；`meta.indicator_count` 为本次响应实际计算的 overlay 指标数量加 pane 指标数量。

如果行情没有成交额字段，`amount` pane 的响应固定为：

```json
{
  "id": "amount",
  "name": "成交额",
  "series": [
    {
      "id": "amount",
      "label": "成交额",
      "type": "bar",
      "scale": "amount",
      "points": []
    }
  ]
}
```

同时 `warnings` 包含 `amount field is missing; amount series returned empty`。

## 前端图表工作台设计指导

### 页面布局

图表工作台替代当前最小前端中的净值结果主区域，形成三层结构：

```text
┌──────────────────────────────────────────────────────────────┐
│ 顶栏：标的 / 日期 / 加载行情 / 运行回测 / 刷新历史           │
├───────────────────────┬──────────────────────────────────────┤
│ 左侧控制面板          │ 主图：K 线 + 主图指标                │
│ - 标的                │ - 固定 K 线                          │
│ - 开始/结束日期       │ - 可叠加 MA / BOLL / 后续自定义指标  │
│ - 周期/复权口径       │                                      │
│ - 主图指标多选        ├──────────────────────────────────────┤
│ - 副图数量 1-4        │ 副图 1                               │
│ - 副图 1 指标         ├──────────────────────────────────────┤
│ - 副图 2 指标         │ 副图 2                               │
│ - 副图 3 指标         ├──────────────────────────────────────┤
│ - 副图 4 指标         │ 副图 3/4                             │
└───────────────────────┴──────────────────────────────────────┘
```

移动端：

- 控制面板在上方。
- 主图在控制面板下方。
- 副图纵向排列。
- 图表区域横向不滚动，内部缩放到容器宽度。

### 主图

主图固定渲染 K 线：

- 使用 `open`、`high`、`low`、`close`。
- 阳线使用 `#A33A2B`，阴线使用 `#2F6B4F`。这是 A 股习惯：红涨绿跌。
- 缺失 OHLC 任一字段时，该交易日不画 K 线，并记录前端 warning。
- 控制面板预留周期和复权控件：周期选项为日线、周线、月线；复权选项为不复权、前复权、后复权。第一阶段只有日线和不复权可用，其余选项置灰或提示“后续支持”。

主图指标：

- 使用复选框多选。
- 第一阶段支持 `ma`、`boll`。
- 可同时叠加多个主图指标。
- 每个指标输出多条线时，在图例中展示全部输出，如 `MA5`、`MA10`、`MA20`。

### 副图

副图数量：

- 用户可选择 1、2、3、4。
- 默认 2 个副图：成交量、MACD。
- 每个副图使用一个下拉框选择指标。
- 第一阶段副图指标支持：成交量、成交额、MACD、KDJ。

副图渲染：

- 成交量、成交额使用柱状图。
- MACD 使用 `macd` 柱状图 + `dif`、`dea` 两条线。
- KDJ 使用 `k`、`d`、`j` 三条线。
- 副图高度平均分配，最小高度 140px。

### 图表技术路线

当前静态前端没有 npm 构建链。图表第一期有两种可选路线：

#### 路线 A：继续原生 SVG/Canvas

优点：

- 不引入新依赖。
- 与当前静态页面一致。
- 可完全掌控数据格式和样式。

缺点：

- K 线、坐标轴、多副图、图例、缩放会快速变复杂。
- 后续交互成本高。

#### 路线 B：引入本地 vendor 图表库文件

可选择把轻量图表库文件放入：

```text
app/web/vendor/
```

优点：

- 不需要 npm 构建链。
- K 线、线图、柱状图、坐标轴能力更稳定。
- 后续做十字光标、缩放、同步时间轴更容易。

缺点：

- 需要管理第三方文件来源和版本。
- 需要确认许可。

#### 推荐

第一阶段结束前必须定稿图表库选择，不能等到前端实现中途再决定。当前推荐路线 B，并优先选择 TradingView Lightweight Charts 的本地 vendor 文件。

推荐理由：

- 目标界面是 K 线 + 主图叠加指标 + 多副图，更接近交易图表而不是通用数据看板。
- Lightweight Charts 对蜡烛图、成交量、十字光标、时间轴同步和后续 marker 扩展更贴近需求。
- 后端响应中的 candle、line、bar/histogram、scale 字段能自然映射到 Lightweight Charts 的 series。

备选：

- Apache ECharts，本地 vendor 文件。更适合综合数据看板，但多 pane 与交易图交互需要更多适配。
- 原生 SVG/Canvas。可保底完成基础展示，但不作为推荐路线。

如果坚持零第三方依赖，则路线 A 可以完成基础展示，但后续维护成本会更高。

## 后端实施顺序

1. 新增指标模型与注册表。
2. 新增 MA、成交量、成交额、MACD、KDJ、BOLL 计算器。
3. 为每个指标写单元测试，覆盖字段缺失、空行情、参数默认值。
4. 新增 `GET /chart/indicators`。
5. 新增 `POST /chart/data`，响应包含 `frequency`、`adjust`、`candles`、`overlays`、`panes`、`meta`、`warnings`。
6. 接入 `MarketHistoryService`，返回 candles、overlays、panes、meta、warnings，并统一把数据源 `vol` 归一化为 API `volume`。
7. 增加 API 测试，覆盖合法请求、非法位置、pane 数量越界、未知指标、重复指标、日期区间错误、frequency/adjust 越界、参数类型非法。
8. 阶段 1 收尾前确认图表库。默认决策为 TradingView Lightweight Charts；如果许可或本地 vendor 管理不可接受，再降级到 ECharts 或原生实现。

## 前端实施顺序

1. 在现有 `/app` 页面增加图表工作台入口区域。
2. 实现指标库加载：`GET /chart/indicators`。
3. 实现主图指标多选。
4. 实现副图数量选择 1-4。
5. 实现每个副图的指标选择。
6. 实现 `POST /chart/data` 请求，带上当前 `frequency` 和 `adjust` 控件值。
7. 基于阶段 1 选定的图表库实现 K 线主图渲染。
8. 实现主图 MA/BOLL 叠加。
9. 实现副图成交量/成交额/MACD/KDJ 渲染。
10. 实现图例、空状态、warnings 展示。
11. 保留当前回测运行、历史列表和详情能力。

## 从当前进度到完整网站的开发路线

### 阶段 1：图表数据与指标库

目标：

- 后端具备标准指标计算能力。
- 前端能拿到 K 线和指标序列。

交付：

- `app/indicators/`
- `GET /chart/indicators`
- `POST /chart/data`
- 指标测试和 API 测试。
- 图表库决策记录：默认采用 TradingView Lightweight Charts 本地 vendor 文件；如变更，需在进入阶段 2 前更新本文档。

### 阶段 2：图表工作台前端

目标：

- 页面主图固定 K 线。
- 主图支持多个 overlay 指标。
- 副图支持 1 到 4 个 pane。

交付：

- 指标控制面板。
- K 线主图。
- MA/BOLL 主图叠加。
- volume/amount/MACD/KDJ 副图。
- 周期/复权控件模型：第一阶段只启用日线和不复权，后续扩展为周线/月线、前复权/后复权。

### 阶段 3：回测结果与行情图联动

目标：

- 回测完成后，可以用同一标的和日期加载行情图。
- 回测交易点可以叠加到 K 线图。

交付：

- 买卖点 marker。
- 历史回测详情中增加“查看行情图”。
- 图表和回测结果共享标的/日期上下文。

### 阶段 4：策略与指标开发体验

目标：

- 指标库和策略开发形成统一扩展模式。
- 新增指标或策略时，前端可以读取元信息并展示。

交付：

- 指标元信息约定稳定。
- 策略元信息 API。
- 前端策略选择从 API 获取，而不是硬编码。

### 阶段 5：完整网站化

目标：

- 从本地工具升级为完整个人网站。

交付：

- 页面导航结构：图表工作台、策略运行、回测历史、数据状态、配置说明。
- 更完整的错误页和空状态。
- 可选登录/本地访问控制。
- 部署说明和电脑 A/B 同步流程固化。

## 下一步建议

下一步先实施阶段 1：图表数据与指标库。

原因：

- 你的新需求核心是指标库和主副图选择，必须先有稳定的数据契约。
- 指标计算放后端，可以复用到后续策略选股和回测。
- 前端图表库需要在阶段 1 收尾前决定，避免阶段 2 返工；当前默认选择 TradingView Lightweight Charts。
