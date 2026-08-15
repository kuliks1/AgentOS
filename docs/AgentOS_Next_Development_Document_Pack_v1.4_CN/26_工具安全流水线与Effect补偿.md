# 26 工具安全流水线与 Effect/Compensation

## 1. Pipeline

`log intent -> canonicalize -> pre-policy -> approval -> monotonic guards -> capability lease -> sandbox/egress -> around dispatch -> post-policy/DLP -> finalize -> immutable result`。

工具主体不直接读取 Secret；Tool Gateway 在 ActionEnvelope 通过后获取动作绑定的短期能力凭证。

## 2. Monotonic Guard

Guard 只有 `deny` 或 `abstain`。一旦某个 Guard 拒绝，后续插件不得重新允许。Provider identity、resource target 和 canonical parameters 在 guard 后冻结；若发生变化必须重走策略与审批。

## 3. Effect Classes

- R0 Pure：只读或纯计算；
- R1 Strictly Reversible：注册、监听、临时文件、局部资源，记录 inverse 并 LIFO；
- R2 Idempotent/Re-creatable：通过 desired-state reconcile 恢复；
- R3 Compensatable External：邮件、发布、远程写入，使用 Saga 补偿与验证；
- R4 Irreversible/High-risk：无法可靠补偿，必须提前审批、缩小范围和人工门。

## 4. Effect Journal

每项记录：forward intent、effect class、resource、idempotency key、inverse/compensation、evidence、状态、重试、审批、ProviderInstance 和最终验证。

## 5. 关键限制

Cordis 的 inverse 保证依赖作者正确实现且 effect 在受控 Context 内。生产系统不得把“有 disposer”解释为任意外部世界可回滚；必须显式分类并给出补偿或不可逆声明。
