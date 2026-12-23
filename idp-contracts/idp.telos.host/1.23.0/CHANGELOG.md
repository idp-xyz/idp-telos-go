# idp.telos.host 1.23.0

相对 1.22.0 及更早版本：**只增不改**（第 27 批：后续轮次再给模型看会话里以前的图，idp-host D339–D342，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `RunOptions` 新增可选键 `idp.host/earlierImages` | 1 到 4 项，每项是新的辅助对象 `EarlierImage`：会话里以前的运行给过的图。需要 `toolExecution` 为 server（422）与 HOST 的凭据密钥（409），请求要带 `runId`。引用进入幂等摘要，票据不进入 |
| 新辅助对象 `EarlierImage` | `ref`（当时作为附件的引用）与 `viewTicket`（为**这一次**运行新签的查看票据，规则与 `FileAttachment.viewTicket` 相同），两个都必填，没有别的字段：名称、类型、大小、SHA-256 与敏感级别 HOST 取自当时那次运行的记录，不取自请求 |
| `RunOptions` 的描述 | 幂等摘要里以前的图只以引用进入 |
| `openapi.yaml` | `ForwardedProps` 增加同名的键；引用的契约版本改为 1.23.0。没有新的路由、状态或代码 |

行为（不属于 schema）：没有给过的引用忽略，不使请求失败；在能看图的模型那里至多再显示 2 张，每张回到它原来的那条用户消息里；被提供方因为图本身拒绝过的（带图的请求答 400 或 413，去掉图后成功）不再发送。自定义事件的 `ref` 多一种写法 `earlier:N`，`idp.host/image.refused` 的 `reason` 多一个值 `refused_before`，原因是 `provider` 时多一个 `code`（提供方怎样拒绝的，写法同 `model.error`），新事件 `idp.host/image.earlier_ignored {refs, count}`；自定义事件的名字与字段不属于 schema。

**部署顺序：先 HOST，后带这个键的调用方**（idp-workspace 的 `IDP_WORKSPACE_FILE_VIEW_EARLIER`，缺省关）。只认识 1.22.0 的 HOST 对这个键答 422，所以回滚 HOST 之前先关掉那个开关。不带这个键的使用者不需要任何改动。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。实现侧一致性测试：`contractID` 改为 1.23.0，`EarlierImage` 对上 `run.EarlierImage`，示例多一个 `RunOptions`（不带新附件的追问，带两张以前的图）。
