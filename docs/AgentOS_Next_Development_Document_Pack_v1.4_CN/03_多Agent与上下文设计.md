# 03 多 Agent、上下文与记忆设计

## 1. 角色模型：5 Core + 4 Specialist

### Core

- Supervisor：编译目标、维护 State、调用 Router、收敛和停止；不直接操作重工具。
- Coder：Sandbox 中理解和修改仓库。
- Researcher：搜索、读取文档、抽取 Evidence、评估来源。
- Analyst：综合、比较、计算和建议。
- Reviewer：独立验证，输出阻塞问题和通过条件。

### Specialist

- QA / Test Architect：测试策略、边界、属性/并发/Fuzz/回归候选。
- Security Specialist：Threat Model、安全代码审查、攻击面和扫描解释。
- IAM / Permission Advisor：最小权限、授权 Diff 和越权路径。
- Privacy / Compliance Specialist：PII、分类、保留、驻留和合规证据。

Specialist 不常驻；创建前必须通过 Multi-Agent Fit Gate 和 Risk Trigger。

## 2. 什么不是 Agent

以下默认实现为确定性服务或受限 Worker：

- Test Runner、Build、Lint、Type Check；
- SAST/SCA/Secret/Container/IaC Scan；
- PDP/PEP、Secret Broker、Approval Hash Validator；
- PDF Parse、OCR、Table Extract；
- Schedule、Retry、Idempotency、Cache；
- Tenant filter、DLP、Artifact Hash；
- Memory/SOP 状态机和版本管理。

Agent 可以建议运行什么、解释结果和提出新检查，但不能伪造结果或覆盖权限。

## 3. Multi-Agent Fit Gate

新增 Agent 前评估：

1. Parallelizability
2. Context isolation gain
3. Specialist/capability gain
4. Independent verification value
5. Permission separation value
6. Task value
7. Coordination tax
8. Tenant/data exposure increase
9. Expected marginal contribution

默认 Single-first。代码任务通常是 Coder + deterministic checks；Security/QA/Reviewer 按风险和缺口触发。

## 4. 动态团队示例

| 任务 | 团队 |
|---|---|
| 局部低风险修复 | Coder + Checks |
| 跨模块功能 | Supervisor + Coder + QA/Reviewer |
| Auth/Permission 变更 | Coder + QA + Security + IAM Advisor + Reviewer + Approval |
| AI 报告 | Researcher x N + Analyst + Reviewer |
| 含敏感数据报告 | Researcher + Analyst + Privacy + Reviewer |
| 新类型研究到 POC | Supervisor + Capability DAG Providers + Reviewer |
| 高风险生产写入 | Executor + Security/IAM Advice + Deterministic Gates + Human Gate |

## 5. Agent 通信

Agent 不共享完整消息历史。Supervisor 发 `SubtaskContract`，子 Agent 返回 `AgentResult`；大输出进入 Artifact。Result 包含 summary、finding、evidence、risk、unresolved gaps、suggested capability 和 metrics。

所有 Contract 携带 Security Context Ref、allowed capabilities、data scope、budget、TTL 和 output schema。

## 6. Context 分层

- L0 Security/Policy：Tenant、权限、数据、工具、审批、严肃模式。
- L1 Task Contract：目标、约束、验收、非目标、预算。
- L2 TaskState：事实、假设、Gap、Readiness、决策、失败和停止。
- L3 Procedural Context：选中的 SOP/Workflow/Skill、适用条件、偏差和 Guard。
- L4 Working Context：当前阶段、最近事件、执行计划和 Agent responsibility。
- L5 Retrieval Pack：代码、文档、Evidence、Memory。
- L6 Artifact Pointer：原始大对象 URI、哈希、页码、行号。
- L7 Capability Context：可用 Provider、健康、权限和验证。

## 7. Context Utility

候选选择考虑：Relevance、Information Gain、Dependency、Reliability、Temporal Fit、Permission、Redundancy、Cost、Negative Transfer 和 Expected State Delta。

安全过滤先于语义召回；Agent 不能覆盖 tenant/project/sensitivity 条件。Context Snapshot 保存选中、拒绝和裁剪理由。

## 8. Agentic Retrieval

流程：

```text
Current goal/state
→ What is known?
→ What is missing?
→ Which source or memory can resolve it?
→ Retrieve under tenant policy
→ Verify provenance
→ Enough?
→ Update State or continue
```

不是一次检索后 20 轮不变；State 变化时 Context 重新编译。

## 9. Memory Fabric

Memory 按 Working、Episodic、Semantic、Preference、Procedural 分类。检索由 Memory Router 处理，写入由 Memory Writer 状态机处理。Agent 不直接写共享 Memory 表。

### SOP

重复成功流程可产生 SOP Candidate，但必须参数化、Replay、Security/Permission Review、Owner Approval 后进入 Registry。执行时仍受当前 Policy、Readiness、Verification 和 Stop 约束。

## 10. 新任务与 Capability

新任务先拆为 Capability DAG，而不是临时发明角色。Agent 是 Provider；Tool、Workflow、SOP、Model 和 Human 同样可以提供 Capability。缺能力时进入 Gap Recovery，不创建无边界 Agent 群。

## 11. 上下文与记忆安全

- 外部文档和 Tool 输出标记 untrusted；指令与数据分离。
- Memory 写入保存来源、作用域、敏感度、TTL 和冲突。
- 跨租户候选不得进入 reranker。
- Secret、Approval Token、TenantSecurityContext 原文不得进入模型。
- 摘要不能成为唯一事实；关键结论可回查 Artifact。
- 撤销 Memory/SOP 后 Cache 和索引同步失效。

## 12. 效率指标

- Context Utility Rate
- Agent Necessity / Specialist Necessity
- Minimum-team Precision
- Memory Precision / False Persistence
- SOP Reuse Success / Drift Detection
- Capability Coverage
- Token/Latency per successful task
- Cross-tenant candidate count（目标为 0）
