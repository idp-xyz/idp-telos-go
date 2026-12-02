# idp.telos.cmi 1.8.0

发布：2026-12-02。生产者 idp-cmi；权威副本 `idp-cmi/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.7.0 及更早版本：**只有向后兼容的新增**（知识库 KB5：相同内容只入一份、压缩包导入、对出处的报错、文档大纲、成员可见的库；idp-cmi ADR-0001 D81 与它的补充，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `KnowledgeDocument` 新增可选的 `aliases`、`duplicateOf` | 别名（同一库里内容相同的文件的路径）列在被它们重复的那一版上；别名占位的那一版带 `duplicateOf`（`documentId`、`uri`，失效时有 `reason`） |
| `KnowledgeDocument.status` 增 `duplicate`、`orphaned` | `duplicate`：别名占位（没有文字、没有原件、不进索引、不计配额）；`orphaned`：它对上的那份文档不在了（`withdrawn`、`expired`、`erased`、`failed`、`replaced`） |
| 新的根对象 `OriginalDuplicate` | `PUT .../original` 遇到重复时的答案：`{duplicateOf: {documentId, uri}}` |
| 新的根对象 `KnowledgeImport` | `GET /v1/knowledge/imports/{id}`：状态、分页的条目（路径、uri、documentId、duplicateOf、error）、整个任务的计数与下一页游标 |
| 新的根对象 `KnowledgeReport` | 对出处的报错（`where`、`text` 是报错人的个人数据，主体擦除时清掉） |
| 新的根对象 `DocumentOutline` | 现行版本的位置列表（`locator`、`label`、`chunkCount`），不含正文 |
| 新的根对象 `MemberKnowledgeBase` | 成员可见的库，带 `canWrite` 与 `canManage` |

行为与部署（契约之外）：迁移 0022；导入的上限（压缩包 128 MiB，每人 3 个、每租户 10 个、排队合计 1 GiB，条目 1000 个、单个 50 MiB、压缩比 100）；CMI 的内存限制要升到 1.5 GiB 并设 `GOMEMLIMIT=1300MiB`；对象存储里 `kb-import/` 前缀归导入任务专用。见平台的 RUNBOOK。
