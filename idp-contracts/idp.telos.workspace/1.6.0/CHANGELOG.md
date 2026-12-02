# idp.telos.workspace 1.6.0

发布：2026-12-02。生产者 idp-workspace；权威副本 `idp-workspace/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.5.0 及更早版本：**只有向后兼容的新增**（知识库 KB5 的页面与路由，idp-workspace ADR-0001 D35、D36，配合 `idp.telos.host` 1.14.0 与 `idp.telos.cmi` 1.8.0）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| 新的根对象 `KnowledgeBaseList`、辅助对象 `KnowledgeBase` | `GET /v1/knowledge/bases`：成员看得到的库，带 `canWrite`、`canManage`（原样来自 CMI） |
| 新的辅助对象 `SourceLocator` | 同 `idp.telos.host` 1.14.0 |
| `KnowledgeSource` 新增可选的 `locator` | 收件箱事项里知识来源的结构化位置 |

新路由 `/v1/knowledge/...`（成员本人的令牌调 CMI）与页面（我的知识库、知识库管理、文档页、报错）不属于 schema。
