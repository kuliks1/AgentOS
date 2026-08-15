# 24 Execution Journal 与 Model Surface

## 1. 三类事实源

- Temporal/Platform Event：任务生命周期、Retry、审批等待、外部副作用；
- Execution Journal：用户输入、模型请求来源、Assistant、Tool call/result、Compaction、Provider/Scope 变化；
- Artifact Store：大文件、完整日志、Diff、网页快照和测试产物。

三者通过 `run_id/step_id/event_id/artifact_ref` 关联，不相互替代。

## 2. 核心不变量

> 任何进入模型请求的内容，都必须能够从 Execution Journal、版本化配置和 Artifact 引用中重建。

禁止只在内存里“偷偷注入”无法重放的 Prompt、Tool schema、Memory 或安全提示。

## 3. Surface Projection

事件标记：

- `log_only`：只供审计/状态机；
- `surface.append`：进入模型历史；
- `surface.replace`：Compaction 后以摘要替代指定事件区间；
- `surface.hide`：对模型隐藏，但保留日志；
- `source_event_seqs`：声明投影来自哪些原始事件。

## 4. Compaction

Compaction 不删除原事件。它创建 `compaction/start`、摘要/替换、`compaction/end`；崩溃中断可由孤立 start 检测。优先做无模型的 Tool result 裁剪，再决定是否调用总结模型；必须保留 tool call/result 配对和安全/审批事实。

## 5. Replay/Fork

- Replay 只消费日志和固定 Provider Snapshot，不执行副作用；
- Fork 指定事件边界和新的 child/run lineage；
- 未知 required event 或不支持的 major version 必须拒绝加载；
- ignorable 扩展事件可以显式跳过；
- 生产格式必须有 migration chain，不能长期停留在“预览版无迁移”。
