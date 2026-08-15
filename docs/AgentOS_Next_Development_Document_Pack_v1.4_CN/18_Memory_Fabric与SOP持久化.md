# 18 Memory Fabric 与 SOP 持久化

## 1. 定位

Memory 不等于聊天记录。AgentOS Next v1.3 将记忆设计为有来源、有作用域、有验证、有生命周期的 Memory Fabric，并将经常重复且稳定成功的工作流程保存为可执行 Procedural Memory / SOP。

核心目标：

- 熟悉的事复用经过验证的做法，而不是每次重新推理；
- 陌生的事仍可动态规划；
- 失败经验能够降低重复犯错；
- 错误、恶意或过期信息不会无门槛进入共享记忆；
- 任何记忆都可以解释、版本化、过期、冲突、撤销和删除。

## 2. 五类记忆

1. Working Memory：当前 Run 的 TaskState、假设、计划、信息缺口和预算。
2. Episodic Memory：过去 Run 的目标、关键选择、失败、结果与适用条件。
3. Semantic Memory：项目事实、架构约定、术语、业务规则和已验证知识。
4. Preference Memory：用户、项目和组织的表达、工具、输出与工作偏好。
5. Procedural Memory：Skill、Workflow、SOP、验证模板、回滚策略和成功执行模式。

Policy、权限和安全规则不作为可由 Agent 学习改写的普通 Memory；它们来自受治理的 Policy Registry。

## 3. MemoryRecord

```yaml
MemoryRecord:
  id: mem_xxx
  type: semantic | episodic | preference | procedural
  scope:
    tenant_id: ten_001
    project_id: proj_014
    user_id: optional
  content_ref: artifact://...
  summary: "项目使用 pnpm，禁止 npm"
  source_refs: [repo://packageManager, decision://adr-12]
  provenance: explicit_user | verified_artifact | run_pattern | imported
  confidence: 0.98
  validity:
    valid_from: 2026-08-13
    valid_until: null
  status: candidate | active | conflicted | deprecated | revoked
  sensitivity: internal
  policy_version: memory-write@4
  created_by: user_or_service
  version: 3
```

## 4. 写入晋升流程

```text
Raw Event / Run Outcome
        ↓
Candidate Extractor
        ↓
Memory Classifier
        ↓
Provenance + Scope + Sensitivity
        ↓
Utility / Reuse / Reliability Score
        ↓
Conflict & Poisoning Check
        ↓
Approval or Validation
        ↓
Candidate / Active / Discard
```

默认规则：

- 单次临时指令不自动升级为长期偏好；
- 组织/项目共享事实必须有可验证 Artifact 或显式确认；
- 自动提取的记忆先进入 candidate；
- 冲突不做 last-write-wins，而是保留多个版本并标记 conflicted；
- 高敏或跨用户记忆需要更高审批；
- Memory Writer 无权修改 Policy、权限和审批记录。

## 5. Memory Utility 与检索

Memory Router 根据 `Task + State + InformationNeed + AgentRole + SecurityContext` 检索候选，使用：

- Relevance
- Expected Information Gain
- Dependency Coverage
- Reliability / Provenance
- Temporal Fit
- Scope / Permission
- Redundancy
- Token / Latency Cost
- Negative Transfer Risk

真正目标是预测：这条记忆是否会改变下一步行动、SOP 选择、风险、验证方式或最终结果。只把最小充分集合放进 Working Context。

## 6. Procedural Memory / SOP

SOP 不是普通 Markdown，而是版本化可执行契约：

```yaml
SOP:
  id: daily-ai-intelligence
  version: 3.2
  owner: research-team
  status: active
  trigger:
    task_types: [daily_intelligence]
    intent_patterns: ["每日 AI 情报", "行业日报"]
  preconditions:
    - source_policy_available
    - publish_channel_available
  inputs:
    topic: string
    date_range: date_range
  steps:
    - id: discover
      capability: research.discover
    - id: deduplicate
      capability: content.deduplicate
      depends_on: [discover]
    - id: analyze
      capability: intelligence.analyze_changes
      depends_on: [deduplicate]
    - id: verify
      capability: evidence.verify
      depends_on: [analyze]
    - id: publish
      capability: channel.publish
      depends_on: [verify]
      approval: conditional
  guards:
    - minimum_sources: 3
    - max_external_cost_usd: 5
  verification:
    - claim_evidence_coverage >= 0.95
    - no_unverified_key_numbers
  rollback:
    - retract_published_artifact
  permissions:
    - web.read
    - channel.write
  metrics:
    - success_rate
    - freshness
    - human_edit_distance
```

## 7. SOP 自动发现

系统可以从重复成功 Run 中发现模式，但不能直接自动发布正式 SOP：

```text
Repeated Similar Runs
        ↓
Pattern Miner
        ↓
SOP Candidate
        ↓
Parameterization / Remove Accidental Details
        ↓
Replay on Historical Runs
        ↓
Security / Permission / Idempotency Review
        ↓
Owner Approval
        ↓
SOP Registry
```

建议晋升条件：

- 相似任务达到最小样本数；
- 执行路径稳定；
- 结果质量和成本优于动态规划基线；
- 输入、输出、前置条件和失败路径可参数化；
- 权限与副作用边界清晰；
- 有验证和回滚；
- 通过跨租户、Prompt Injection 和策略测试。

## 8. SOP 选择与回退

Task Compiler 先计算任务与 SOP 的匹配度和 Readiness：

- Exact Match：直接实例化 SOP，仍执行 Policy、Context 和 Verification。
- Partial Match：复用 SOP 子图，新增动态步骤。
- Novel Task：不强行套 SOP，走 Capability Graph 动态规划。
- SOP Drift：前置条件、工具、策略或环境变化时停止自动复用。

执行过程中若 SOP 步骤失败，Failure Classifier 决定替代、修订、转动态规划、部分交付或人工接管。禁止为了完成 SOP 而绕过权限或伪造结果。

## 9. 版本、灰度和回滚

- SOP 不可变版本；修改生成新版本。
- 可按租户/项目/用户灰度；旧版本可回放。
- 生产 SOP 变更需要 Replay + Shadow + Approval。
- 每次 Run 保存 sop_id/version、参数、实际拓扑、偏差和结果。
- 发现高风险缺陷可立即 revoke，运行中的未执行步骤停止。

## 10. Memory / SOP 风险

| 风险 | 防线 |
|---|---|
| 临时指令被永久记忆 | Candidate + 显式作用域 + 用户确认 |
| Prompt Injection 写入共享记忆 | 来源隔离、指令/数据分离、Memory Writer Policy |
| SOP 固化错误路径 | Replay、Golden Tasks、Owner Approval、版本回滚 |
| 过期事实继续影响任务 | validity/expiry、freshness、冲突标记 |
| 跨租户检索 | TenantSecurityContext 强制过滤 |
| 自动经验导致负迁移 | Utility + applicability conditions + canary |
| 记忆无限增长 | TTL、压缩、去重、价值衰减、配额 |

## 11. 评测

- Memory Precision：取出的记忆是否正确且适用。
- Memory Utility Rate：进入 Context 的记忆中实际改变结果或动作的比例。
- False Persistence Rate：不该长期保存却被保存的比例。
- SOP Reuse Success：SOP 复用的成功率、成本和人类编辑距离。
- SOP Drift Detection：前置条件变化时是否阻止错误执行。
- Negative Transfer：复用历史经验导致质量下降的比例。
- Revocation Completeness：撤销后检索、缓存和运行是否全部停止使用。
