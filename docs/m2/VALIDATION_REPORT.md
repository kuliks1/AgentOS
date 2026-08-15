# AgentOS Next M2 阶段验证报告

- 日期：2026-08-15
- 版本：`agentos-next 0.2.0`
- 结论：M2 路由阶段通过；整个平台仍为有条件通过，不建议开放真实外部写入

## 交付范围

- 确定性 Task Compiler
- TaskState、StateRevision、TaskReadiness、CapabilityGap
- 11 类 Gap 与 7 类 Readiness 状态
- ActionCandidate、RoutingDecision、FailureSignal
- 规则 Router、Policy-first Gate、Single-first、Stop Controller
- 无 State Delta 禁止重复动作
- Failure-conditioned Routing 与 StateReducer
- Budget Snapshot 与 PostgreSQL 原子 Reservation
- Routing Replay 与策略漂移检测
- Router 故障安全固定 Stop 回退
- PostgreSQL 不可变 State/Readiness/Decision/Failure 存储和 RLS
- 持久化 Approval、Effect、Secret lease consumption
- Temporal approval/input wait、signal、cancel、Worker restart recovery
- Task/Run/State/RoutingDecision API
- 40 个 Routing Golden Tasks

## 验证结果

| 检查 | 结果 |
|---|---:|
| 全量测试 | 120/120 通过 |
| 非集成测试 | 103/103 通过 |
| 完整集成测试 | 17/17 通过 |
| 依赖栈重启后关键路径 | 9/9 通过 |
| 覆盖率 | 94% |
| Ruff | 通过 |
| MyPy strict | 通过 |
| pip check | 通过 |
| Alembic current/heads | `0005 (head)` |
| Docker Compose | PostgreSQL、MinIO、OPA、Temporal、UI 健康 |

## M2 出口判定

| 出口 | 判定 |
|---|---|
| 简单任务不扩容 | 通过；每次最多选择一个动作，`max_agents <= 1` |
| 信息/权限/工具/Provider/环境正确分流 | 通过；Golden Matrix 覆盖 |
| Late Blocker 可测 | 通过；Readiness 在执行前分类 blocking/degradation |
| Policy 在评分前执行 | 通过 |
| 高风险路径不能绕过审批 | 通过 |
| 相同 State + Policy 可重放 | 通过；忽略随机 decision ID 后完全一致 |
| 无 State 变化不得重复 | 通过 |
| 满足验收立即停止 | 通过 |
| Router 故障安全回退 | 通过 |
| 预算原子预留 | 通过；数据库行锁与余额检查 |
| Workflow 等待/取消/恢复 | 通过；真实 Temporal Worker 验证 |
| 多租户 State/Decision 隔离 | 通过；PostgreSQL FORCE RLS |

## 数据库迁移

- `0004_m2_durable_state.py`：Approval、Secret lease、Effect、State revision、Readiness、Decision。
- `0005_m2_budget_failure.py`：Budget account、Reservation、FailureSignal。

## 保留边界

- Router v0 完全确定性，不使用 LLM Router。
- 不自动 Fan-out，不引入多 Agent 团队。
- 使用静态版本化 Registry Snapshot；完整 Capability Registry 属于 M4。
- 不实现 Memory、Vector、Context Utility；这些属于 M3。
- OpenHands 和 GitHub 真实外部服务仍需凭据环境验收。
- pytest 的 `cache_dir` 提示来自验证时显式禁用 cache provider；另有第三方 Starlette/httpx 弃用警告，不影响结果。

## 当前代码发布阻断项

### P0：实际 GitPublisher 尚未接入持久化 Effect/Approval

数据库已经提供持久化 Effect 与 Approval consumption，但实际 `GitPublisher` 仍使用进程内
`ApprovalStore` 和 `_effects` 字典。现有 bare Git E2E 因此证明的是同一 Publisher 实例内的幂等，
不能证明真实发布入口在应用进程崩溃后不会重复执行。

需要将 Publisher 改为依赖数据库持久化接口，并增加 effect 前后故障注入和新 Publisher 实例重放测试。

### P1：API 缺少动作级 OPA/PEP 与 Idempotency-Key

Task/Run API 会验证 JWT，并由 RLS 约束租户边界，但创建操作未调用 OPA 验证具体 action/scope；
写 API 也没有执行架构要求的 `Idempotency-Key`。任意通过认证的租户成员目前都可能创建 Task/Run，
客户端重试也可能生成重复资源。

### P1：部分持久化入口缺少 Run 归属校验

State、Budget 和 Failure 写入受 tenant/project RLS 保护，但没有全部通过外键或显式查询确认 `run_id`
属于当前租户的现存 Run，因此可能产生同租户内的 orphan/cross-project-reference 数据。

### P1：Verification 与外部 Provider 仍是本地边界

Verification 默认在宿主子进程执行，完整 Sandbox Test/Lint/Type/SAST/SCA/Secret Scan 尚未形成统一入口；
OpenHands 与 GitHub App/PR 仍未在真实服务中验证。

## 关键验证场景

- 40 个规则路由 Golden Tasks。
- Approval/Effect 跨数据库 Session 恢复。
- Secret token 仅保存 SHA-256，长期 Secret 不写入数据库。
- Budget 不足拒绝预留。
- 两个并发事务争抢一份预算时仅一个成功，另一个明确 `budget_exhausted`。
- 重复写同一 Run/State revision 被数据库唯一约束拒绝，原记录不被覆盖。
- Temporal Worker 停止后，新 Worker 恢复等待中的 Workflow。
- Cancel signal 在恢复后仍生效。
- 真实 ASGI → PostgreSQL Task/Run/State/Decision 查询。
- Docker Sandbox、RLS、OPA、MinIO、Temporal、bare Git 全量回归。
