# idp.telos.workspace 1.5.0

发布：2026-12-01。生产者 idp-workspace；权威副本 `idp-workspace/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.4.0 及更早版本：**只有向后兼容的新增**（idp-workspace ADR-0001 D32，配合 `idp.telos.host` 1.13.0，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `InboxItem` 新增可选的 `knowledgeSources` | 已完成的运行给过编号的知识来源（`n`、`title`、`documentId`、`where`、`source`、`cited`），至多 100 条，`n` 与 `sources` 的 `n` 来自 HOST 的同一个计数器 |
| `InboxItem` 新增可选的 `unlistedCitations` | 回答引用了、线程里给过、但两个列表里都没有的编号（`unverifiedCitations` 是没有人给过的编号） |
| 新的辅助对象 `KnowledgeSource` | 同 `idp.telos.host` 1.13.0 的 `KnowledgeSource` |
| `RunSource` 新增可选的 `webN` | idp-web 给该地址的编号，只供核对；`n` 与引用编号的上界改为 999999（与 HOST 一致） |

迁移 0008（Workspace）给 `inbox_items` 加两个可空列。
