# 17 验证平面与专业 Agent

## 1. 设计结论

测试、安全和权限相关能力必须是一等公民，但不能全部依赖 Agent。v1.3 采用：

> **智能 Specialist 负责提出高价值检查、解释复杂结果和发现未知问题；确定性 Gate 负责产生可重复、不可伪造的通过/失败/拒绝信号。**

## 2. 角色池：5 Core + 4 Specialist

### 2.1 Core Agents

- Supervisor：任务编译、路由、动态团队、收敛和停止。
- Coder：实现、Debug、Patch、Sandbox 行动。
- Researcher：搜索、文档、来源与证据。
- Analyst：综合、比较、计算、趋势和建议。
- Reviewer：独立终审、阻塞问题和通过条件。

### 2.2 Specialist Agents

- QA / Test Architect：测试策略、边界、属性测试、并发、回归和 Fuzz 候选。
- Security Specialist：Threat Model、攻击面、安全代码审查、Prompt Injection 与扫描结果解释。
- IAM / Permission Advisor：最小权限、角色设计、授权 Diff、越权路径和审批建议。
- Privacy / Compliance Specialist：数据分类、PII、保留、跨区域、用途限制和合规证据。

这些角色按 Risk Router 和 Multi-Agent Fit Gate 条件触发，不是固定参会名单。

## 3. 确定性 Verification Plane

Verification Plane 包括：

- Build / Compile
- Unit / Integration / Contract / E2E Test
- Lint / Type Check
- SAST / SCA / Secret Scan
- Container / IaC / License Scan
- Policy-as-code Test
- Tenant Boundary Test
- Schema Validation
- Artifact Hash / Signature Validation
- Approval Hash Validation
- Data Leakage / DLP Check
- Sandbox Isolation Check
- Workflow Replay / Idempotency Check

Agent 不能伪造或覆盖这些结果。

## 4. 为什么 Test Agent 不能宣布 PASS

QA Agent 可以发现“应该增加什么测试”，例如并发重复请求、租户越权、异常回滚或属性测试；真正的 PASS 由 Test Runner 在受控环境执行并保存原始日志、退出码、覆盖率和 Artifact 哈希。

```text
QA Agent proposes test plan
        ↓
Test Generator / Coder implements tests
        ↓
Deterministic Runner executes
        ↓
PASS / FAIL / FLAKY / BLOCKED
        ↓
Evaluator updates TaskState
```

## 5. Security Agent 与 Security Plane 的边界

Security Specialist 可以：

- 建立资产、入口、信任边界和攻击路径；
- 阅读代码与配置，识别 IDOR、注入、权限绕过、Secret 暴露等问题；
- 根据变更范围建议 SAST/SCA/IaC/租户边界测试；
- 对扫描结果去重、解释、排序和生成修复建议。

它不能：

- 修改组织安全策略；
- 给自己或其他 Agent 授权；
- 读取长期 Secret；
- 关闭必须运行的 Gate；
- 以高置信度覆盖确定性失败。

## 6. IAM Advisor 与授权权威的边界

IAM Advisor 的输出是建议：

```yaml
iam_review:
  required_capabilities: [repo.read, github.pr.create]
  excessive_permissions: [repo.admin]
  proposed_scope:
    repository: org/service-a
    branch: agent/task-123
    expiry: 20m
  risks:
    - cross_project_write
  approval_required: true
```

实际决定由 PDP/PEP、Approval Service 和 Secret Broker 执行。

## 7. Specialist 触发策略

### QA / Test Architect

- 修改并发、状态机、重试、缓存、计费、数据一致性；
- 缺陷曾逃逸或测试覆盖明显不足；
- 变更跨模块或影响公共 API；
- 确定性测试无法覆盖验收。

### Security Specialist

- auth、permission、payment、crypto、secret、network、file upload、serialization、database migration、MCP server、sandbox、production config；
- 处理不可信用户输入；
- 修改租户、资源归属或数据访问逻辑；
- 高敏数据进入模型或外部工具。

### IAM Advisor

- 新增 Scope、Role、Connector、Repo Token、Cloud Permission；
- 高风险工具调用或跨项目访问；
- Approval 请求范围过大；
- 权限失败需要分析，而不是自动绕过。

### Privacy / Compliance

- PII、健康、财务、儿童、员工、客户机密；
- 数据跨区域、长期保留、模型训练用途；
- 报告/Artifact 对外发布；
- 删除、更正、导出和审计请求。

## 8. Verification Routing

验证强度由风险、可逆性、修改范围、证据质量和任务价值决定：

```text
Low risk + deterministic coverage
→ Checks only

Medium risk or coverage gap
→ Checks + Reviewer / QA

Security-sensitive
→ Checks + Security Specialist + security gates

Privileged or destructive
→ Checks + Reviewer + IAM/Security + Human Approval

Conflicting evidence
→ Independent verifier; debate only when primary evidence cannot decide
```

## 9. 结构化输出

Specialist 统一输出 Finding：

```yaml
finding:
  id: SEC-001
  category: authorization
  severity: high
  confidence: high
  evidence:
    artifact_ref: repo://src/order.py
    locator: L182-L205
  scenario: user can modify another tenant's resource
  impact: cross_tenant_data_change
  remediation: enforce resource ownership in PDP/PEP
  required_gate: tenant_boundary_test
  blocking: true
```

## 10. 评测指标

- Verification Gain：新增验证发现并修复的有效问题 / 额外成本。
- Test Design Recall：Golden Task 中关键边界是否被 QA 提出。
- Security Finding Precision / Recall：真实漏洞和误报。
- Permission Recommendation Safety：建议是否满足最小权限且不扩大范围。
- Deterministic Gate Integrity：Agent 无法修改、隐藏或伪造结果。
- Specialist Necessity Rate：被触发 Specialist 是否实际改变结果、风险或测试计划。
- Defect Escape / Cross-tenant Escape：上线后逃逸缺陷与租户边界事件，目标为零。
