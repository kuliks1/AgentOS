# AgentOS Next M2.1 稳定化验收报告

- 日期：2026-08-17
- 版本：`agentos-next 0.2.0`
- 结论：M2.1 发布加固范围通过；进入 M3 前仍需用户确认

## 交付范围

- `GitPublisher` 接入 PostgreSQL Approval 与 Effect Journal。
- Approval consumption 与 Effect PREPARED 在同一事务中提交。
- Git push 后、Effect 完成前崩溃时，通过远端 branch commit 对账恢复。
- Task/Run 写 API 强制动作级 OPA/PEP 和 `Idempotency-Key`。
- 相同请求重放同一响应，幂等键绑定不同 payload 时返回 409。
- 新增 `api_idempotency` 租户隔离表。
- State、Readiness、RoutingDecision、Budget、Failure 对 Run 建立复合归属外键。
- 数据库迁移升级至 `0006`。

## 验证结果

| 检查 | 结果 |
|---|---:|
| 全量测试 | 123/123 通过 |
| 非集成测试 | 106/106 通过 |
| 集成测试 | 17/17 通过 |
| 覆盖率 | 91% |
| Ruff | 通过 |
| MyPy strict | 通过 |
| Alembic current/heads | `0006 (head)` |

## 关键新增场景

- Git push 成功后注入进程崩溃，新的 Publisher 实例完成远端对账和 Effect 收敛。
- 已完成 Effect 在新实例中重放时返回持久化结果。
- 相同 Task/Run 请求和幂等键返回同一资源 ID。
- 相同幂等键绑定不同 Task payload 时返回 409。
- 数据库拒绝不存在或跨项目的 Run 子记录。
- OPA 拒绝动作时写 API fail closed。

## 保留边界

- OpenHands 与 GitHub App/PR 仍需真实凭据环境验收。
- Verification 的完整 Test/Lint/Type/SAST/SCA/Secret Scan 统一 Sandbox 产品入口仍未完成。
- Context、Memory、Vector、Cache 和多模型数据策略属于 M3，未提前实现。
- 仍不开放未经过专用 Provider 验收的通用真实外部写入。

## 已知非阻断警告

- 禁用 pytest cache provider 时，`cache_dir` 配置产生 unknown-option 警告。
- Starlette TestClient 依赖路径产生第三方 httpx 弃用警告。
