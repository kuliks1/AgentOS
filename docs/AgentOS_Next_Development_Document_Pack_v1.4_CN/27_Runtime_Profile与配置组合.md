# 27 Runtime Profile、Bundle 与 Typed Patch

## 1. 分层

`Platform Baseline -> Product Bundle -> Organization -> Tenant -> Project -> Task -> Run`。

每层输出有来源、签名、版本和 owner。最终产生不可变 `EffectiveRuntimeSnapshot`，所有 Agent/Tool/Model 调用引用其 hash。

## 2. 安全单调性

- 下层可以减少权限、缩小工具、降低预算；
- 下层不能开启上层禁止的外部模型、网络、数据驻留或高风险动作；
- 安全字段使用 intersection/minimum/deny-wins，而不是 last-write-wins；
- 普通体验字段可使用 replace/merge，但必须有 typed schema。

## 3. Typed Patch

Patch 不是任意 YAML 覆盖。操作限定为：`insert/replace-field/remove/restrict/enable-if-allowed`，必须声明目标 row id、precondition hash 和 policy impact。整行替换只在可信管理面允许。

## 4. 运维

- `dump-effective-config` 展示最终树、来源和拒绝原因；
- 支持 diff、dry-run、canary、rollback；
- Bundle 升级触发 Provider lifecycle，而不是粗暴重启全部任务；
- 正在执行的 Run 默认 pin 旧 Snapshot，除非安全撤销要求强制 drain。
