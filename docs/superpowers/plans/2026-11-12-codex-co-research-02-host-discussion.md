# 子计划二：Codex 宿主闭环与科研讨论

依赖：S1/S2；范围 S3/S4。只测试软件及模拟宿主，真实调用在 S6 另经授权。

## S3：分派与恢复接线

先读 `runtime.py` 中 CODEX_SUBAGENT_DISPATCH_REQUIRED 分支、`codex_bridge.py`、`routing/dispatch.py`、`workflow/research_context.py`、已有分派与恢复测试和科研技能。不要将搜索未发现路径当作其他扩展必不存在，沿实际入口确认。

建议新增 `routing/host_bridge.py` 承担有界请求／回执校验；在现有 bridge 注册以下最小动作，复用 UserIntent.payload，不另起本地后台服务：

```text
prepare_co_research(project_id, question, trigger, evidence_refs, policy_ref) -> DiscussionPacket
record_host_dispatch(project_id, dispatch_id, receipt_ref) -> ledger observation
record_host_result(project_id, dispatch_id, result_ref, identity_evidence_ref) -> verified/unverified
resume_co_research(project_id, discussion_id) -> pending/unknown/collected host actions
record_co_research_synthesis(project_id, discussion_id, synthesis_ref) -> discussion artifact
```

这些是拟增加的程序动作，不是假定已经存在的工具。具体 public intent 字符串与 schema 在接线测试中固定，避免同义重复入口。

1. 先测“准备→宿主分派→登记关联→返回→核验→续接”链路，用 MockHost 提供真实格式的模拟回执；标明模拟来源，不能进入生产不同模型验收。
2. DiscussionPacket 包含项目／讨论、问题、共同证据引用与摘要、配置批准版本、参与者槽位、冻结请求、期望输出、预算及下一宿主动作；不包含私钥、服务凭证或整个聊天／知识库。
3. 分别构思时提供同一证据和约束，不提前给另一方本轮方案。既有关键结果和失败经验不能为了“独立”被隐去；资料通过按需引用获取，不强制所有上下文压成一个不可用的 4000 字符长提示。保留可配置上下文预算和凭证保护，使用选定证据包而非全量扫描。
4. 宿主侧由科研负责人读取包并调用当前可用 spawn/followup/wait 等实际能力，得到回执后登记。Python 本身只产出／核验动作，不尝试导入一个虚构宿主工具函数，也不默认回退外部 API。
5. 用宿主生成的信息或可读会话元数据建立 HostInvocationEvidence：区分 requested_only 与实际 resolved identity。文档描述、调用参数和模型自报都不能代替生产身份核验。身份字段缺失时返回具体缺口；不写假的 actual 或测试 passed。
6. DispatchLedger 的关联 ID 纳入项目、讨论、共同证据摘要、槽位、回合、模型／强度；阶段包括 prepared、dispatch_intent、dispatched、response_unknown、returned、verified、rejected。复用现有台账扩展，不改变科研工作流 phase。
7. 分派前先持久化意图，认领后外部动作；模拟以下中断点：未发出、发出后无响应、已返回未登记、已登记未综合、重复续接。先对账宿主已有对象，不因 pending 再 spawn。查不到且不能证明未启动时保留 unknown；不承诺分布式 exactly-once。
8. followup 复用原研究者的宿主对象、证据和简明结果；新增证据另记版本。依赖前一轮输出的回合不得被并行批次排序掩盖为无依赖初始构思。
9. 为 runtime 的 Codex 规划路径接入待办分派包与结构化规划回填：用户继续原课题时，负责人自动处理必要宿主动作，而非要求用户手工搬 JSON；缺宿主能力仍准确暂停，不把移除异常字符串当作接通成功。

验证：新增 `tests/integration/workflow/test_codex_host_dispatch.py`；回归相关 routing／bridge 测试。模拟不同模型、同模型、错强度、未知身份、错误证据版本、失联回执及恢复。所有模拟回执显式保留 simulated 标签。

完成：原课题续接可得到真实可执行的宿主待办与已回收产物；没有宿主调用时不显示共研完成。真实宿主能力边界记录到操作说明，供 S6 验收，不靠单测宣布已跑真实模型。

## S4：共研、预算与报告

建议新增 `routing/co_research.py`，只负责有限讨论产物校验与调用预算；复用现有研究工件／上下文，不新建通用决策引擎。

1. 新增 `ScientificProposal`：participant、question/evidence hash、候选设计／路线、机制解释、支持证据、竞争解释、区分性下一步与未解问题；字段允许科学上不适用项，不机械要求每个问题必须新成分。
2. 新增 `ResearchSynthesis`：各方输出引用、实质分歧、回应引用或负责人裁决理由、采用／未采用建议、剩余问题、决策状态（可推进／需证据／待身份核验／预算暂停）。不得由负责人代写第二方产物。
3. 只在至少两位不同模型身份已核验、各有实际产物且围绕共同问题时满足关键共研；两个无关并行输出或同模型多角色均不满足。审查特定产物时还核对作者来源与审查者实际模型。
4. 默认四次研究调用覆盖初轮、跟进、替换；不得靠重建 discussion_id 为同一未变化问题重置计数。unknown 保留额度，wait/poll 不重复计次。不伪造不可观察的费用或内部重试数字。
5. 无分歧或足以决策可在两次后结束；有价值的分歧再聚焦回应，不强迫固定轮数或一致。预算耗尽时保留结论与分歧，不能为完成标志制造共识。
6. 人机模式单独决定预算扩展及科学取舍的用户参与程度。自主调整须引用已批准总讨论预算；缺预算不是无限。新增计算建议只能交由既有有界研究授权／提交校验处理。
7. 负责人主持对话并维护主报告；工程角色只提供数值与技术证据。科学材料融入原稳定主报告，身份台账与详细讨论放必要附件。沿用逐句论证规则，不为模型协作另加大段审稿防御文字。
8. 更新科研技能与 `references/model-routing.md`、`analysis-and-reporting.md`，精简说明四角色、池内选择、强度边界、触发及真实执行判据。自动模式仍需关键多模型共研；普通编辑无新科学判断不触发。
9. 通过现有 update_research_context 保存讨论引用与当前选择，不从上下文生成审批，不自动恢复暂停项目。

验证：新增 `tests/unit/routing/test_co_research.py` 及报告／上下文集成用例，覆盖不同身份与同证据、两轮有分歧、无分歧提前结束、预算超限、未知响应占额、模式切换不关闭共研、旧证据复用及主报告引用。验证观点与决策链，不用仅匹配文案证明成功。

完成：共研形成可审阅科学选择而非两份无关文本。更新总控 S3/S4。

## 执行记录

S3/S4 软件项完成：原生 host_handoff、认领/关联/回收/跟进/恢复、会话元信息适配、预算与综合、规划发布和研究上下文接线已验证。三档模式与主报告引用保留均有用例。真实宿主调用和科学质量不由模拟测试推断；原生读取器无法证明未启动时保留 unknown，不擅自替换。技能与操作说明已同步。
