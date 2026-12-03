# idp.telos.host 1.16.0

发布：2026-12-03。生产者 idp-host；权威副本 `idp-host/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.15.0 及更早版本：**只有向后兼容的新增**（H1–H3：思考强度、结构化输出与 `ACTIVITY_SNAPSHOT`，idp-host ADR-0001 D127–D135，设计 `docs/adr/host-structured-output-design.md` 第 9 节，`tools/validate.py` 的正反例检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `ModelProfile.effort`（可选） | `off`、`low`、`medium`、`high`；只由发布件设定，运行请求与 `forwardedProps` 都不能设；只有不带任何工具的发布件可以填；每个模型对应的请求片段由 HOST 的部署配置给出 |
| `Definition.output`（可选）、新的辅助对象 `Output` | 结构化输出：JSON Schema 的可移植子集、`delivery`（`message` 或 `activity`）、`activityType`、`maxBytes`、`maxDepth`、`maxAttempts`；声明了它的 agent 没有任何工具，不能作为子 agent |
| 新的事件（不属于 schema） | `ACTIVITY_SNAPSHOT`（`messageId` 为 `act_<runId>`，`replace` 为 true）、`CUSTOM idp.host/output.invalid`（只带阶段与位置）；`idp.host/model.usage` 带 `effortRequested`、`effortApplied`；运行的失败码 `OUTPUT_INVALID` |
| 线程消息 | 活动交付留下的助手消息带 `kind: "activity"` 与 `activityType`，不是 agent 的文字 |

迁移 0019 保存 schema 的原文（键的顺序有意义）。HOST 的部署配置新增 `providers[].structuredOutput` 与 `providers[].models[].effort`（见 HOST 的 README）。
