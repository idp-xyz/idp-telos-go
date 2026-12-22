# idp.telos.host 1.20.0

只增不改（第 8 批：界面快照带币种，idp-host D312）。

schema 的形状与 1.19.0 相同：只有 `$id`、`title` 与说明变了（事件不属于 schema）。

接口变化（事件与编译规则）：

- `a2ui-surface` 快照的 `content` 在 `a2ui_operations` 之外带 `currency`（发布件 `output.surface.currency`）与 `minorDigits`（该币种最小单位的小数位数）。两个键要么都有、要么都没有；1.20.0 之前保存的事件两个键都没有，读事件的一方要能接受。
- `output.surface.currency` 不在 idp-eii 币种表（`catalog/currencies.json`）里的发布件编译时拒绝（API 422）；1.19.0 下已经编译过的这类发布件不再能打开。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。
