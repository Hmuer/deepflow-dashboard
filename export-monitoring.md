# 数据输出监控口径

> 适用版本：0.182+。实现见 `server.py` 的 `_build_search_monitor()` / `_build_export_monitor()`；
> 页面见 `static/operations.html` 的「数据输出监控」区块；邮件见 `report_render.py`。
> DeepFlow 代码依据：commit `e390150f02d3cf690f28505e26b8df61311f54a1`（v6/v7 源码核对）。

## 1. 监控范围

数据输出监控分两类，语义不同，页面与邮件均分开呈现：

1. **数据搜索输出（API / MCP）**：SQL API、PromQL API、Trace Completion API、MCP Server。
   它们走 API 访问通道，**不是 exporter**；MCP 只是 API 的一种访问入口。
2. **导出输出（Exporter）**：OpenTelemetry Exporter（OTLP）、Prometheus Remote Write、Kafka Exporter。

0.183 起运营页与报表已移除原「数据推送」模块（Prometheus / 外部指标 / UDP 写入）；`exports` 只包含数据搜索输出与导出输出监控，不要再引用 `pushes` / `ext_tables`。
0.186 起运营页与报表已移除 `Exporter Config` 配置入口区块，`exports` 不再返回 `missing_configs`（队列有上报但 exporter 无记录时仍通过 `warnings` 提示）。
0.187 起运营页与报表已移除「导出明细 / 导出配置明细」逐节点表格，`exports` 不再返回 `rows`；协议汇总仍由 `protocols[]` 提供，导出队列仍由 `queues[]` 提供。

## 2. 数据搜索输出（`exports.search`）

- 来源：`apientry` 调用（不按 `tag.http_referer`、`tag.username` 过滤）。
  只覆盖进入 DeepFlow apientry 统计且 `tag.app_url` 可识别的请求，可能漏报，不等于完整调用量。
- 查询：按 `tag.app_name + tag.app_url` 取 Top1000 行，`INCLUDE_HISTORY: False`，再在本地按 URL 归类求和。
  `API 调用 Top` 展示「功能 × 数据表 × API」组合 Top20；搜索卡按 Top1000 聚合，因此可能包含未进入 Top20 的 URL。
  行数超过 1000 时归类结果可能被截断。
- 归类规则：
  - SQL API：路径为 `/v1/query`（含 `/v1/query/` 及 `/v1/query/*`）。
  - PromQL API：`/prom/api/v1/query`、`query_range`、`label/<name>/values`、`series`。
  - Trace Completion API：`POST /v1/stats/querier/tracing-completion-by-external-app-spans`。
  - MCP Server：`server/mcp NewStreamableHTTPServer`，MCP 请求走 API 访问通道；优先按 `tag.app_name=mcp` 识别，并兼容 host 或路径段含 `mcp`、host 以 `df-claw` 开头（demo 的 MCP 请求 `tag.app_name=mcp`、host 为 `df-claw` / `df-mcp`，仅按 URL 的正则会漏掉）。MCP 优先于其他路径规则。
- 只汇总正调用量的 URL 行；`has_data=false`、`count=null` 表示窗口内无匹配记录，不能当作 0。

## 3. 导出输出（`exports`）

### 3.1 Exporter 指标

- 来源：`deepflow_server_ingester_exporter`，按 `tag.host`、`tag.type`、`tag.index` 分组；`INCLUDE_HISTORY: False`，`TOP 1000`。
- 协议映射：
  - `otlp` / `opentelemetry` / `open_telemetry` / `otel` → `otlp`，展示 **OpenTelemetry Exporter**，单位 **Span/秒**。
  - `prometheus` / `promethues` → `prometheus`，展示 **Prometheus Remote Write**，单位 **样本/秒**。
    DeepFlow 7.1 的 `tag.type` 实际拼写为 `promethues`，必须兼容；出现时页面给出识别提示。
  - `kafka` → `kafka`，展示 **Kafka Exporter**，单位 **消息/秒**。
  - 其他值归一后展示「其他协议 · key」/「未知协议」，避免静默丢弃。
- 计算：
  - 每秒成功量 = `sum(send_count) / window_seconds`
  - 每秒丢弃量 = `sum(drop_count) / window_seconds`
  - 批次失败率 = `failed_batches / (send_batches + failed_batches)`；`send_batches` 取 `send_batch_count`，`failed_batches` 取 `drop_batch_count`。
    分母 ≤ 0 显示「无发送批次」。
  - 接收调用次数 = `sum(recv_count)`（每次 Put 计 1，可含空批次，不等于条数）。
  - 发送耗时 = `sum(export_used_time_ns) / 1e6`（毫秒）。
  - 上报次数 = `Count(row)`；默认每 10s 上报一次，窗口期望约 `window_seconds / 10` 次；
    实际低于期望 90% 标记「上报次数偏少（有缺报）」，此时速率可能偏低。

### 3.2 OpenTelemetry 口径限制

- DeepFlow 当前版本只定义、**从不累加** `drop_batch_count`，因此 OTel 的批次失败率不可用，固定显示「未上报」。
- OTel 失败路径中，gRPC Export 失败按批次把 `drop_count` 加 1，编码失败按失败项增加（一次可能 +N）；
  因此 `drop_count` 是**批次/条混合的失败事件**，不是失败 Span 数。
  因此页面显示「失败事件 N 次（非 Span 数，不计算丢弃率）」，不得用 `drop_count` 计算 Span 丢弃率。
- 1 ExportItem = 1 Span；默认 batch-size 为 32。

### 3.3 导出队列

- 来源：`deepflow_server_ingester_queue`，`tag.module` 匹配
  `^(prometheus|kafka|otlp|opentelemetry)_exporter_[0-9]+$`，按 `tag.host`、`tag.module`、`tag.index` 展示。
- 字段：`in`/`out`/`overwritten` 为窗口合计，`pending` 取窗口峰值；单位可能是队列刷新周期的增量，不等同于 exporter 的条数。
- 队列按 `(host, protocol, config_index)` 与 exporter 行关联；队列有上报而 exporter 表无对应行时给出「有队列上报但 exporter 表无记录」告警。
- `overwritten` 与 `drop_count` 单位不同，**不能相加**。`overwritten > 0` 时即使 `drop_count = 0` 也需排查。
- 查询失败时独立显示「导出队列指标查询失败，不能当作无队列积压或 0」，不得渲染空队列。

## 4. 状态与展示语义

| 场景 | 展示 | 含义 |
|---|---|---|
| 查询失败 | 查询失败 / 指标查询失败，不能当作无上报或 0 | 指标查询报错，不能下结论 |
| 响应缺该协议统计 | 未接入监控 / 当前响应未返回该协议统计，不能当作 0 | 旧响应或采集未接入 |
| 查询成功但无上报 | 无上报 / 窗口内无上报记录，不能当作 0 | 未启用或窗口内无数据 |
| 搜索窗口无命中 | 无调用记录 | 无匹配调用，不等同 0 |
| 旧响应缺搜索统计 | 统计未返回 | 响应不含数据搜索统计 |
| 命中 URL 但次数为空 | 统计缺失 / 统计缺项 | 数据不完整 |

- “无上报/无记录”≠ 0；查询失败必须单独呈现，不能折叠成无数据。
- 无上报时先确认导出配置 `enabled: true`、组织、时间范围与 `tag.type` 实际值。
- 搜索与导出查询错误分别写入 `exports.search.errors` / `exports.errors`，并用 `query_failed`、`exporter_query_failed`、`queue_query_failed` 区分。

## 5. 接口字段与消费方

`GET /api/ops` 顶层 `exports`：

- 导出：`window_seconds`、`expected_reports`、`protocols[]`、`queues[]`、`warnings[]`、`errors[]`、`exporter_query_failed`、`queue_query_failed`。
- 搜索：`exports.search` = `window_seconds`、`query_failed`、`items[]`、`errors[]`、`warnings[]`。
- `protocols[]` 固定先返回 `otlp`、`prometheus`、`kafka`，再追加其他协议；协议内速率只在同协议内汇总，不同单位不混算。
- 页面与邮件共用同一响应；旧响应缺少新字段时，前端按兼容逻辑展示「统计未返回 / 未接入监控」，不能把缺失当 0。

## 6. 已知限制

- 搜索分类依赖 `tag.app_name` 与 `tag.app_url` 路径/主机规则，非 HTTP 或 URL 不可识别的调用可能漏报；SQL / PromQL / MCP 的请求体内容不入指标，无法拆出具体数据表。
- 搜索按 Top1000 聚合，可能截断；`API 调用 Top` 仅 Top20，两者范围不同。
- MCP 调用量较低时通常不会进入组合 `API 调用 Top20`，但搜索卡按 Top1000 聚合，仍可能展示 MCP 调用；
  两个列表范围不同，不能用 Top20 中是否出现 MCP 判断其是否被使用。MCP 行在 Top 表中也没有 `tag.db/tag.table`，数据表显示「未上报」。
- 真实环境验证受 demo 数据影响：30 天窗口较慢（约 157 秒）；1h 窗口可能全为无上报/无调用记录。
  演示数据仅用于验证接口结构与展示，不代表生产 exporter 实际配置。
