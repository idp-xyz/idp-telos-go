# idp.telos.host 1.21.0

只增不改（第 9 批：界面数据的刷新与成员改参数，idp-host D313–D319）。

新的辅助对象（已有的一个没动）：

| 对象 | 内容 |
|---|---|
| `SurfaceRefreshRequest` | `POST /v1/runs/{id}/surface/refresh` 的体：可选的 `set`，数据模型路径到整数、布尔、字符串或 `null`；`{}` 沿用先前设的，`null` 取消 |
| `SurfaceView` | 刷新的答案，也是 `GET /v1/runs/{id}/surface` 的答案：`snapshot`（整条 `a2ui-surface` 快照，`messageId` 与原运行的相同）、`bound`、`asOf` |
| `SurfaceBound`、`SurfaceBoundSource`、`SurfaceInput` | `idp.host/surface.bound` 的值，1.21.0 起进 schema：来源多一种 `member`；`inputs`（成员可以设的路径、种类、范围）与 `refresh: true`，两个都有或都没有 |

接口变化：

- 新路由 `POST /v1/runs/{id}/surface/refresh`（同步，至多 45 秒，不建运行、不调模型）与 `GET /v1/runs/{id}/surface`（从没刷新过是 404）。只有运行的属主本人，租户管理员也是 404。
- 新代码：409 `surface.refresh_unavailable`、`superseded`，422 `surface.set_invalid`；`surface.source_unusable`（409）与 `surface.fetch_failed`（502）也由这个接口返回。
- 成员自己的界面运行的 `idp.host/surface.bound` 从此带 `inputs` 与 `refresh`；1.21.0 之前保存的事件没有，读事件的一方要能接受。

迁移 0022（idp-host）：迁移之后上一版的副本重启会拒绝启动。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。
