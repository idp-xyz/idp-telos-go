# idp.telos.host 1.19.0

只增不改（第 7 批：界面结果处理器，idp-host D297–D310）。

- `Output` 新增可选 `surface`（定义 `Surface`、`SurfaceSource`）：结构化输出的 Agent 交出 A2UI 组件图，HOST 在模型之外经只读的数据工具取数、绑定，发 `activityType` 为 `a2ui-surface` 的 `ACTIVITY_SNAPSHOT`。
- 有 `surface` 时 `schema` 与 `activityType` 不许写，`delivery` 必须是 `activity`，`maxBytes` 至多 65 536、`maxDepth` 至多 32；所以 `Output` 的 `required` 只剩 `format`，没有 `surface` 时 `schema` 仍必填。

不属于 schema 的接口变化（详见 schema.json 的总说明与 RUNBOOK）：

- 事件 `idp.host/surface.bound` 与 `idp.host/surface.checked`；`idp.host/output.invalid` 的 `stage` 新增 `graph`、`bind`，另有可选 `kind`。
- `RUN_ERROR` 的 `code` 新增 `surface.source_unusable`、`surface.fetch_failed`。
- 调用方不能用 `eii_` 开头的消息 id。
- 运维配置 `gateways[].dataTools`。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。
