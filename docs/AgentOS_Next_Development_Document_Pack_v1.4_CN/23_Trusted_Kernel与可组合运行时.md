# 23 Trusted Kernel 与可组合运行时

## 1. 目标

v1.4 将“可替换”与“不可绕过”同时纳入架构。可替换性服务于演进和效率；不可绕过性服务于多租户安全、审计和恢复。

## 2. Trusted Kernel

Kernel 是小而稳定的策略与事实内核：

- 可信身份与 `TenantSecurityContext`；
- PDP/PEP 与资源级授权；
- Durable Workflow Source of Truth；
- `RuntimeEventEnvelope`、版本与迁移规则；
- Approval、Secret Broker、Capability Lease；
- Audit Ledger 与 Extension Trust Store；
- Artifact 安全引用和数据分类。

Kernel 不能由普通 Bundle 替换，也不能被 Agent Prompt 覆盖。

## 3. Composable Runtime

以下能力通过 Seam 注册：模型、Tool、Subagent、Context source、Memory provider、Compaction、Sandbox backend、UI projection、Connector、Specialist、SOP executor。

每个能力由五部分组成：

1. Definition：接口与语义；
2. Provider：实现与静态能力；
3. Consumer：使用者与需求；
4. Policy Manifest：作用域、敏感度、Effect class；
5. Invariants：安装、运行、卸载和回放检查。

## 4. 边界

进程内或单 Worker 内的组件装卸可以借鉴 Cordis 的 effect/coeffect；跨服务、跨小时或具有外部副作用的任务仍由 Temporal 和 Effect/Compensation Journal 管理。两者不能混成一个“万能 dispose()”。

## 5. 安全原则

- Plugin 可替换 Provider，但不能替换授权结果；
- Bundle 可增加限制，不能降低组织和租户策略；
- Provider 只能声明 Secret 引用，不能读取长期 Secret；
- Dynamic Extension 默认进入隔离实验区；
- 任何失去安全上下文的调用 fail closed。
