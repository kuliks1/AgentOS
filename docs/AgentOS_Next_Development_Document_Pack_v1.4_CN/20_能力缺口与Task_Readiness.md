# 20 能力缺口与 Task Readiness

## 1. 目标

昂贵执行前先判断任务是否具备完成条件；执行中发现缺口时，使用标准 Gap Protocol 进行替代、获取、构建、升级、部分交付或停止。系统不得把资源不可得解释为“继续让模型想一想”。

## 2. Task Readiness

```yaml
TaskReadiness:
  status: READY_WITH_GAPS
  dimensions:
    information: 0.90
    capabilities: 1.00
    tools: 0.80
    permissions: 1.00
    environment: 1.00
    verification: 0.70
  blockers: []
  degradations:
    - price_database_missing
  recommendation: proceed_with_degraded_mode
  required_approvals: []
```

状态：

- READY：关键依赖齐全，可以执行。
- READY_WITH_GAPS：缺少非阻塞资源，可降级执行并明确影响。
- WAITING_INPUT：需要用户提供文件、选择或关键约束。
- WAITING_APPROVAL：已有能力但权限/高风险动作需审批。
- BLOCKED_POLICY：动作被租户或组织政策禁止。
- UNSUPPORTED：没有安全可行能力，且无法合理构建或替代。
- TEMPORARILY_UNAVAILABLE：Provider/环境故障，可等待、Fallback 或 Backfill。

## 3. Gap Taxonomy

- Information Gap：缺事实、文档、约束、API 说明。
- Data Gap：缺原始数据、样本、历史记录。
- Tool Gap：缺解析器、确定性 API 或执行工具。
- Capability Gap：缺领域能力或合法 Provider。
- Credential Gap：连接器未配置或短期凭证不可签发。
- Permission Gap：Actor 无权访问目标资源。
- Provider Gap：模型、API、MCP、数据库或服务不可用。
- Environment Gap：缺 Runtime、GPU、依赖、网络或 Sandbox 资源。
- Verification Gap：无法证明验收、来源或安全性。
- Human Decision Gap：价值取舍或不可逆选择需要人类决定。
- Policy Conflict：目标与组织规则、数据驻留或合规要求冲突。

## 4. Gap Recovery 顺序

```text
1. Reuse existing artifact / memory / SOP
2. Substitute equivalent provider or method
3. Acquire information / data / connector / approval
4. Build temporary low-risk capability in sandbox
5. Narrow scope or use degraded mode
6. Ask focused user question / human handoff
7. Deliver partial result with explicit impact
8. Stop as unsupported or policy blocked
```

每一步都重新计算 Readiness、成本、风险和预期边际价值。

## 5. 替代策略

替代必须保持约束等价，而不是“能跑就算”：

- 模型 Fallback 仍满足租户 Provider 和数据驻留政策；
- GitHub API 不可用可使用受控 Git，但权限和目标相同；
- 付费数据库不可用可使用公开来源，但标记覆盖率和置信下降；
- GPU 不可用可使用小规模 CPU 基准，但不能冒充完整性能结论；
- 缺原始数据可交付方法和模板，不能编造数字。

## 6. 获取策略

- 缺信息：Context/Research 检索，保存来源和时间。
- 缺文件：向用户请求最小必要文件，并说明用途。
- 缺连接器：引导配置 Connector，不要求用户粘贴长期 Secret。
- 缺权限：生成最小范围 Approval Request。
- 缺人类选择：提供可比较选项、影响和默认安全动作。

## 7. 临时构建策略

只允许构建低风险、隔离、可验证的临时工具。禁止：

- 绕过权限或访问控制；
- 规避数据购买/许可；
- 获取或暴露 Secret；
- 扩大网络和文件系统范围；
- 修改组织 Policy；
- 用生成工具替代必须的人类审批。

## 8. 部分交付

部分交付是正式状态，不是失败掩饰：

```yaml
PartialDelivery:
  completed_scope: "43/50 companies"
  unavailable:
    - company: A
      reason: source_blocked
    - company: B
      reason: data_not_published
    - company: C
      reason: authentication_required
  impact:
    ranking_confidence: medium
    missing_coverage: 14%
  options:
    - deliver_now
    - request_paid_database
    - retry_later
```

系统不得偷偷脑补缺失部分。

## 9. Failure 与 Gap 的区别

- Gap 是完成任务前或执行中的缺失条件。
- Failure 是某个动作未按契约完成。
- Failure 可能产生新 Gap，例如 Tool Timeout 产生 Provider Gap；Permission Denied 产生 Permission Gap。
- 同一动作在 State 无变化时不得无限重试。

## 10. 用户交互原则

需要用户时只问阻塞性、可回答的最小问题，并带上：

- 缺什么；
- 为什么需要；
- 是否有安全替代；
- 不提供会影响什么；
- 系统已经完成了什么。

长任务等待输入或审批时暂停 Workflow，不继续消耗模型和 Agent。

## 11. 评测

- Readiness Accuracy：执行前识别真实阻塞项的准确率。
- Late Blocker Rate：运行很久后才发现原本可提前识别的阻塞。
- Gap Recovery Success：替代/获取/构建后成功完成的比例。
- Permission Bypass Rate：目标为零。
- Partial Delivery Honesty：缺失范围和影响是否准确。
- Unsupported Precision：不该拒绝的任务被误拒绝比例。
- Retry Waste：State 无变化重复动作的成本。
