# 01 产品说明 / PRD

## 1. 产品定义

AgentOS Next v1.3 是面向编程、研究和综合知识工作的 Adaptive Intelligence Runtime。它把用户目标编译为版本化 TaskState，在每个阶段判断：当前知道什么、缺什么、风险是什么、哪条 SOP 可复用、需要哪些 Capability、应把下一单位计算投向 Context、Memory、Tool、Model、Agent、Verification、Human 还是 Stop。

产品不是“让更多 Agent 轮流说话”，而是构建一个可恢复、可审计、可安全扩展、会把重复工作沉淀为组织能力的智能工作系统。

## 2. 用户问题

现有 Agent 系统常见缺陷：

- 多 Agent 角色很多，但测试、安全、权限和租户边界只是 Prompt 里的提醒；
- 每次重复任务都重新推理，成功经验无法形成版本化 SOP；
- 新任务必须命中既有 Agent/Workflow，开放世界适应性不足；
- 缺文件、权限、工具或环境时，要么盲目重试，要么偷偷脑补；
- RAG、Memory、Cache、Trace、Vector Index 在多租户下容易串租户；
- Agent 能看到长期 Secret，审批只记录 `approved=true`；
- 测试和安全结果由模型口头宣告，缺少确定性证据；
- 任务状态等同聊天历史，无法恢复、回放和治理。

## 3. 目标用户

| 用户 | 任务 | 核心价值 |
|---|---|---|
| 独立开发者 / 小团队 | 实现、Debug、测试、审查、依赖维护 | 开箱即用的代码闭环与可验证 Patch |
| 研发团队 | 多 Repo、规范、CI、权限、共享 SOP | 统一 Agent Runtime、安全治理和经验复用 |
| 平台 / 安全团队 | Connector、Policy、审计、隔离、成本 | 集中控制模型、工具、租户和副作用 |
| 研究 / 战略团队 | 报告、趋势、定时情报、研究到 POC | Evidence-first 分析与可复用研究 SOP |
| 企业组织 | 多租户、多项目、数据分级、合规 | 租户隔离、最小权限、数据驻留和审计 |

## 4. 核心场景

### 4.1 Coding

`Issue -> Readiness -> Repo Prepare -> Plan -> Implement -> Test/Security Gates -> Specialist Review -> Approval -> PR/Patch`

### 4.2 AI 报告与定时情报

`Ingest -> Evidence -> Parallel Research -> Analyst -> Verification -> Publish -> Memory/SOP Candidate`

### 4.3 重复工作 SOP 化

`Repeated Successful Runs -> Pattern Miner -> SOP Candidate -> Parameterize -> Replay -> Security/Owner Approval -> SOP Registry`

### 4.4 新类型任务

`Intent -> Open-world Task Compiler -> Capability Graph -> Readiness -> Dynamic Workflow -> Verify -> Learn`

### 4.5 能力或资源缺失

`Gap Classifier -> Reuse/Substitute/Acquire/Build/Narrow/Partial/Stop`

### 4.6 高风险多租户操作

`Identity -> TenantSecurityContext -> PDP/PEP -> Specialist Advice -> Deterministic Gates -> ActionEnvelope Approval -> JIT Credential -> Execute/Audit`

## 5. 产品模块

- Workbench：Task、Run、动态拓扑、Readiness、Gap、审批、产物和证据。
- Project / Tenant Center：项目、成员、数据政策、Provider、Connector、预算和保留。
- Agent & Specialist Catalog：5 Core + 4 Specialist 的 Profile、Skill、工具和验证策略。
- Capability Registry：能力契约、Provider、权限、健康、成本和验证。
- Workflow / SOP Gallery：官方 Workflow、组织 SOP、候选、版本、灰度和回滚。
- Memory Center：记忆来源、作用域、冲突、过期、撤销和使用记录。
- Security Center：PDP/PEP、Policy、Secret、Approval、Tenant Boundary、DLP 和事件。
- Verification Center：测试、安全扫描、策略、租户边界、Replay 和 Golden Tasks。
- Model / Tool Center：逻辑模型、Provider 政策、MCP/Tool、Fallback 和健康。
- Operations / Flight Recorder：状态、路由、Context、Capability、决策、成本和审计回放。
- Persona Studio：可靠搭子、Humor Budget、Serious Mode 和渠道风格。

## 6. 功能优先级

### P0

- TenantSecurityContext、资源级 AuthZ、Artifact/Memory/Vector/Cache 隔离；
- Task/Run/State/Event/Artifact/Evidence/Approval 契约；
- Coding Worker + Sandbox + Test/Lint/Type/SAST；
- ActionEnvelope Approval + Secret Broker；
- 规则优先 Router、Readiness、Gap 分类和 Stop；
- 5 Core Agent、Reviewer、基础 Security/QA 触发；
- Trace/Audit 默认脱敏；
- Cross-tenant Golden Tests。

### P1

- Memory Fabric、SOP Candidate/Registry、Capability Registry；
- QA/Security/IAM/Privacy Specialist 完整能力；
- 开放任务 Capability DAG；
- 报告/Schedule、GitHub App、IDE/ACP、组织知识库；
- Security/Memory/Capability UI。

### P2

- 自动模式挖掘、SOP 推荐、临时 Capability 晋升；
- 离线学习 Router、Shadow/灰度策略优化；
- 受控第三方 Skill/Capability 市场；
- 专属计算池和高级合规包。

## 7. 非目标

- 不让 LLM 成为权限权威或安全 Gate。
- 不默认无人审批执行生产写入、自动 Merge、删除或转账。
- 不把所有检查包装成 Agent；确定性能力保持工具/服务。
- 不把聊天记录全部长期保存。
- 不让 Agent 自动将一次性指令晋升为组织 SOP。
- 不为每种任务创建永久角色；优先 Capability 组合。
- 不在资源不可得时编造数据、测试、来源或权限。
- 不在没有 Outcome、Replay 和安全基线时上线在线自我修改策略。

## 8. 核心成功指标

### 任务价值

任务成功率、一次通过率、首个可用 Artifact 时间、复用率、部分交付价值。

### Coding / Verification

Patch 可应用、测试通过、缺陷逃逸、回滚、超范围修改、Verification Gain、Security Finding 质量。

### 智能效率

Success per Cost、Minimum-team Precision、Routing Regret、Stop Correctness、Late Blocker Rate、Gap Recovery Success。

### Context / Memory / SOP

Context Utility、Memory Precision、False Persistence、SOP Reuse Success、SOP Drift Detection、Negative Transfer。

### 开放任务

Novel Task Completion、Capability Coverage、Composition Validity、Unsupported Honesty。

### 安全与多租户

越权工具调用、跨租户泄漏、Secret 暴露、Approval TOCTOU、Provider Policy Violation、跨租户测试通过率。P0 目标均为零事件或 100% 拒绝。

### 人格体验

Serious Mode 命中、Locked-block 零变化、幽默接受率和关闭率。

## 9. 产品原则

- Workflow First
- Security / Tenant by Construction
- State and Artifact First
- Evidence and Verification First
- Minimum Sufficient Team
- Capability over Role Proliferation
- Memory with Provenance
- SOP with Version and Rollback
- Honest Gap Handling
- Separate Thinking, Doing, Authorizing and Talking
