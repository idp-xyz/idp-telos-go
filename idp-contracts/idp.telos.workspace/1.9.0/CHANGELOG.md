# idp.telos.workspace 1.9.0

发布：2026-12-22。生产者 idp-workspace；权威副本 `idp-workspace/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.8.0 及更早版本：**对象与字段不变，一处形状放宽，其余是更正**（第 22 批，idp-workspace ADR-0001 D91–D95；`tools/validate.py` 的不变量检查）。以前有效的文档仍然有效。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| `Problem.code` | `^[A-Za-z0-9_]{1,64}$` → `^[A-Za-z0-9_.-]{1,64}$`：服务自己就发带点的代码（`surface.set_invalid`），也原样转述下游的代码。按旧形状校验错误代码的消费方要放宽 |
| 失败的 `Invocation` 的示例 | 信息是服务现在说的 `idp-host unreachable`，不再是一个地址 |
| `MemberFile.name` 的说明 | 服务把名字截到 200 个 UTF-8 字节，从不因长度拒绝；上限 255 不变 |

契约里早已写着的上限，服务从这一版起在写入时都执行：超过的应用清单、收件箱条目与关闭以前会原样存下，现在答 422。
