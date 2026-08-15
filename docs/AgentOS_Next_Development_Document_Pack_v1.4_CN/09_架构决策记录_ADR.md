# 09 架构决策记录（ADR）

## ADR-001：混合编排，而非单一 Agent Runtime

决定：Temporal 负责外层生命周期，LangGraph/Deep Agents 负责内层推理图。

原因：长任务和 Schedule 需要确定性恢复、幂等和运维控制；Agent 图需要检查点、子 Agent 和人机中断。

## ADR-002：编程任务使用 OpenHands 专业 Worker

决定：不从零实现终端、编辑器、仓库、上下文压缩和 Sandbox 循环。

## ADR-003：统一模型出口为 LiteLLM

决定：服务只引用逻辑模型名，集中处理供应商差异、Fallback、限流、预算和可观测性。

## ADR-004：MCP 是工具协议，不是安全边界

决定：通过 MCP 接入工具，同时保留 Tool Gateway 和 Policy。

## ADR-005：ACP 仅作为 IDE 边缘协议

决定：ACP 用于 Agent 与编辑器/IDE 会话，不承担工具接入或业务调度。

## ADR-006：Artifact 与 Context 分离

决定：原始大数据只进入对象存储，Prompt 使用最小片段和引用。

## ADR-007：动态最小团队，而非固定调用所有 Agent

决定：Team Composer 根据任务创建最少 Agent；多 Agent 必须通过 Fit Gate。

## ADR-008：事实/动作与人格渲染分离

决定：先生成 ResponsePlan 和锁定块，再进行 Persona Render。

## ADR-009：严肃模式由确定性规则兜底

决定：安全、生产、权限和高风险场景强制关闭幽默，模型不能覆盖。

## ADR-010：不保存私有推理链

决定：保存 Decision Ledger、Context Snapshot、事件和 Artifact，不保存模型私有思维过程。

## ADR-011：OpenTelemetry 为统一遥测协议

决定：模型、工具、Agent、Workflow、Routing Cycle 和 Response Render 均输出 OTel。

## ADR-012：MCP Tasks Extension 不替代 Temporal

决定：MCP Tasks 只适配远端工具异步结果；平台 Schedule 和业务 Workflow 使用 Temporal。

## ADR-013：TaskState 是运行时核心对象

决定：路由、上下文、验证和停止均围绕版本化 State；LLM 会话只是执行实现。

原因：State 可回放、可审计、可跨模型/框架迁移，也能驱动动态拓扑。

代价：需要严格 Schema、事件归并和并发控制。

## ADR-014：Expected Marginal Utility 优先于单一相似度

决定：向量相似度只做候选召回；最终选择结合信息增益、依赖、可信度、时间匹配、冗余和成本。

原因：高度相似资料可能只重复问题，低相似依赖却可能改变答案。

## ADR-015：动态拓扑仅从批准模板生成

决定：Graph 可随 State 改变，但 V1 限制为 Direct、Single、Fan-out、Sequential、Review Loop、Conditional Debate 等模板。

原因：保留自适应收益，同时控制循环、权限、协调税和可测试性。

## ADR-016：失败类型改变下一路径

决定：FailureSignal 驱动 Retrieval、Tool Router、Specialist、Verifier、Human 或 Stop，不默认原路重试。

原因：缺信息、权限、工具错误和专业能力不足不是同一种失败。

## ADR-017：Debate 是条件化验证，不是默认编排

决定：仅在高价值分歧无法由确定性证据裁决时启用，并设置轮数与边际收益停止条件。

## ADR-018：编程默认少并行、强验证

决定：默认单 Coder 保持局部一致性，以测试和 Reviewer 验证；仅在模块独立且接口冻结时并行多个 Coder。

原因：代码任务常有强依赖和共享状态，盲目 Fan-out 会增加冲突。

## ADR-019：Router 规则优先，学习策略后置

决定：V1 使用规则、透明评分和小模型分类器；学习型 Router 先离线回放，再 Shadow/灰度。

原因：没有真实 Outcome 数据时，训练“智能路由”只会把猜测自动化。

## ADR-020：Policy Gate 永远高于效用评分

决定：权限、审批、数据驻留、预算、不可逆动作和安全停止不可被 Router 分数覆盖。

## ADR-021：多租户安全前移到 M0/M1

决定：TenantSecurityContext、资源级 AuthZ、数据隔离、Approval Hash 和 Secret Broker 是基础设施，不等待“生产治理阶段”。

原因：租户边界一旦晚补，会渗透到数据库、缓存、向量、Trace、Workflow 和 Connector，迁移成本与泄漏风险极高。

## ADR-022：LLM 永远不是 Authorization Authority

决定：Security/IAM Agent 只建议；PDP/PEP、Approval Service 和 Secret Broker 才能允许动作。

原因：模型输出不可作为安全授权，且可能被 Prompt Injection 或幻觉影响。

## ADR-023：有效权限取交集

决定：Actor、Tenant、Project、Task、Agent Request、Tool、Approval 与 Risk Limit 权限取交集，不取并集。

## ADR-024：审批绑定 ActionEnvelope Hash

决定：审批绑定规范化工具、资源、参数、Diff、策略和幂等键；变化后重新审批。

原因：防止审批后目标漂移和 TOCTOU。

## ADR-025：Secret 通过 JIT Capability 委托

决定：Agent 不读取长期 Secret；Tool Gateway 在策略通过后从 Secret Broker 获取短期、动作绑定凭证。

## ADR-026：测试与安全采用智能 Specialist + 确定性 Gate

决定：QA/Security Agent 提出策略和解释结果；Test/SAST/Policy/Tenant Boundary Worker 产生最终可验证信号。

原因：既获得未知问题发现能力，又避免模型口头宣布通过。

## ADR-027：Memory Fabric 分类治理

决定：Memory 分为 Working、Episodic、Semantic、Preference、Procedural；Policy 不作为可学习普通记忆。

## ADR-028：共享 Memory 采用 Candidate 晋升

决定：自动提取先进入 Candidate，经过来源、作用域、冲突、敏感度、Utility 和审批后才激活。

## ADR-029：SOP 是版本化 Procedural Memory

决定：重复成功模式可生成 SOP Candidate，但必须参数化、Replay、安全/权限评审、Owner Approval、灰度和回滚。

## ADR-030：开放任务由 Capability Compiler 处理

决定：未知任务拆为 Capability/Resource/Dependency/Output/Risk，不依赖同名 Agent 或固定 task_type。

## ADR-031：Capability 高于 Provider

决定：Planner 使用 Capability ID；Tool、Agent、Model、Workflow、SOP、API 和 Human 都可以是 Provider。

原因：减少角色爆炸，允许替换实现并支持新任务组合。

## ADR-032：Gap Recovery 是正式协议

决定：缺失项分类为信息、数据、工具、能力、凭证、权限、Provider、环境、验证、人类决策和策略冲突；按 reuse/substitute/acquire/build/narrow/partial/stop 恢复。

## ADR-033：部分交付是一等状态

决定：当范围不完整但仍有价值时，输出 completed/unavailable/impact/options；禁止脑补缺失内容。

## ADR-034：所有 Cache/Index 必须租户和策略分区

决定：Cache Key、Vector/Search、Memory、Trace、Repo Index 均包含 tenant/project/policy/sensitivity；安全过滤在候选召回前执行。

## ADR-035：策略学习和 SOP 学习均离线优先

决定：自动优化先 Replay/Counterfactual，后 Shadow/Canary；不能在生产中无审批修改权限、SOP 或 Router Policy。


## ADR-036：Trusted Kernel + Composable Runtime

决定：身份、租户、PDP/PEP、事件契约、Audit、Approval、Secret、Workflow Source of Truth 和扩展信任链属于不可绕过 Kernel；其余能力可插件化。

原因：可替换性不能以安全边界可被同级插件覆盖为代价。

## ADR-037：模型可见即日志可重建

决定：任何进入模型请求的消息、Prompt section、Tool schema、Memory、Context injection 必须由 Execution Journal + RuntimeSnapshot + Artifact 重建。

## ADR-038：Capability 使用五元契约

决定：Definition/Provider/Consumer 之外，企业运行时必须包含 Policy Manifest 与 Invariants。

## ADR-039：Provider capability 不支持时明确失败

决定：Capability Negotiation 返回 typed failure，并进入 Substitute/Gap；禁止静默忽略输出 Schema、深度、Tool Filter 或 Persona。

## ADR-040：Provider Episode 使用 committed view

决定：一次 step/turn/effect episode pin ProviderInstance；替换时先 drain 消费者，再逆序清理。

## ADR-041：工具拒绝单调且最终结果不可变

决定：Guard 只能 deny/abstain；任何 deny 后不得重新 allow；final ToolResult 冻结并记录为事件。

## ADR-042：Effect 按 R0-R4 分类

决定：严格 inverse、desired-state reconcile、Saga compensation 和 irreversible gate 分开建模，禁止把外部 IO 假装成可逆。

## ADR-043：配置使用安全单调的 Runtime Profile

决定：Platform/Product/Org/Tenant/Project/Task/Run 分层组合；安全字段 deny-wins/intersection，普通字段 typed patch。

## ADR-044：Dynamic Extension 生产准入受供应链治理

决定：Agent 只能在隔离实验区生成扩展；生产需签名、SBOM、provenance、静态/动态扫描、Canary、Owner 和 Rollback。

## ADR-045：Temporal 与 Composable Runtime 分层

决定：Temporal 管跨服务 Durable Workflow；Composable Runtime 管 Worker 内 Provider 组合。两者通过事件和 Activity Contract 连接，不互相取代。
