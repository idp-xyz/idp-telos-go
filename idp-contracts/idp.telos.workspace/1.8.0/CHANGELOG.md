# idp.telos.workspace 1.8.0

发布：2026-12-22。生产者 idp-workspace；权威副本 `idp-workspace/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.7.0 及更早版本：**只有向后兼容的新增**（第 9 批，idp-workspace ADR-0001 D53–D57，配合 `idp.telos.host` 1.21.0，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| 新的根对象 `SurfaceRefresh` | `POST /v1/workspaces/{ws}/runs/{run}/surface/refresh` 的体：恰好一个键 `set`，数据模型路径到整数或 `null`，至多 16 个路径 |

这个路由与 `GET /v1/workspaces/{ws}/runs/{run}/surface` 的答案是 idp-host 的 `SurfaceView`（`idp.telos.host` 1.21.0），原样转发，不在这里重新定义。
