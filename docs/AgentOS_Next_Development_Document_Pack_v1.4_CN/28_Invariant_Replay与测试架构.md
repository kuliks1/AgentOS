# 28 Invariant、Replay 与测试架构

## 1. Invariant Registry

Invariant 由能力 owner 声明，平台统一执行：

- 模型可见内容可从 Journal 重建；
- Tool call/result 配对且最终结果不可变；
- TenantSecurityContext 不丢失；
- 未审批外部副作用为零；
- Secret 不进入 Prompt/Trace/Artifact；
- Provider unload 后资源与子任务达到 quiescence；
- 一个 episode 内 ProviderInstance 稳定；
- Compaction 不丢失审批、风险、工具结果和证据引用。

## 2. 测试层次

1. Schema/Contract unit；
2. Provider conformance；
3. Lifecycle cleanup/HMR；
4. Journal projection/replay/fork；
5. Tool pipeline/approval/guard；
6. Sandbox/tenant boundary/security；
7. Golden Task；
8. Real entry-path smoke；
9. Real-provider E2E（有 Key 时）；
10. Crash/chaos/rollback。

## 3. Verify the World

Agent 说“文件已写、测试已过、服务已启动”不算证据。测试必须重新读取文件、重跑命令、查询外部系统或验证 Artifact/hash。

## 4. 覆盖率原则

Trusted Kernel、AuthZ、ActionEnvelope、Event migration、Guard 和 Effect Journal 追求非常高的分支覆盖；业务插件采用风险分层。覆盖率不是替代 replay、世界状态验证、故障注入和真实入口测试的万能指标。
