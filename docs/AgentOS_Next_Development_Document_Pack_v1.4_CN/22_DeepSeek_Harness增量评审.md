# AgentOS Next v1.4 增量评审与合并说明

版本：v1.4  
评审日期：2026-08-14  
评审对象：DeepSeek Harness 官方仓库、官方架构/生命周期/工具/子 Agent 文档，以及《A Programming Paradigm for Spatiotemporal Composability》的已上传深度分析。

## 1. 结论

DeepSeek Harness 值得借鉴，但**不应整体替换 AgentOS Next v1.3 的技术栈**。其最有长期价值的贡献不是某个 Agent Loop，而是以下运行时纪律：

1. **Capability Seam**：能力按 Definition / Provider / Consumer 分开，允许 Provider 替换而不迫使消费者分叉。
2. **Event-sourced Model Surface**：模型可见内容必须来自可重放日志；UI、恢复、Fork、遥测与评测共享同一事实流。
3. **Guarded Tool Pipeline**：工具调用在执行前记录，依次经过审批、单调拒绝 Guard、Sandbox、执行包装和不可变结果归档。
4. **Provider Lifecycle**：注册是可撤销 effect；Provider 替换时先排空消费者，保持 committed view，再逆序回收。
5. **Capability Negotiation**：Provider 不支持请求能力时明确失败，绝不“接受后静默忽略”。
6. **Profiles / Bundles / Patches**：运行时能力通过分层配置组合，而不是在单体代码里硬编码。
7. **Invariant + Replay Testing**：测试真实世界结果、真实入口、卸载清理与日志重放，而不是相信 Agent 自报完成。

## 2. v1.4 的关键改造

DeepSeek Harness 的“Everything is a Plugin”适合开发者运行时，但 AgentOS Next 面向多租户企业系统，不能照搬“没有特权核心”。v1.4 因此采用：

> **Trusted Kernel + Composable Runtime**

Trusted Kernel 固定身份、租户、PDP/PEP、审计/事件契约、Approval、Secret Broker、Durable Workflow Source of Truth 和扩展供应链验证；模型、工具、子 Agent、Memory、Compaction、UI、Connector 等在其上经 Capability Seam 组合。

## 3. 采纳矩阵

| Harness / Cordis 思想 | v1.4 判定 | 原因与改造 |
|---|---|---|
| Everything is a Plugin | 改造采纳 | 保留可替换性，但安全与租户边界进入不可绕过 Trusted Kernel。 |
| Definition / Provider / Consumer | 强采纳 | 解决能力与实现耦合，直接服务开放任务和 Provider 替换。 |
| Model-visible means logged | 强采纳 | 统一上下文、恢复、Fork、评测和审计，降低“隐形 Prompt”风险。 |
| Session durable events / agent live events | 强采纳 | 分离长期事实与运行时拦截，减少事件语义混乱。 |
| Tool monotonic guards | 强采纳 | Guard 只能拒绝/弃权，后续插件不得重新放行。 |
| One-shot fail-closed approval | 强采纳并增强 | 加入 ActionEnvelope canonical hash、资源绑定、一次性与到期。 |
| Provider capability descriptor / fail loud | 强采纳 | 防止 toolFilter、输出 Schema、深度限制被静默忽略。 |
| Provider identity / committed view | 强采纳 | 防止一次执行过程中读到两个 Provider 生命周期。 |
| Reversible effects | 分类采纳 | 本地注册/监听严格可逆；外部 IO 只能幂等、补偿或提前审批。 |
| Layered profiles and patches | 改造采纳 | 使用 typed patch、来源证明和安全单调性，不允许低层削弱高层政策。 |
| Dynamic extensions | 仅实验区采纳 | 生产只接受签名 Bundle、SBOM、扫描、Canary 和回滚，不允许 Agent 任意自改。 |
| In-process scope identity | 改造采纳 | 跨进程使用签名 Scope/Lineage/Tenant Context，不能依赖对象引用授权。 |
| Cordis 作为全部生命周期来源 | 不采纳 | 进程内组件由 Composable Runtime 管；跨服务长任务仍由 Temporal 管。 |
| 全局 100% 覆盖率 | 不照搬 | 对内核、契约和安全代码可高覆盖；全系统采用风险分层与真实行为验证。 |

## 4. v1.4 新增核心对象

- `RuntimeEventEnvelope`
- `ModelSurfaceOperation`
- `CapabilityDefinition`
- `CapabilityProviderDescriptor`
- `CapabilityConsumerRequirement`
- `ProviderInstance` / `ProviderEpisode`
- `RuntimeScope` / `SignedLineage`
- `RuntimeProfile` / `Bundle` / `TypedConfigPatch`
- `InvariantDefinition`
- `EffectJournalEntry` / `CompensationPlan`
- `ExtensionBundleManifest`

## 5. 不变的主架构

- Temporal 继续负责跨服务 Durable Workflow、Schedule、Retry 和恢复。
- LangGraph/Deep Agents 继续负责受控推理图。
- OpenHands 继续作为编程执行 Worker。
- LiteLLM 继续作为统一模型出口。
- Security/Tenant Plane、Memory Fabric、SOP、Open-world Task Compiler、Readiness、Gap Protocol 与 5 Core + 4 Specialist 保留。

## 6. 迁移原则

1. 先加 Journal 与 Capability Contract，不先做热替换。
2. 再把 Tool/Model/Subagent/Memory Adapter 迁入 Capability Seam。
3. 加 ProviderInstance pinning、Drain 与 Quiescence。
4. 加 RuntimeProfile 与有效配置快照。
5. 最后开放签名扩展、Canary 与局部热替换。

## 7. 来源

- DeepSeek Harness repository: https://github.com/deepseek-ai/deepseek-harness
- Architecture: https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md
- Tool pipeline: https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/tool-execution-pipeline.md
- Subagent: https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/subagent.md
- Capability seams: https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/capability-seams.md
- Cordis paper analysis: supplied `Cordis时空可组合性论文深度分析.md`
