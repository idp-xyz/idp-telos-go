# idp.telos.host 1.14.0

发布：2026-12-02。生产者 idp-host；权威副本 `idp-host/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.13.0 及更早版本：**只有向后兼容的新增**（`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| 新的辅助对象 `SourceLocator` | CMI 的结构化位置（`headings`、`page`、`slide`、`sheet`、`range`、`table`），与 CMI 大纲项的 `locator` 同形 |
| `KnowledgeSource` 新增可选的 `locator` | 知识来源的结构化位置；`where` 仍是给人看的一行。Workspace 用它在文档页里按位置打开 |
