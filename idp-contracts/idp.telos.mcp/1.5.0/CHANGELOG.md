# idp.telos.mcp 1.5.0

发布：2026-12-02。生产者 idp-mcp；权威副本 `idp-mcp/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.4.0 及更早版本：**没有 schema 的变化，只有 `InvocationRecord` 的说明**（H6，idp-mcp ADR-0001 D55）。

| 变更 | 内容 |
|---|---|
| `InvocationRecord` 的说明 | 调用记录有保留期（缺省 90 天，`IDP_INVOCATION_RETENTION`）；主体擦除后 `subject`、`actor` 是标记，`resources/read` 的原始 URI 被删；`argsDigest` 是租户密钥下的 HMAC |

擦除接口 `POST /api/v1/erasures`（角色 `mcp-eraser`，四眼，`Idempotency-Key` 必带）不属于 schema；迁移 0011 需要在低峰执行。

行为（不属于 schema）：新路由 `POST /api/v1/api-keys/{id}/revoke`（管理员，有审计）；擦除的请求与批准遇到网关当前或期望的 Release 里仍有此人未吊销的数据面 API 密钥时回 409 `SUBJECT_HAS_ACTIVE_KEY`；不接受的主体值回 422；擦除批准之后到的记录按标记入库（`args_digest` 为空），将来的 `at` 取现在，早于保留期的记录丢弃；除擦除路由外的注册服务路由都要 operator、reviewer 或 admin。
