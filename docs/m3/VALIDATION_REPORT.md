# AgentOS Next M3 阶段验收报告

- 日期：2026-08-17
- 版本：`agentos-next 0.3.0`
- 结论：M3 Context、Memory 与多模型数据策略阶段通过；进入 M4 前需用户确认

## 交付范围

- ContextCandidate、UtilityScore、ContextItem、ContextManifest 与 ExcludedContext 合约。
- Tenant/Project/Policy/Sensitivity/Permission 在 Utility 评分前过滤。
- 确定性 Utility 排序、Token/Output/Tool Reserve 预算打包。
- 语义内容快照哈希、幂等持久化与 API 重放。
- Tenant/Project/Policy/Sensitivity 复合 Cache Key 与引用撤销失效。
- 安全作用域 Context Search；跨租户候选不能进入 reranker。
- MemoryRecord candidate、active、conflicted、deprecated、revoked 状态机。
- Memory 来源、置信度、敏感度、用户作用域、有效期和 Policy 校验。
- Memory 撤销生成 `memory.revoked` Outbox 失效事件。
- 仅返回当前有效版本的 active Memory；撤销后旧 active 版本不可复现。
- Model Provider 按数据政策、驻留、敏感度、能力、质量和健康度选择。
- 不合规 fallback 停止；等价 fallback 明确标记 degraded。
- `context_snapshots`、`memory_records` PostgreSQL RLS 与迁移 `0007`。
- Context/Memory 创建、读取、转换 API 与动作级 OPA/PEP。

## 验证结果

| 检查 | 结果 |
|---|---:|
| 全量测试 | 133/133 通过 |
| 非集成测试 | 115/115 通过 |
| 集成测试 | 18/18 通过 |
| 覆盖率 | 90% |
| Ruff | 通过 |
| MyPy strict | 通过 |
| Alembic downgrade/upgrade | `0007 -> 0006 -> 0007` 通过 |
| Alembic current/heads | `0007 (head)` |

## M3 出口判定

| 出口 | 判定 |
|---|---|
| 跨租户 Context/Memory 候选为零 | 通过；应用前置过滤 + PostgreSQL FORCE RLS |
| Context 选择可解释、可重放 | 通过；保存选中、排除、Utility、预算与快照哈希 |
| Memory 来源/作用域/撤销可测 | 通过；版本化状态机与 Outbox 失效事件 |
| Cache/Search 不跨 Policy 或敏感度 | 通过；复合 Key 与查询前过滤 |
| Fallback 不违反数据政策 | 通过；无合规 Provider 时明确停止 |
| M2 路由与 M2.1 发布安全无回退 | 通过；全量回归 133/133 |

## 保留边界

- 当前 Search 为安全作用域索引接口与确定性候选实现；生产向量数据库 Adapter 尚未绑定具体产品。
- 不自动将 Memory Candidate 晋升为共享知识；晋升必须走显式状态转换。
- Procedural Memory 的 SOP Registry、Replay、Owner Approval 属于 M5。
- 完整 Capability Registry 与 Open-world Task 属于 M4。
- OpenHands、GitHub App/PR 和外部模型仍需真实凭据环境验收。

## 已知非阻断警告

- 禁用 pytest cache provider 时，`cache_dir` 产生 unknown-option 警告。
- Starlette TestClient 路径产生第三方 httpx 弃用警告。
