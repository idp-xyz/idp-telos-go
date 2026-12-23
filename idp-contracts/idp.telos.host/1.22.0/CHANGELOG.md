# idp.telos.host 1.22.0

相对 1.21.0 及更早版本：**只改描述，没有改动任何形状**（第 26 批，idp-host D331–D336，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `ModelProfile.effort` 的描述 | 原文说 `off` 以外的档位只有不带工具的发布件可以填，从 idp-host D174（1.16.0 之后）起就不准确。现在按供应商的能力写：带工具的发布件，每个候选（主模型、后备、路由候选）都能在带工具的请求里思考就可以填——供应商本来就接受两样一起要（D333，OpenAI 的 Responses 接口），或者 HOST 会把它先前的思考原样传回（D174）；有一个候选两样都不行，编译与批准时拒绝（422，指出是哪个候选），运行自带的前端工具与 `toolExecution: caller` 也是 422。带 `output` 的发布件，D188 的规则同样按能力写 |
| 描述首段 | 增加 1.22.0 的说明 |
| `openapi.yaml` | `effort` 的说明同上；引用的契约版本改为 1.22.0。没有新的路由、状态或代码 |

没有新增字段，1.21.0 的使用者不需要任何改动。供应商的种类（`openai-responses`）与它能做什么是 HOST 的部署配置，不属于契约；事件 `idp.host/model.error` 的 `outcome` 多一个值 `retry_reasoning_items_off`，自定义事件的名字与字段不属于 schema。

`schema.json`、`examples.json`、`openapi.yaml` 是 idp-host `api/` 下同名文件的逐字节副本。实现侧一致性测试：`contractID` 改为 1.22.0，示例重新生成（只有描述行变化）。
