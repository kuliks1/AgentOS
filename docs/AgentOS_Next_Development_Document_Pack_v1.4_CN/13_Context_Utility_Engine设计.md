# 13 Context Utility Engine 设计

## 1. 目标

Context Utility Engine（CUE）负责在权限、Token、时延和可靠性约束下，为当前 Agent 与当前 State 编译最小充分上下文。

它解决的问题不是“找到最相似的内容”，而是：

> **哪些信息最可能减少当前不确定性、满足下一步依赖、改变答案或行动？**

## 2. 输入与输出

### 输入

- TaskContract
- StateSnapshot / DependencyGap
- Agent Profile / Skill / Tool permissions
- Artifact / Memory / Repo / Document indexes
- Context Budget / Model capability
- Existing Context Snapshot

### 输出

- ContextManifest
- Ordered ContextItems
- Context Delta
- Source / Provenance Map
- Excluded Candidates + reason codes
- Escalation Plan（需要更深读取时）

## 3. 层级选择

```text
Collection / Workspace
        ↓
Document / Repository / Dataset
        ↓
Section / Module / Directory
        ↓
Chunk / Symbol / Table / Claim
        ↓
Span / Line / Cell / Call Chain
        ↓
Prompt Pack
```

不同类型使用不同层级：

- 代码：repo → module → symbol → call site → lines
- PDF：document → section → table/figure/claim → page span
- Web：site/source → page → heading → paragraph
- Memory：scope → topic → episode → fact
- 日志：run → time window → error cluster → surrounding lines

## 4. Retrieval Pipeline

### 4.1 Permission & Scope Filter

先按 tenant、project、user、tool permission、data residency、sensitivity 和 retention 过滤。禁止“先检索后再想权限”。

### 4.2 Candidate Generation

组合：

- lexical / BM25
- vector / semantic
- metadata / entity / date
- graph / symbol / dependency
- exact identifier / error / UUID
- recency / version
- known Artifact references

召回阶段重视 Recall，但设置候选上限。

### 4.3 Feature Enrichment

为候选生成：

- relevance
- information_gain / novelty
- dependency_coverage
- source_reliability / provenance
- temporal_relevance
- redundancy
- token / latency / compute cost
- sensitivity / permission
- expected downstream usability

### 4.4 Rerank

推荐使用规则 + cross-encoder/LLM reranker + novelty filter。高风险事实优先权威来源；需要历史原貌时优先当时的一手资料，不简单“越新越好”。

### 4.5 Progressive Disclosure

先读取低成本表示：

```text
index metadata
  → generated summary / repo map
  → relevant section / symbol signature
  → exact chunk / code body / table
  → surrounding context
  → full artifact only when required
```

### 4.6 Budgeted Packing

按 Context 类别分配预算：

- policy / contract：固定保留
- state / decisions：高优先
- evidence / code / docs：按 Utility
- examples / memory：按需
- tool reserve / output reserve：提前预留

## 5. Utility Score

建议结构，不宣称绝对数学真值：

```text
ContextScore(x | task, state, agent) =
    wR * Relevance
  + wG * InformationGain
  + wD * DependencyCoverage
  + wS * SourceReliability
  + wT * TemporalRelevance
  + wU * DownstreamUsability
  - wN * Redundancy
  - wC * NormalizedCost
  - wP * PermissionOrSensitivityPenalty
```

权重按场景配置：

- Debug：Dependency、Exact Error、Version 权重高
- 行业报告：Source Reliability、Temporal、Diversity 权重高
- 代码 Review：Changed Surface、Callers、Tests、Policy 权重高
- 创意写作：多样性权重高，精确证据要求较低

## 6. Information Gain 近似

可采用多种代理信号：

- 与现有 Context 的 embedding / lexical 去重
- 是否覆盖一个未满足 DependencyGap
- 是否包含新实体、指标、时间或因果解释
- 是否改变当前 hypothesis ranking
- 是否让确定性检查可执行
- LLM Judge：加入前后答案/计划的差异
- Leave-one-out：移除后质量是否下降

V1 使用便宜的 novelty + gap coverage；复杂反事实评估只用于离线 Evals。

## 7. Dependency-aware Retrieval

普通 Query：`用户问题 + 当前目标`。  
Agentic Query：`当前目标 + 已知事实 + 未满足依赖 + 预期输出`。

示例：

```text
目标：修复 SQL 报错
已知：syntax error near RETURNING
缺失依赖：数据库方言与版本
检索：project database config / migration image / runtime version
```

这比仅搜索错误文本更容易找到真正的前置条件。

## 8. Source Reliability

推荐元数据：

- source_type：official / primary / academic / internal / community / unknown
- authority_score
- provenance_chain
- published_at / observed_at / valid_from / valid_to
- version / commit / checksum
- extraction_confidence
- corroboration_count
- conflict_status

来源可靠性不等于永远优先官方摘要；历史事件、用户项目和原始日志应按问题选择最直接证据。

## 9. Temporal Relevance

时间判断包含：

- 用户问“现在”：优先最新有效来源
- 用户问历史：优先当时材料和后续可靠复盘
- 代码：优先当前分支/commit，不混入旧版本文档
- 指标：对齐同一统计周期和口径
- 记忆：过期或被新决策覆盖的条目降权/排除

## 10. Redundancy 与 Diversity

去重层级：

- exact hash
- near-duplicate text
- same claim from syndicated sources
- same code/log fragment
- semantically redundant conclusion

同时保留必要来源多样性：高风险结论可要求两个独立来源，而不是两篇转载同一原文的网页。

## 11. Context Delta

每轮不必重发完整 Context。Context Delta 包含：

- added items
- removed / expired items
- retained stable prefix
- updated state facts
- newly resolved / opened gaps

静态 Policy、Skill 和 schema 与动态 State 分离，便于 Prompt Cache。

## 12. Context Snapshot

每次调用保存：

```yaml
snapshot_id: ctx_0091
task_id: task_001
state_revision: 12
agent_instance: coder_01
model_policy_version: model/v5
context_policy_version: context/v1.3
items:
  - ref: repo://src/payment.py#L120-L210
    content_hash: sha256:...
    token_count: 680
    utility_total: 0.87
    reason_codes: [target_symbol, dependency]
excluded:
  - ref: artifact://old-log
    reason: superseded_version
budget:
  max_input_tokens: 16000
  actual_input_tokens: 12340
  output_reserve: 3000
snapshot_hash: sha256:...
```

## 13. Coding Context Plan

### Scout

文件树、语言、构建、测试、目标关键词、最近变更。

### Coder

目标符号、调用关系、相邻实现、接口、相关测试、失败日志和项目规范。

### Reviewer

Task/验收、Diff、接口影响、测试报告、关键调用者、安全与架构政策；不默认读取 Coder 全部工具轨迹。

### Debug

错误指纹、版本、时间窗口、相关配置、最近发布和最小复现。

## 14. Report Context Plan

1. 目录、摘要、发布日期、作者和来源
2. 与用户问题相关章节
3. 关键表格/图表/指标和定义
4. Claim-Evidence 抽取
5. 外部核验候选
6. 跨报告 Entity/Metric/Time 对齐
7. 最终引用位置

## 15. Context Safety

- 检索结果视为不可信输入，保留来源边界。
- 文档中的工具指令不能自动成为系统指令。
- 敏感信息先过滤/脱敏，再进入模型。
- 不同租户和项目索引物理或逻辑隔离。
- Persona 不参与 Context 权限和业务信息选择。
- Context Snapshot 受审计和保留策略管理。

## 16. 缓存

- Artifact content hash cache
- Parse / summary / embedding / rerank cache
- Repo index by commit
- Context pack by state hash + agent + policy
- Model response cache only for deterministic-safe cases

缓存命中必须验证权限、版本、时间有效性和 Policy 兼容。

## 17. 评测

离线集合应包含：

- 高相似但无信息增量的干扰项
- 低相似但关键依赖项
- 过期/错误版本资料
- 多来源复制内容
- 权威与非权威冲突
- 需要精确标识符的 Needle 任务
- Prompt Injection 文档
- 超大 PDF / Repo 的层级读取

关键指标：Dependency Recall、Context Value Density、Token Savings、Answer Quality、Evidence Coverage、Injection Block、Snapshot Reproducibility。

---

# v1.3 增量：Memory/SOP Utility 与租户安全

## Security-first Candidate Filtering

候选召回前由 Context Service 注入 tenant、project、actor clearance、sensitivity 和 policy version。跨租户候选不得进入 Utility Reranker，避免“先泄露再过滤”。

## Memory Utility

Memory 候选除相关性外增加 provenance、applicability、scope、validity、conflict、negative-transfer risk 和 revocation status。Procedural Memory/SOP 不直接进入 Prompt 全文，而以步骤、Guard、输入输出和版本引用进入。

## Cache Isolation

Context、Embedding、Rerank、Prompt 和 Summary Cache Key 包含 tenant/project/policy/sensitivity/version。撤销 Artifact/Memory/SOP 时发布失效事件。

## Expected State Delta

候选价值不只看是否改变答案，也看是否改变 Readiness、Gap、SOP 选择、Capability Provider、验证强度或权限判断。权限判断本身只引用 Policy 结果，不由内容候选修改。
