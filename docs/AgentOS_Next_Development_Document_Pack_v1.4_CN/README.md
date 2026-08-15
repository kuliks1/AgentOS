# AgentOS Next 自适应智能运行时 - 开发文档包 v1.4

版本：v1.4  
日期：2026-08-14

## 产品主张

AgentOS Next 是一个“编程优先、研究增强、安全多租户、记忆可治理、能力可组合、人格可控”的 Adaptive Intelligence Runtime。外层 Durable Workflow 管理生命周期；中层 State-conditioned Router 在 Context、Memory、SOP、Tool、Model、Agent、Verification、Human 和 Stop 之间分配下一单位计算；Security Plane 对所有身份、数据、模型、工具和副作用进行强制约束；Memory Fabric 将经过验证的事实、经验与 SOP 持久化；Open-world Task Compiler 让新任务通过 Capability Graph 组合，而不是依赖预定义角色名单。

核心命题：

> **熟悉的事复用经过验证的 SOP；陌生的事动态组合能力；缺东西时替代、获取、构建、部分交付或停止；任何时候都不允许通过幻觉补齐权限、事实和验证。**

## v1.3 增量重点

1. Agent Pool 从 5 个 Core 角色扩展为 **5 Core + 4 条件 Specialist**：QA/Test Architect、Security、IAM Advisor、Privacy/Compliance。
2. 测试与安全改为双层：Specialist 提出高价值检查，Verification Plane 的确定性 Gate 产生真实 PASS/FAIL/DENY。
3. 新增独立 **Security & Tenant Plane**：TenantSecurityContext、PDP/PEP、Secret Broker、ActionEnvelope Approval、多租户数据/缓存/向量/记忆/Trace 隔离。
4. 多租户安全从原 M6 前移到 M0/M1；不是上线前装门，而是打地基时就决定墙在哪里。
5. Context/Memory 升级为 **Memory Fabric**：Working、Episodic、Semantic、Preference、Procedural 五类记忆。
6. 新增 **SOP Registry**：重复成功任务可生成 SOP Candidate，经参数化、Replay、安全与审批后持久化执行。
7. 新增 **Open-world Task Compiler + Capability Registry**：未知任务拆成能力、资源、依赖、产物和风险，再选择 Tool/Agent/Workflow/SOP/Human Provider。
8. 新增 **Task Readiness + Capability Gap Protocol**：执行前识别阻塞，执行中按 reuse/substitute/acquire/build/narrow/partial/stop 恢复。
9. 新增跨租户、Prompt Injection、Memory Poisoning、SOP Drift、Approval TOCTOU 和 Sandbox 测试矩阵。
10. Router 继续规则优先、学习后置；记忆和 SOP 的自动演进同样先离线 Replay，再 Shadow/灰度。


## v1.4 增量重点

1. 新增 **Trusted Kernel + Composable Runtime**：安全与租户事实不可插件化绕过，其余能力可经 Seam 替换。
2. 新增 **Execution Journal + Model Surface**：任何模型可见内容可重建；Compaction 非破坏式、可 Replay/Fork。
3. Capability 从 ID/Provider 扩展为 Definition/Provider/Consumer/Policy/Invariants 五元契约。
4. 新增 ProviderInstance、Committed View、Drain、Quiescence 与 child-first disposal。
5. Tool Gateway 升级为日志先行、审批、单调拒绝 Guard、JIT Secret、Sandbox、不可变结果的安全流水线。
6. 新增 R0-R4 Effect 分类；严格 inverse 仅用于受控本地 effect，外部 IO 使用幂等、补偿或人工门。
7. 新增 Runtime Profile/Bundle/Typed Patch，有效配置带来源、hash、diff、canary 和 rollback。
8. 新增 Invariant Registry、Provider Conformance、世界状态验证、真实入口、卸载/HMR 和 Replay 测试。
9. Subagent 统一为可协商 Provider；不支持的 output schema/depth/tool filter/persona 必须明确失败。
10. 动态扩展只在签名、SBOM、来源证明、隔离、Canary 和 tenant allowlist 后进入生产。

## 文档导航

1. `01_产品说明_PRD.md`：产品定位、用户、场景、范围和成功指标。
2. `02_系统架构设计.md`：v1.3 总体分层、控制流、Security/Memory/Capability/Verification Plane。
3. `03_多Agent与上下文设计.md`：5 Core + 4 Specialist、最小团队、Context 与 Memory 路由。
4. `04_智能编排与元认知.md`：State Loop、动作空间、效用、动态拓扑和停止。
5. `05_人格与幽默引擎.md`：Grounded Content、Serious Mode、Persona 和 Humor Critic。
6. `06_工作流与接口契约.md`：Task、State、Routing、Readiness、Gap、SecurityContext、Approval 契约。
7. `07_评测安全与可观测.md`：Verification、租户隔离、质量、路由、记忆和运行治理。
8. `08_开发路线与验收标准.md`：安全前移后的里程碑、Backlog 和发布门槛。
9. `09_架构决策记录_ADR.md`：关键决定、原因、代价和可替换边界。
10. `10_官方参考资料.md`：技术选型的官方资料入口；新增设计不依赖未经验证的外部数字。
11. `11_增量评审与合并说明.md`：v1.2→v1.3 的采纳、修订和迁移影响。
12. `12_自适应计算路由设计.md`：ACR、Readiness、Gap、Capability、SOP 和 Stop Controller。
13. `13_Context_Utility_Engine设计.md`：层级检索、边际效用、Memory Utility 和权限过滤。
14. `14_路由评测与实验计划.md`：Golden、Replay、Shadow、Security/Memory/Novel Task 评测。
15. `15_参考实现与工程落地.md`：仓库、服务、数据表、伪代码和实施 Backlog。
16. `16_多租户安全与权限平面.md`：TenantSecurityContext、PDP/PEP、Secret、Approval 与数据隔离。
17. `17_验证平面与专业Agent.md`：QA/Security/IAM/Privacy Specialist 和确定性 Gate。
18. `18_Memory_Fabric与SOP持久化.md`：记忆分类、写入晋升、SOP 发现、版本和回滚。
19. `19_开放任务与Capability_Registry.md`：未知任务、Capability DAG、Provider 选择和临时能力。
20. `20_能力缺口与Task_Readiness.md`：Gap 分类、恢复顺序、部分交付和诚实停止。
21. `21_威胁模型与跨租户测试矩阵.md`：攻击面、对抗测试和安全发布门槛。
22. `examples/`：JSON Schema、YAML Policy、Agent Profile、SOP、Gap、Tenant、Approval 与测试矩阵。
23. `diagrams/`：v1.3 总体、安全、验证、记忆、能力和 Gap 流程图。

## 推荐技术组合

- Durable Workflow / Schedule：Temporal
- Agent Runtime：LangGraph + Deep Agents
- Coding Worker：OpenHands Software Agent SDK
- Adaptive Routing：平台自研透明规则/评分内核；学习型策略后置
- Model Gateway：LiteLLM Proxy
- Tool Integration：MCP + 内部 Tool Gateway
- Identity / Policy：统一 Identity Provider + PDP/PEP + Approval + Secret Broker
- Verification：CI/Test/SAST/SCA/Policy/Tenant Boundary Workers
- Memory：PostgreSQL 元数据 + Object Store + pgvector/Search Index + SOP Registry
- Data：PostgreSQL、S3/MinIO、代码索引、Evidence Graph
- Observability：OpenTelemetry + Audit + Evals + Flight Recorder
- Local：Docker Compose；Production：Kubernetes + 风险分级隔离 Worker/Sandbox

## 推荐实施顺序

`TenantSecurityContext / AuthZ / Artifact Boundary` 必须先于开放工具和多租户数据；然后完成编程纵向切片与确定性测试，再上线自适应路由、Context、Memory 和 SOP。未知任务处理建立在 Capability Registry 和 Readiness 上。QA/Security/IAM/Privacy Agent 只能在 Verification/Security Plane 已可强制执行的前提下接入。

一句务实提醒：先让系统知道“不能碰什么、缺什么、怎样证明完成”，再让九个 Agent 一起发挥聪明才智。否则不是智能团队，是九位实习生共用一张管理员卡。


## v1.4 新文档

22. `22_DeepSeek_Harness增量评审.md`
23. `23_Trusted_Kernel与可组合运行时.md`
24. `24_事件日志与Model_Surface.md`
25. `25_Capability_Seam与Provider_Lifecycle.md`
26. `26_工具安全流水线与Effect补偿.md`
27. `27_Runtime_Profile与配置组合.md`
28. `28_Invariant_Replay与测试架构.md`
29. `29_v1.4总体基线与迁移路线.md`
30. `30_DeepSeek_Harness官方源码导航.md`
