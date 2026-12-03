# idp.telos.cmi 1.9.0

发布：2026-12-02。生产者 idp-cmi；权威副本 `idp-cmi/api/contracts/`，这里的 `schema.json` 与 `examples.json` 必须与之逐字节相同。

相对 1.8.0 及更早版本：**只有向后兼容的新增**（H6，idp-cmi ADR-0001 D82 与它的补记，`tools/validate.py` 的不变量检查）。旧版本的文件保留，状态 SUPERSEDED。

| 变更 | 内容 |
|---|---|
| 新的根对象 `Erasure` | 统一的擦除记录（`POST/GET /api/v1/erasures`）：四眼（`awaiting_approval` 到 `pending`、`running`、`verified`、`failed`），请求人与批准人，理由只有 SHA-256，主体不出现在应答里 |
| 新的根对象 `HostRedaction` | HOST 专用路由 `POST /internal/v1/hosts/redactions` 的应答：每个包 `redacted` 或 `not_found`，每个运行引用 `erased` 或 `none`，租户回显 |

行为变化（契约之外）：擦除要两位擦除员（`cmi-eraser`），管理员只能读状态；脱敏的包的摘要与摘录都变了；"我的记忆"删除是真正的擦除；HOST 的服务账号要有角色 `cmi-host`；迁移 0023。见平台的 RUNBOOK。
