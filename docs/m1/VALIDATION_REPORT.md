# AgentOS Next M1 验证报告

- 验证日期：2026-08-15
- 验证环境：Windows / Python 3.12 / Docker Compose
- 代码范围：`src/agentos_next`、数据库迁移 `0001`–`0003`
- 总体结论：**有条件通过；尚不满足 M1 完整发布出口**

## 1. 测试前风险分析

根据架构、威胁模型和 M1 出口标准，测试前识别以下高风险场景：

1. Tenant A 读取或写入 Tenant B 的 Task、Run、Artifact、Repository、Workspace。
2. Approval 过期、重复消费、跨租户重放，以及审批后目标、参数或 Diff 变化。
3. Guard 已拒绝后被后置 Hook 重新允许。
4. Secret lease 过期、受众或 Action Hash 不匹配、重复兑换、长期 Secret 进入输出。
5. Sandbox 以 root 运行、拥有网络、Docker socket、可写宿主根目录或逃逸工作区。
6. Verification 空检查集、失败检查或超时被错误判定为成功。
7. Publisher 在未授权时调用 Git，或重复幂等键对应不同 Action。
8. PostgreSQL、MinIO、OPA、Temporal 重启后关键路径不可用。
9. 应用进程重启后审批、Secret lease 和副作用去重状态丢失。
10. Mock OpenHands、本地 bare Git 与真实 OpenHands/GitHub 行为存在契约偏差。

## 2. 执行结果

| 层级 | 范围 | 结果 |
|---|---|---:|
| 单元与安全负向测试 | Contract、Journal、Action、Approval、Secret、Security、API、Artifact | 38/38 通过 |
| 模块测试 | Capability、Coding Provider、Sandbox、Verification、Workflow、Publisher | 通过 |
| Docker 集成 | PostgreSQL/RLS、OPA、MinIO、Temporal、Sandbox、Repository | 9/9 通过 |
| 端到端 | Issue → Fake Coder → pytest → Approval → bare Git publish | 通过 |
| 依赖栈重启复测 | PostgreSQL、MinIO、OPA、Temporal、Temporal UI | 4/4 关键检查通过 |
| 全量回归 | 所有测试 | **47/47 通过** |
| 覆盖率 | `src/agentos_next` | **95%** |
| 静态检查 | Ruff | 通过 |
| 类型检查 | MyPy strict | 通过 |
| 依赖一致性 | `pip check` | 通过 |
| 数据库迁移 | Alembic current/heads | `0003 (head)` |

最终命令：

```powershell
$env:AGENTOS_RUN_INTEGRATION='1'
$env:AGENTOS_SANDBOX_IMAGE='postgres@sha256:44c4ee9810eff91f7eab4d822642e01115b1a9eccce4bcbdde7604752d68eac6'
python -m pytest --cov=agentos_next --cov-report=term-missing
python -m ruff check src tests migrations
python -m mypy src
python -m pip check
python -m alembic current
python -m alembic heads
```

## 3. 已验证行为

### 3.1 单元和安全边界

- 未知 required Journal Event fail closed。
- Journal 顺序、幂等键及 payload 冲突处理正确。
- Capability 不支持时返回 typed failure，不静默降级。
- Fake Coder 无法通过 `../` 写出 Workspace。
- Approval 绑定 canonical Action Hash；目标、参数或产物变化后失效。
- Approval 过期、跨租户重放及第二次消费均被拒绝。
- 前置 Guard deny 不能被后置 allow 覆盖。
- Secret lease 对 Action Hash 和 audience 绑定；过期、错 scope 和重复消费被拒绝。
- Publisher 的 Guard 拒绝发生在 Git 子进程启动之前。
- Verification 的失败、空检查集和超时均不会被判为成功。

### 3.2 集成和基础设施

- Runtime 数据库角色受 PostgreSQL RLS 强制约束；无显式 `WHERE` 时也不能跨租户读取。
- 跨租户写入被 PostgreSQL 拒绝。
- OPA 对 scope 匹配放行，对租户伪造返回明确 reason code。
- Artifact 能写入 MinIO、生成租户限定对象键并读取回原内容。
- Temporal `default` namespace 可连接并通过健康检查。
- Repository、Capability Provider、Workspace 可持久化，且受 RLS 隔离。
- Alembic 当前版本和唯一 head 均为 `0003`。

### 3.3 Sandbox

使用不可变镜像 digest 启动真实临时容器，已验证：

- UID 非 0；
- `--network none`，无默认路由；
- root filesystem 只读；
- `--cap-drop ALL`；
- `no-new-privileges`；
- 无 `/var/run/docker.sock`；
- CPU、内存、PID 和超时限制已传递；
- 容器结束使用 `--rm`；
- 仅工作区挂载可写。

### 3.4 端到端

本地端到端测试完成以下链路：

`Issue objective → Fake Coder 写入 Python patch → pytest → Git commit → ActionEnvelope → Approval → Guard → bare remote branch`

同一 Publisher 实例内重复调用相同幂等键返回原 PublishResult，远端 commit 与本地 commit 一致。

## 4. 发现的问题与发布风险

### P0：进程重启后的副作用幂等不成立

Publisher 的 effect outcome、Approval grant/consumption 和 Secret lease/consumption 均只保存在进程内字典。应用进程重启后这些状态丢失，因此当前证据只能证明“同一进程内不重复”，不能证明架构要求的“重启不重复副作用”。

影响：不满足 M1 出口；未来创建 PR、评论、标签等非天然幂等操作可能重复执行。

要求：增加 PostgreSQL effect journal、持久化 approval consumption 和 capability lease consumption；以 tenant/project/action hash/idempotency key 建唯一约束，并执行 crash-before/after-commit 测试。

### P1：Temporal 仅为骨架，不是完整 Durable Workflow

当前 CodingWorkflow 在调用后立即返回，没有 Activity、Retry、持久化审批等待、运行中取消、恢复或 Worker crash 测试。此次重启验证只证明 Temporal 服务重启后可连接，不能证明业务 Workflow 恢复。

### P1：Verification 未达到 Test/Lint/Type/SAST 交付标准

VerificationRunner 是通用宿主子进程执行器；当前端到端只运行 pytest。没有固定的 Lint、Type、SAST、SCA、Secret Scan 组合，也没有报告签名/Artifact 化。验证命令默认在宿主执行，不是受限 Sandbox Activity。

### P1：OpenHands 仅完成 Mock 契约验证

OpenHands Remote Provider 只使用 Mock HTTP Transport 验证 `/api/conversations` 请求；未连接真实、版本固定的 Remote Agent Server，未验证取消、恢复、超时、Workspace 映射和服务端错误模型。

### P1：真实 GitHub PR 与 JIT Secret 集成未验证

当前 Publisher 只执行 Git push，本地验收目标是 bare remote；没有 GitHub App installation token、真实 PR 创建或 API 幂等验证。SecretBroker 尚未接入 GitPublisher，且 `redeem()` 会将长期 secret 作为字符串返回给调用方，进程内调用者身份主要依赖约定而非强制边界。

### P1：Sandbox 磁盘限制未执行

WorkspaceLimits 声明了 `disk_mb`，但 Docker 参数没有应用对应磁盘 quota。工作区通过 host bind mount 提供；虽然目录边界检查与容器安全参数通过，但尚未验证磁盘耗尽、符号链接竞态、并行 Run 互访和云元数据地址的显式拒绝。

### P2：M1 API 面不足

FastAPI 当前主要提供 health/context/resource probe；没有 Repo 注册、Run 启动、Approval、Workflow 状态、取消或发布 API 的完整纵向接口。

### P2：可复现性与测试告警

- Compose 基础服务使用 tag，而不是全部使用 digest。
- 测试存在 Starlette/httpx 弃用警告。
- 验证时禁用 pytest cache provider，以避开工作区历史 ACL 问题；因此出现 `cache_dir` 未知选项提示，不影响测试结果。

## 5. M1 出口判定

| M1 出口 | 判定 | 证据 |
|---|---|---|
| Issue → Patch | 通过 | 本地端到端测试 |
| Issue → PR | 未验证 | 尚无真实 GitHub PR Adapter |
| 重启不重复副作用 | **不通过** | 幂等与审批状态仅在内存 |
| 未授权 Push 被拒 | 通过（模块级） | Guard deny 发生在 Git 执行前 |
| Agent 看不到长期 Token | 部分通过 | lease 输出不含 secret；Broker/Publisher 隔离尚未强制集成 |
| Ephemeral Sandbox | 基本通过 | 真实容器隔离通过；磁盘 quota 未实现 |
| Test/Lint/Type/SAST | 部分通过 | pytest/Ruff/MyPy 通过；SAST/SCA/Secret Scan 未实现 |
| OpenHands | 部分通过 | Adapter Mock 通过；真实服务未验证 |

## 6. 建议修复顺序

1. 持久化 Effect Journal、Approval 和 Secret lease consumption，并完成 crash recovery 测试。
2. 将纵向链路接入真实 Temporal Activities，验证 retry/cancel/approval wait/worker restart。
3. 将 Verification 固定为 Sandbox 内 Test/Lint/Type/SAST/SCA/Secret Scan，并持久化不可变报告。
4. 连接真实版本固定的 OpenHands Remote Agent Server。
5. 增加 GitHub App Publisher 和 PR 幂等测试，Secret 只在 Publisher 执行边界内可用。
6. 补充 Sandbox disk quota、符号链接竞态、并行 Workspace 隔离和 egress 攻击矩阵。

在完成第 1 项之前，不建议将 M1 标记为正式发布通过，也不应开放真实外部写入。
