# idp.telos.host 1.24.0

相对 1.23.0 及更早版本：**只增不改**（浏览器第 2 层的 L2-4a：数据流向规则，idp-host D347–D357）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `ContextPolicy` 新增可选键 `package` | `on`（缺省，行为与以前相同：创建运行时向 CMI 解析一个上下文包）或 `off`：创建时不取上下文包，`tools` 里的知识工具照常可用，第一次向 CMI 取数是模型调用它们的时候——这样的运行开始时没有内部数据。`off` 需要 `tools` 非空；只对那个包有意义的设置不能同时写（`onError`、`onStale`、`rewrite: model`、`maxTokens`、`kinds`），发布时拒绝。schema 里是一条 `if/then`：不带 `package` 的文档与 1.23.0 完全一样 |
| `openapi.yaml` | `ContextPolicy` 多同名的键；引用的契约版本改为 1.24.0。没有新的路由、状态或代码 |

事件（不属于 schema，写在 schema 顶部的描述里）：

- 新事件 `idp.host/internal_data.read {reason, toolCallId?, tool?}`：这次运行从这里起算作"读过内部数据"。`reason` 是固定的词——创建时就算的 `attachments`、`context`、`context_refresh`、`execution_ref`、`a2a`、`caller_messages`、`earlier_run`、`parent_run`、`not_recorded`（旧版本创建的运行，或不认识的值）；运行中发出了一个内部调用的 `tool_call`（这时才带 `toolCallId` 与 `tool`）。只有带着受管工具的运行会发，成为已标记时发一次（worker 在两次写入之间崩溃时可能再发一次）。
- `idp.host/tool.denied` 的 `reason` 多两个固定的词：`internal_data_read`（受管的工具在读过内部数据之后不许再用）、`address_limit`（这次运行为模型自己写的、或来自内部数据的地址已经请求过 10 次确认）。
- `idp.host/confirmation.required` 对受管的工具多两个键：`internalDataRead`（布尔）与 `addressOrigin`（参数里有 http(s) 地址时才有：`member`、`page`、`internal`、`agent`——按"谁先有这个地址"判，模型先写过的不算网页上的）。`RUN_FINISHED` 里的 interrupts 不变。

行为（不属于 schema）：运维在 HOST 的配置里按网关给三张名单——`publicResultTools`（结果是公开网页内容的工具）、`guardedTools`（受管的工具）、`afterInternalTools`（读过内部数据之后还许用的受管工具，逐个写全名）。三张都不写时，除了每次运行多存一个值（`runs.input.internalData`）之外什么都不变。

**部署顺序：先 HOST，后登记受管的工具。** 升级之前创建的线程没有存这个值，一律按"读过内部数据"处理：要让受管的工具自由使用，成员得开一段新对话。这条规则只管受管的工具；已标记的运行仍可以往联网搜索里写任意文字、调用能写的连接器（运营方把能写的连接器列进 `confirmTools`，或不配给带受管工具的智能体）。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。实现侧一致性测试：`contractID` 改为 1.24.0，示例多一个 `ContextPolicy`（`package: off`，带三个知识工具）。
