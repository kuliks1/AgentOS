# 25 Capability Seam 与 Provider Lifecycle

## 1. Capability Cell

`CapabilityDefinition + ProviderDescriptor + ConsumerRequirement + PolicyManifest + Invariants` 组成一个完整能力单元。

ProviderDescriptor 至少声明：版本、静态能力、支持的 effect class、作用域、数据分类、健康、成本、延迟、并发、可恢复性、Sandbox 需求和退出策略。

## 2. Negotiation

Consumer 可以要求 `output_schema/tool_filter/max_depth/persona/streaming/region` 等能力。Provider 不支持时返回 typed `UNSUPPORTED_CAPABILITY`，交由 Router 做替代或 Gap Recovery；禁止接受后忽略。

## 3. Provider Episode

一次使用绑定 `ProviderInstanceId` 和版本，形成 committed view。在 step/turn/effect episode 内不得悄悄切换 Provider。新 Provider 准备就绪后：

1. 停止把新消费者路由到旧实例；
2. 等待旧消费者和子资源排空；
3. 逆序撤销 R1 effects，或执行 R2/R3 reconciliation/compensation；
4. 验证 quiescence；
5. 发布新实例并让消费者重新激活。

## 4. Scope

Scope 至少包含 tenant/project/task/run/agent/child。进程内可以使用 opaque key；跨服务必须使用签名、可验证、带到期和 policy version 的 `RuntimeScope`，不能把对象引用当授权。

## 5. Subagent Provider

Subagent 是能力 Provider，不是 Agent Loop 固有部分。允许 in-process、隔离 Worker、ACP、外部产品或 Human Provider 共存；请求必须经过能力协商、深度限制、工具过滤、预算、父子 lineage 和 child-first disposal。
