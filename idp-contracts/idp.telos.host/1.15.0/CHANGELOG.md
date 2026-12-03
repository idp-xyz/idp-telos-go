# idp.telos.host 1.15.0

发布：2026-12-02。生产者 idp-host；权威副本 `idp-host/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.14.0 及更早版本：**只有向后兼容的新增**（H6：删除会话与主体擦除，idp-host ADR-0001 D102–D107，平台设计 `docs/adr/h6-erasure-design.md`，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| 新的辅助对象 `Erasure`、`ErasureDomain` | `POST /api/v1/erasures` 与 `GET /api/v1/erasures/{id}` 的记录：状态 `awaiting_approval`、`pending`、`verified`、`failed`，各域的进度，请求人、批准人，**理由只有摘要**，**没有主体**（主体以租户密钥下的 HMAC 保存，不在应答里） |
| 新路由（不属于 schema） | `DELETE /v1/threads/{id}`（成员删自己的会话树，204）、`/api/v1/erasures*`（角色 `host-eraser`，四眼，必带 `Idempotency-Key`） |
| 新的状态 410 | 删除的会话与运行：创建、重放、续读一律 410（对别人仍是 404） |

迁移 0018 需要在低峰执行（见平台的 RUNBOOK）。
