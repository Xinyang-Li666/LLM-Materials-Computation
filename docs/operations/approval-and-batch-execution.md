# 集中审批、条件式授权与固定批次执行

本页是 2026-09-24 弹性复盘的后续通用实现，材料、模型、参数和任务数量由项目提供。
既有项目继续使用原来的分阶段审批和窗口策略。新功能由新项目明确选择，也可只启用其中一项。

## 一次确认多个已就绪审批点

Codex 使用 `approve_bundle`，同时提供 `actor` 与 `payload.items`：

```json
{
  "kind": "approve_bundle",
  "project_id": "my-study",
  "actor": "user",
  "payload": {
    "items": [
      {"stage": "design", "artifact_version": 1, "artifact_hash": "<设计SHA256>"},
      {"stage": "plan", "artifact_version": 1, "artifact_hash": "<计划SHA256>"},
      {"stage": "start", "artifact_version": 1, "artifact_hash": "<同一计划SHA256>"}
    ]
  }
}
```

先展示已经冻结的内容、动作、预算与变化原因，再把用户的一次明确确认传入。各门禁仍分别保存
批准人、版本和哈希。所有条目先预验证，后项无效时不落前项；中途进程退出可原包重放，已写批准
不重复登记。没有准备好的提交清单不能塞入包中，普通“继续”也不构成新批准。

## 可选：有边界的整项研究授权

用户希望正常阶段自动推进时，Codex 先完成设计和计划讨论，再准备 `ResearchAuthorization`。
`prepare_research_authorization` 的 `payload.scope` 包含：

- 当前设计、计划的版本与哈希；
- 服务器项目根目录；有序阶段及其前置阶段；
- 各阶段模型、完整类型映射、方法、环境/profile、资源请求的固定哈希；
- 输入生成规则身份、初始结构/来源哈希、固定参数和允许范围；
- 执行策略（窗口或数组及限额）、最大任务数、每任务成本及总预算；
- 必需准备检查及其版本、阶段完成验收检查及其版本。

返回冻结工件后，用户明确批准其版本和哈希；Codex 调用 `approve_research_authorization`，
使用 `actor` 和 `payload.artifact_version/artifact_hash`。批准范围的 JSON Schema 位于
`schemas/workflow/research-authorization.schema.json`。批准准备不等于批准范围本身。

准备适配器完成真实检查后，通过 `bind_submission_scope` 提交 `SubmissionScopeEvidence`。
它引用已存在的提交清单及实际输入哈希，不能只提供一个抽象生成规则哈希。每个必需检查的
`CheckReceipt.dependency_hashes` 必须包含：

```text
manifest        = 实际提交清单哈希
scope           = 用户批准的范围工件哈希
facts           = evidence.facts_hash()（不含 check_ids）
generation_rule = 已批准的输入生成实现/规则哈希
```

这些回执必须由准备适配器运行既有输入、模型、参数和科学检查后产生。不能让 LLM 声称
“检查通过”，也不能用固定返回 passed 的函数替代检查。程序另外从实际执行台账及准备工件
核对任务、输入、目录、profile、资源身份和预留计算量。

在 `submission_review` 阶段，Codex 调用 `run_until_pause` 会核验范围并登记实际清单的派生
提交批准；没有证据、越界或预算不足时给出具体原因。下一次正常“继续”可以执行已批准批次，
不需要用户再批准同一范围。仍使用现有失败处理规则，失败不自动重提。

阶段计算及科学验收通过后，通过 `record_stage_completion` 登记 `manifest_hash`、
`outputs`（名称到 SHA256 的映射）和 `check_id`。该完成回执必须来自阶段指定的检查器，
依赖包括 `scope`、`manifest`、`outputs=content_hash(outputs)`。程序还核对台账中实际任务均已
成功。下一阶段只能使用这些已接受输出；前面任何已执行阶段未完成或状态不确定时暂停推进。

`revoke_research_authorization` 可撤销指定范围；尚未启动的派生提交批准失效。已经在调度器中
的作业不自动取消，取消仍是单独动作。重新批准不同范围会建立新的预算账户，必须展示新增预算；
不能把它当作无交互的预算重置。同一范围中的同一阶段只接受一个清单，重试或替换须另获授权。

## 执行上下文只配置一次

程序要核对真实准备工件和任务状态，因此项目目录需要 `execution-context.json`：

```json
{
  "workspace_root": "<现有DPDispatcher准备工作区>",
  "ledger_path": "<现有执行台账SQLite文件>",
  "profile_path": "<现有ExecutionProfile JSON文件>",
  "root_registry_path": "<SSH已有远端工作根登记目录>"
}
```

相对路径基于该项目目录，也可引用已有绝对路径。文件只引用已有配置，不复制密钥，不重新安装环境。
`root_registry_path` 在 SSH 模式必需，指向已有 `remote-root-bindings.json` 所在目录；本地模式可省略。
Python 嵌入使用可以通过 `RuntimeOverrides.research_execution_context` 返回已有 ledger/adapter。
没有执行上下文时会明确要求补接，不能仅凭旧成功记录自动提交。

## 固定批次与并发语义

提交清单中的 `execution_strategy` 是审批内容的一部分，不能在执行时临时放大。

| 模式 | 配置 | 含义 |
| --- | --- | --- |
| `sliding_window` | `max_unfinished: 2`、`max_running: null` | 排队和运行合计最多两个未完成作业 |
| `scheduler_array` | `max_unfinished: null`、`max_running: 2` | 一次提交固定数组，最多两个数组元素同时运行，其余排队 |

弹性准备快照 `elastic-preparation.json` 可包含该字段，协调器会将它冻结到阶段清单；直接使用
Python 协调器时传 `execution_strategy`。不提供时保留原接口行为。
启用新策略时，准备回调及快照中的每个 attempt 还必须提供 `execution_input_hash`（实际输入文件
集合摘要）；原 `input_hash` 继续代表生成请求身份。预检回执应绑定实际文件摘要，不可混用。

固定数组复用 DPDispatcher 1.0.3 的 `SlurmJobArray`，薄适配只在其生成的唯一数组指令后追加
`%max_running`，并通过现有接口逐元素查询。只接受相同资源、无相互依赖的固定任务集合。
每项保留独立任务/attempt 身份及 `父作业号_元素序号`，数组身份包含完整成员和并发设置。
未验证的 DPDispatcher 版本或非 Slurm 后端不会静默转换为全量普通作业。

数组中的任务可能在发现某个元素失败前已经排队；失败不会自动撤回这些队列项，也不会自动重试。
系统停止后续阶段，由用户决定已排队/运行作业的处置。窗口模式在发现失败后停止补交。
恢复时优先读取已存数组收据；提交响应丢失则只对账，不重复提交。

数组输出位置以每个 attempt 的 `array-membership.json` 中实际数组远端根为准，不能沿用原
单任务 submission 的远端目录。下载与归档使用该数组上下文及现有收集器，科学验收仍独立记录。
Codex 可调用 `collect_execution_outputs` 下载已经调度成功的成员并归档；重复调用复用收集回执。
Python 使用 `DPDispatcherArrayBackend.download_outputs(attempt_id)` 可接入已有收集流程。

## PMIx 等运行诊断

`PreflightRequest.diagnostic_rules` 默认为空。规则必须来自已查明且明确接受的诊断范围，绑定
运行、输入集合、模型与软件身份，并保存原审核证据。可以进一步限定 attempt IDs。
默认匹配完整 stderr 的 SHA256；`signature_mode: pmix_pid_v1` 是显式可选项，仅归一化已知
PMIx 行前缀中的数字 PID，主机、错误码、正文和其他行仍需完全一致。

接受规则还必须同时满足：调度成功、明确退出码 0、LAMMPS 完成标记、有效数值及完整输出。
新的错误或缺失结果不会被规则覆盖。原始 stderr 摘要始终保留，规则改变会改变预检输入身份。
`PreflightOutputBundle.exit_code` 应由实际进程/调度结果提供，不能因希望通过而填 0。

## 检查频率

准备和首次提交核对实际冻结输入；轮询只读台账与调度状态，恢复读取身份工件。
参数、实现或输入发生变化才重新运行受影响检查；分析仍使用已有增量缓存。
本轮本地测试不等同于新集群对作业数组的实测，首次采用数组时仅需一个小批次验证站点兼容性。
