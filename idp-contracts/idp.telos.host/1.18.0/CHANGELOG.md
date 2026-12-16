# idp.telos.host 1.18.0

发布：2026-12-16。生产者 idp-host；权威副本 `idp-host/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同；`openapi.yaml` 是 `idp-host/api/openapi.yaml` 的同一份副本（契约之外，随版本放在一起）。

相对 1.17.0 及更早版本：**只有向后兼容的新增**（第 2 批：交给成员的文件分两段交付，idp-host ADR-0001 D268 起，idp-sandbox ADR-0001 D44–D50，设计 `docs/adr/delivered-files-design-v2.md`）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| 新的辅助对象 `StagedDelivery` | 交付服务的暂存工具对它保管的文件说的话（生产者 idp-sandbox，消费者 HOST）：`stage`、`sha256`、`name`、`size`、`mediaType`、`verdict`、`detail`、`forms.full`、`checked`。`forms.full` 是 UTF-8 文字，被 U+001E 分成段：段与段之间永远不拼，消费者必须逐段检查 |
| 工具输入 Schema 的 `format` 登记（`registry.json` 的 `formats`） | `idp-delivery-commit`、`idp-delivery-discard`（只有 HOST 调用的提交与丢弃工具的 `stage` 属性）；`idp-file-name`、`idp-pdf-name`（第 1 批引入的文件名标记，此前没有登记） |
| 新的事件（不属于 schema） | `idp.host/file.withheld {toolCallId, reason}`；`idp.host/file.delivered` 的可选 `checked`（`text`、`partial`、`image`） |
| 配置（不属于 schema） | `gateways[].deliveries[] {stage, commit, discard}`（`target__tool` 形式的名字）；`toolTimeoutSeconds`（配了 `deliveries` 时不小于 55） |

**部署顺序：HOST（1.18.0）与沙箱在同一个窗口上线（沙箱开关 `IDP_SANDBOX_STAGED_DELIVERY=1` 两个实例都先关着），然后重新发现并批准沙箱 target 的目录；期间沙箱 target 的所有工具都不可用，不只是交付。** 先把提交、丢弃两个工具按确切名字授给 HOST 的角色，网关的 `hostOnlyTools` 加 `sandbox__sandbox_delivery_*`，最后给 HOST 配 `deliveries`。回滚：先去掉 HOST 的 `deliveries`，再关沙箱的开关，重新发现、批准。

**修订（同一版本，尚未被任何消费者固定）：** `StagedDelivery` 被拒时可以带 `stage`（服务已丢弃，HOST 不会提交也不会丢弃它）；`sha256` 要么是 64 位十六进制，要么不出现，空串无效。
