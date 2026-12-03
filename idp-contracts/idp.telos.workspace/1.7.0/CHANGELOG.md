# idp.telos.workspace 1.7.0

发布：2026-12-02。生产者 idp-workspace；权威副本 `idp-workspace/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.6.0 及更早版本：**只有向后兼容的新增**（H6，idp-workspace ADR-0001 D37，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| 新的根对象 `ConversationDeletion` | 会话列表答案里的 `deletions`：删除任务的状态 `deleting`、`awaiting_session`、`done` 等 |
| 新的根对象 `Erasure`、辅助对象 `ErasureDomain` | 统一的擦除记录（角色 `ws-eraser`，四眼，主体只以 HMAC 保存） |

已删的会话与运行对成员本人回 410 `GONE`（对别人仍是 404）；迁移 0009。
