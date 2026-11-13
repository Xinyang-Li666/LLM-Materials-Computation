# Codex 四角色科研共研

负责人是用户的交流入口，主持研究讨论、取舍和稳定中文主报告；两位研究者提出设计、竞争解释和区分性下一步；工程师复用建模、调度、收集和分析能力。角色不要求常驻进程。关键科学问题使用两个实际不同模型，普通技术整理不强制启动讨论。

## 首次绑定与正常续接

公开模型池位于 `examples/config/co-research-policy-v1.json`。它是政策模板，不证明模型可用，也不会改变当前会话模型或私有配置。课题首次按用户已批准的 policy hash 调用 `bind_co_research_policy`；已经绑定的课题继续复用自己的快照。共享侧的可选政策 sidecar 可保存批准来源，负责人读取后绑定本课题；旧课题不自动随默认政策更新。

新政策允许在批准池内选模型与允许强度，不逐次审批；池外变动要更新批准政策。旧未适配课题仍适用原覆盖批准规则。人机模式与关键共研分别处理：自主模式也需要关键不同模型参与，且只能消费已有研究授权和预算。

通过现有 Codex bridge（`llm-materials agent --request-json ...`）使用下列 intent。它是负责人内部调用的工具接口，用户无需手工运行 CLI、搬运回答或填写模型 API Key。原生 Codex 规划现在返回 `host_handoff`，继续同一课题会复用它。

| intent | payload 关键字段 | 结果/作用 |
| --- | --- | --- |
| `bind_co_research_policy` | `policy`, `approved_hash`；外层 `actor` | 绑定精确政策，重复同值无副作用 |
| `prepare_co_research` | `question`, `trigger`, `evidence`, `choices` | 冻结两位不同模型和共同证据；不调用模型 |
| `claim_co_research_dispatch` | `discussion`, `dispatch` | 调用宿主前保存意图，占用额度 |
| `record_host_dispatch` | 上两项及 `agent_id` | 登记真实宿主对象 |
| `record_host_result` | `discussion`, `dispatch`, `output`, `source_ref` | 校验提案、身份及冻结请求；保留未核验结果 |
| `followup_co_research` | `discussion`, `slot`, `prompt` | 准备原研究者的跟进回合 |
| `replace_co_research` | `discussion`, `dispatch`, `model`, `effort`, `source_ref` | 仅凭可信的确证未启动回执替换；计入原预算 |
| `resume_co_research` | `discussion` | 读取原关联、状态、产物；不产生模型调用 |
| `record_co_research_synthesis` | `discussion`, `decision`, `rationale`, `disagreements`, `unresolved` | 保存综合与输出引用，更新已有研究上下文 |
| `submit_codex_planning` | `planning_key`, `draft` | 通过原 schema 回填设计/计划工件；不代替审批 |
| `extend_co_research_budget` | `discussion`, `max_calls`, `approved_hash`, `authorization_ref`；外层 `actor` | 记录明确批准的额度扩展，不授权科研计算 |

`trigger` 为 `research_plan`、`next_direction`、`scientific_conflict` 或 `core_conclusion`。`evidence` 是选定证据引用到精确 SHA256 的映射。`choices` 例如 `[["gpt-6.1-sol","medium"],["gpt-6-astra","low"]]`。资料通过引用按需读取，不能只给不可理解的摘要，也不发送整个知识库或凭证。

`output` 遵守 `schemas/routing/scientific-proposal.schema.json`；`proposal` 为必填，候选路线、机制、证据、竞争解释、区分性下一步和未解问题按需填。若附带问题/证据 hash，必须吻合。综合可附 `adopted`、`not_adopted` 和 `decision_status`（`can_advance`、`needs_evidence`、`budget_paused`），不强迫一致。科学上足以选择下一步时，两次就可结束。

## 宿主调用与身份

Python 负责准备、校验与持久化；负责人使用当前真实宿主的 spawn/followup/wait 能力。不能把一串路由 JSON 当成已执行，也不能自动回退外部 API。先认领，再调用宿主，再登记真实 agent ID；跟进调用原对象。分别构思阶段不提前泄露另一位研究者本轮推荐。

原生身份适配器从 `$CODEX_HOME/sessions`（未设置则使用用户 `.codex/sessions`）读取宿主会话 JSONL。`source_ref` 为该根下的相对文件路径，可用 `#turn=实际turn_id` 固定回合。读取 `session_meta` 的会话 ID 及 `turn_context` 的 model、effort/reasoning_effort、turn_id；忽略模型回答中的身份声明。源路径不得逃逸该目录。

这是本机宿主会话元信息的可观察依据，不是服务端模型实现的密码学证明。平台缺少任一必要字段时返回 `returned_unverified` 和 `identity_gaps`，不猜别名或填默认值，不计为关键共研通过。错 agent、模型、强度、已提供的父证据或输出摘要会被拒绝。已核验结果固定来源和输出，重复登记不会降级或覆盖。

当前原生会话读取器用于身份核验，不从超时推断“未启动”。替换接口只接受可信来源适配器明确提供的未启动证据；原生宿主无法提供此证据时，保留未知并停止该讨论的新增分派。不能通过填写 `output` 字段伪造这种回执。

## 预算、恢复和权限

默认最多四次研究请求（两次首轮、最多两次跟进/替换）；响应未知保留额度，轮询不计次。不承诺平台内部不可观察的 token、计费或重试次数。同一问题与证据重复准备不会重置额度。讨论已综合后不追加回合；证据改变时版本化新讨论。

认领后的未返回请求一律先对账原宿主对象，不能再次认领或直接重发。已返回未落盘则回收同一对象的结果；已登记未综合则复用产物。讨论文件是宿主交接事实的权威保存，原 DispatchLedger 是其投影；续接可修复两次落盘之间的中断。没有跨系统 exactly-once 保证。

预算扩展的批准 hash 是以下对象的 `workflow.approval.content_hash`：`project_id`、`discussion_id`、`evidence_hash`、`policy_hash`、新 `max_calls`、`authorization_ref`。深度共研由用户批准；自主模式只能引用既有明确的总讨论额度，不能把普通“继续”当成无限预算。

研究者只读证据并输出方案。工程师在批准相对路径中准备技术产物；涉及执行的冻结请求包含 `execution_scope_ref` 和 `execution_manifest_hash`，但这些字段本身不授予权限。负责人调用既有准备/执行入口，由原授权和精确提交校验决定能否执行。所有角色均不能自行关闭 `cannot_approve_or_submit`，不新增调度系统。

## 报告、迁移和当前验收范围

综合更新现有 research-context 的进展与讨论引用，保留协作方式和主报告路径。负责人把科学发现、竞争解释和选择依据融入原主报告；不会因讨论自动重写主文、恢复暂停或发起计算。主文继续执行逐句论证规则，技术身份与预算放附件。

旧硼化物的 `LLMPlanner` 继续使用原 `parse_json_tasks`、`Task` 和 `validate_task_batch`。新 `CodexPlanningArtifactClient` 通过原可注入 callable 读取冻结产物，核对项目、输入、schema、证据版本和输出摘要，不要求模型服务密钥。显式 API 路径保留，MP 数据服务凭证独立处理。

精确未应用补丁及来源摘要在 `docs/acceptance/2026-11-12-codex-co-research/migration/`。其中 `evidence_hash` 占位必须由当前真实证据替换；规划产物由负责人从实际共研中形成，不能拿测试数据启动科研。旧 YAML 没有实际调用主程序入口可直接替换，因此补丁提供明确的 `planner_client_from_settings` 工厂，原调用方使用 `LLMPlanner(planner_client_from_settings(settings))`；仅改 provider 无效。

迁移只在确认课题非运行状态、源摘要仍一致且批准精确预览后应用；未知/运行状态、源变更均不写入。新共享课题继承批准 sidecar，已有课题缺 sidecar 时不静默迁移。临时副本已验证原配额/科研参数保持、显式 API 兼容、新课题继承及重复应用。外部实写与真实不同模型共研尚未进行，软件测试不能替代这两项。
