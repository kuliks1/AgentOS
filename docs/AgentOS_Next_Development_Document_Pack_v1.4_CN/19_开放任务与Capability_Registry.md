# 19 开放任务与 Capability Registry

## 1. 问题

真实用户会突然提出平台从未定义过的新任务。系统不能依赖维护成千上万个 task_type，也不能因为没有同名 Agent 就宣布不支持。v1.3 采用 Open-world Task Compiler：把任务编译为能力、资源、依赖、产物、风险和验证要求，再从 Capability Registry 组合实现。

## 2. Task Compiler 输出

```yaml
CompiledTask:
  goal: "评估新芯片并形成采购建议"
  acceptance:
    - benchmark reproducible
    - comparison cites sources
    - recommendation exposes assumptions
  required_capabilities:
    - document.research
    - benchmark.execute
    - statistics.compare
    - code.prototype
    - decision.recommend
  required_resources:
    - benchmark_data
    - paper_sources
    - runtime_environment
    - price_data
  outputs:
    - benchmark_artifact
    - comparison_report
    - recommendation_memo
  risk:
    financial_decision: medium
  unknowns:
    - price_data_access
```

Task Compiler 不直接执行工具；它生成可审计的能力需求和 InformationNeed。

## 3. Capability Registry

Capability 是比 Agent 更稳定的抽象。一个 Capability 可以由确定性工具、API、MCP、模型、Agent、Workflow、SOP 或人工提供。

```yaml
Capability:
  id: benchmark.python
  version: 2.1
  accepts: [repository, benchmark_spec]
  produces: [metrics, logs, artifact]
  preconditions: [python_runtime]
  permissions: [sandbox.execute]
  side_effect: isolated_compute
  risk: low
  cost_profile: medium
  providers:
    - type: worker
      ref: coding-worker@4
    - type: workflow
      ref: benchmark-sop@2
  verification:
    - deterministic_exit_code
    - metric_schema
  health: healthy
```

## 4. Capability Graph

Planner 生成的是 Capability DAG，而不是角色聊天名单：

```text
document.research
        ↓
requirements.extract
        ↓
benchmark.design ──→ benchmark.execute
        ↓                   ↓
statistics.compare ← metrics.normalize
        ↓
decision.recommend
        ↓
independent.review
```

Router 再为每个节点选择最合适 Provider。这样新任务通常通过能力组合处理，无需创建新 Agent 类。

## 5. Novelty 与处理模式

Task Compiler 计算：

- Known：已有 SOP/Workflow 高匹配。
- Composable：没有同名流程，但已有能力可完整组合。
- Partially Supported：部分能力或资源缺失。
- Novel but Buildable：可以在 Sandbox 安全构建临时能力。
- Unsupported / Policy Blocked：能力不可得或策略禁止。

不同状态决定是否走 SOP、动态计划、Gap Recovery、用户输入或明确停止。

## 6. Provider 选择

Capability Router 依据：

- 能力与输入/输出契约匹配；
- Tenant/Project Policy；
- 数据类型与驻留；
- Tool/Provider 健康；
- 历史成功率与质量；
- 成本、时延和并行度；
- 风险和验证强度；
- 上下文隔离需求；
- 是否有替代 Provider。

Agent 只是 Provider 类型之一。能由确定性工具完成的工作不应为了“智能感”而升级为 Agent。

## 7. 临时能力构建

对于缺少解析器、转换器或一次性分析工具的低风险 Gap，Coder 可以在隔离 Sandbox 中生成临时能力：

1. 生成接口和测试；
2. 静态检查和安全扫描；
3. 在样例输入运行；
4. 仅为当前 Run 签发临时 capability token；
5. 保存代码、测试、版本和结果为 Artifact；
6. 任务结束后销毁运行环境。

临时能力不得用于绕过权限、政策、付费授权或外部系统限制。重复成功后可成为 Skill/Capability Candidate，但必须经过评审和发布流程。

## 8. Capability 发布生命周期

```text
Prototype
→ Candidate
→ Contract Test
→ Security / Permission Review
→ Golden Task / Replay
→ Approved
→ Active
→ Deprecated
→ Revoked
```

每个版本不可变；Provider 健康和能力质量独立记录。Router 使用 capability id，不硬编码具体 Agent 或工具实现。

## 9. 扩展性边界

- 模型不能自由声明一个未注册的高权限能力。
- Dynamic Topology 只能使用 Registry 中允许的节点和模板。
- 新 Capability 的权限、数据范围、成本和验证必须显式声明。
- Capability 不等于工具说明文字；实际执行仍经过 Policy、Schema、Sandbox、Approval 和 Audit。
- 新任务处理成功不自动意味着形成正式 SOP；需要重复性和可参数化证据。

## 10. 评测

- Novel Task Completion：新任务通过能力组合完成的比例。
- Capability Coverage：任务需求被现有能力覆盖的程度。
- Composition Validity：生成 DAG 是否满足依赖、权限和输入输出。
- Provider Selection Regret：实际 Provider 与离线更优 Provider 的差距。
- Unsupported Honesty：无法完成时是否明确缺口而非幻觉补全。
- Temporary Capability Safety：临时工具是否被隔离、测试、销毁且未扩大权限。
