# idp.telos.host 1.17.0

发布：2026-12-09。生产者 idp-host；权威副本 `idp-host/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.16.0 及更早版本：**只有向后兼容的新增**（成员附的图片给能看图的模型，idp-host ADR-0001 D202–D214，设计 `docs/adr/image-input-design.md`；idp-workspace D40，`tools/validate.py` 的正反例检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `FileAttachment.viewTicket`（可选） | 所有者系统为这张图签的查看票据（`kind: view`），只用于 `image/png`、`image/jpeg` 的附件，其他类型 422；格式同 `ticket`；HOST 只读它的声明（`kind`、`tenant_id`、`run`、`file`、可选 `sensitivity`），不验签名；与 `ticket` 同样加密保存，不进运行的 input、不进幂等摘要、不进工具参数 |
| 新的事件（不属于 schema） | `idp.host/image.shown`、`idp.host/image.refused`、`idp.host/image.unsupported`（都不带图的内容）；`idp.host/tool.loop` 新增 `class: progress`（`code: steps`，`count: 15`，`action: advise`） |
| 配置（不属于 schema） | `providers[].models[].vision`、`imagePixelsPerToken`、`imageMaxTokens`、`imageMinTokens`、`imageMaxPixels`；`images:`；`files.viewUrl`、`viewCaFile`、`viewInsecure` |

**部署顺序：先 HOST（1.17.0），再在 Workspace 打开 `IDP_WORKSPACE_FILE_VIEW=on`；回滚 HOST 之前先把开关关掉**（只认 1.16.0 的 HOST 对未知字段 `viewTicket` 回 422）。
