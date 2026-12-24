# idp.telos.host 1.25.0

相对 1.24.0 及更早版本：**只增不改**（运行中插话，idp-host D400–D406；整棵运行树的 token 上限与结构化委派，D410–D412、D420–D422）。旧版本的文件保留，状态 SUPERSEDED。

## 运行中插话

| 变更 | 内容 |
|---|---|
| 新对象 `RunMessage` | `POST /v1/runs/{id}/messages` 的应答：`messageId`、`runId`、`state`（`waiting`、`delivered`、`undelivered`）、`step`（只有 `delivered` 有）、`createdAt` |
| `AgentRun` 新增可选键 `undeliveredMessages`（新对象 `UndeliveredMessage`：`messageId`、`content`、`createdAt`） | 运行结束时还没有交给任何一步的消息，1 到 20 条；只有终态而且有的运行带它（`GET /v1/runs/{id}` 与线程的运行列表） |
| `openapi.yaml` | 新路由 `POST /v1/runs/{id}/messages`（202、200、400、404、409、422）；`Message.kind` 多 `interjection`；引用的契约版本改为 1.25.0 |

事件与消息（不属于 schema，写在 schema 顶部的描述里）：

- 新事件 `idp.host/message.received {messageId, content, createdAt}`：收下了，等下一步。
- 新事件 `idp.host/message.delivered {messageId, step}`：交给了这一步，写在它的 `STEP_STARTED` 之后。到运行的终止事件为止没有它的，就是没有送达。
- 送达的消息在线程里是 `role: user`、`kind: "interjection"`，id 就是 `messageId`。经 AG-UI 把整段对话重发的调用方要沿用这个 id，否则会存两份。
- `idp.host/run.sources` 在一次运行里可能出现两次（正要结束时又来了一条消息），**以最后一条为准**。

行为（不属于 schema）：只有运行的属主能发，管理员也是 404；`Idempotency-Key` 必填，同键同内容的重发先答；每条 1 到 16,000 个字符，每次运行累计 20 条；插话不是确认，不转给子智能体，不延长时限、步数与 token 上限。409 的代码：`CONFLICT`、`RUN_ENDED`、`RUN_ENDING`、`MESSAGE_NOT_TAKEN`、`MESSAGE_LIMIT`。会话忙时创建运行仍是 409。

发给模型的对话里，每个工具调用后面都有而且只有一条回答（D406）：没有结果的调用由 HOST 补一句，线程本身不改。以前在调用等确认时停下的运行，会让那段会话之后的每次运行都以 `MODEL_ERROR` 失败。

## 整棵运行树的 token 上限与结构化委派

| 变更 | 内容 |
|---|---|
| `Limits` 新增可选键 `maxTokensPerTree` | 1 到 1,000,000,000：以本发布的运行为根时，根运行和它下面所有子智能体运行合计的 token 上限。没写就用租户策略的同名项，两处都没有是不限。子智能体自己发布里的这一项，在它作为子运行时不看。`maxTokensPerRun` 的含义不变 |
| `SubagentRef` 新增可选键 `brief` | `text`（缺省，行为与以前相同：一段 `input`）或 `structured`：给模型的工具参数是 `goal`、`context`、`boundaries`、`expected`（`goal` 与 `expected` 必填，各至多 8,000 个字符，别的键拒绝），HOST 排成固定标题的一段文字，本地与远端 A2A 智能体收到的一样。写明 `text` 与不写是同一个定义，编译出的发布件里没有这个字段 |
| `openapi.yaml` | 智能体定义多同名的两个键；租户策略多 `maxTokensPerTree`（0 = 不限）。`PUT /api/v1/policy` 是整份替换：不带这一项就归零，与别的字段一样。这两项没有新的路由、状态或代码 |

这两项没有新的事件与事件字段。

行为（不属于 schema）：

- 到了整棵树的上限：没有委派过的运行以 `BUDGET_EXCEEDED` 失败（`the task's token cap is reached`）；委派过的运行得到一次不带工具的收尾步，用手头已有的写出回答，照常 `COMPLETED`，一个字都没写才以 `BUDGET_EXCEEDED` 失败。上限之后的新委派（本地的、远端的）被拒绝，作为工具的错误结果交给模型，运行继续。每日预算照旧能拦，收尾步也拦。
- 收尾步与运行中插话：收尾步是最后一步，它开始时等着的消息由它读到；之后再发来的得到 409 `RUN_ENDING`。已经给出回答、为一条消息接着走的运行，不会因为这个上限变成失败。
- 上限是软的：用量在步骤结束时计入，并行的子运行各自可能多跑一步。远端 A2A 智能体用了多少 token HOST 不知道，不计。
- `brief: structured` 时，结果后面有一条 HOST 写的注记（完成与否、错误码、步数、工具调用数与失败数，并要求对照所要的内容核对），在不可信包裹之外；子智能体失败或被取消而写过文字的，最后那段话作为结果带回。有这种引用的运行，以及线程里有这种注记的运行，`toolResults: off` 抬高到 `wrap`。
- 两个字段都不写的发布，摘要与发给模型的请求与以前逐字节相同。

## 部署顺序

**先 idp-workspace，后 HOST，再发布写了新字段的智能体。** 旧的 Workspace 把等确认期间的 `message.received` 当成"运行继续了"；旧的 HOST 拒绝打开写了新字段的发布件（未知字段）。迁移 0023 与 0024 必须同时发：先到 0024 的库会跳过后来的 0023。旧程序不能在新库上启动，退回上一版要恢复数据库备份，备份之后收下的插话会丢。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。实现侧一致性测试：`contractID` 改为 1.25.0，示例多三个 `RunMessage`、一个带 `undeliveredMessages` 的 `AgentRun`、一个 `AgentRelease`（`clearance-lead`：`maxTokensPerTree` 1,000,000，一个本租户的与一个远端的子智能体，都是 `brief: structured`）。
