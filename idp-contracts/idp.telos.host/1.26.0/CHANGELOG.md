# idp.telos.host 1.26.0

相对 1.25.0 及更早版本：**只增不改，没有改动任何形状**（替成员填表的 W-b，idp-host D424）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `schema.json` | 只有 `$id`、标题与顶部的描述 |
| `openapi.yaml` | 引用的契约版本改为 1.26.0，事件的说明多一段。没有新的路由、状态或代码 |

事件（不属于 schema，写在 schema 顶部的描述里）：

- `idp.host/confirmation.required` 对受管的工具（运维配置 `gateways[].guardedTools`）多一个键 `argumentOrigins`：参数里每一个非空的字符串在哪里出现过。它是一个对象，键是指向同一事件的 `arguments` 的 JSON Pointer（RFC 6901，例如 `/fields/0/value`），值是五个词之一：
  - `short`：去掉两头空白之后不足 4 个字符，说不出来历；
  - `internal`：内部工具的结果或运行的上下文里有。最先判：同时在别处出现也是它；
  - `member`：成员的消息里有；
  - `page`：公开网页的结果里有，而且在那之前模型没有写过；
  - `agent`：都没有，是模型写的或拼的。
- 比的是整个数、整个词；一串空白当一个空格；内部结果里 JSON 的转义读出来再比。
- 不止 512 个字符串、指针合计超过 64 KiB、或线程太长比不完时，**整个键不出现，从不只给一部分**。消费者对没有给的、不认识的来历，一律按最要小心的写。
- 词说的是这段文字在哪里有，不是它可不可以给出去：成员自己的秘密也是 `member`。
- 与 `addressOrigin` 一样只在事件上，`RUN_FINISHED` 里的 interrupts 没有；`addressOrigin` 不变。

**部署顺序：先 HOST，后 Workspace，然后才在网关授权 `browser_submit`。** 没有这个键时，Workspace 的卡片每一行都写"看不出来历，请当心"。没有迁移，没有新的设置；HOST 单独回滚不影响别的。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。实现侧一致性测试：`contractID` 改为 1.26.0，示例只改了描述里的版本号。
