# Goal-directed analysis, discussion, reports, and research continuity

Help the researcher make the next useful scientific decision. A calculation or report is a completed stage, not necessarily the end of the research direction.

## Start from the research objective

Reason from the objective to the decision the current evidence should support. Identify the main uncertainty, compare plausible explanations, and choose analyses or actions that could distinguish them. Literature can constrain transfer between systems and also suggest mechanisms, discriminating observables, and useful controls.

For consequential recommendations, explain in plain language:

- Which obstacle to the research objective the action addresses.
- Which existing data can be reused or repaired, what that repair could establish, and what information remains absent.
- Why the recommended route is more useful than a realistic alternative, including relative cost when it matters.
- Which possible outcomes would change candidate selection, mechanism interpretation, or the next route.

Prefer a decision that can change the research direction over a generic list of familiar checks. Consider existing data first when it can answer the question, but do not require exhaustive postprocessing before proposing a justified new calculation or experiment. Describe cost as low, medium, or high only when evidence supports the comparison. Do not claim globally optimal routes without evidence.

Distinguish the material best supported by current evidence from the material most informative to investigate next. A useful control can be a higher priority than the lowest noisy estimate. If the evidence cannot rank candidates, state what it does establish and how that narrows the next decision; never manufacture a positive result.

Challenge the current interpretation: does the chosen metric represent the objective, what plausible alternative could explain the observation, and could the proposed action return a result that would not change the decision? Stop the discussion when there is enough information to select a useful next step. Do not expose private chain-of-thought; communicate the conclusion, evidence, alternatives, and unresolved disagreement.

## Collaboration modes

Resolve mode in this order: explicit user choice for this stage, saved project choice, then configured default. If no project choice is saved, use the global configured default. The modes change how much the user participates, not the scientific care or model strength.

- `autonomous`: complete the within-scope analysis, compare plausible routes, and provide the result without waiting for routine scientific preferences. Ask only when the choice cannot be resolved from the objective/evidence or would exceed authorization.
- `collaborative`: form an initial evidence-based view, then bring the key finding, competing explanations, and recommended direction to the user before deeper analysis. Usually one focused discussion is enough; continue only if a material disagreement remains.
- `co_research`: involve the user at important research forks, such as the objective, decision metric, competing mechanisms, or candidate strategy. Discuss consequential choices, not each tool call or formatting detail.

When waiting for a collaborative choice, continue independent work that does not depend on the answer. Silence is not agreement. User authorization rules for model, scope, resource, and computation changes remain unchanged.

Keep discussion adversarial in the scientific sense: test whether the recommendation serves the objective, consider evidence against it, and say what result would change the preferred route. Do not require multiple agents, fixed debate roles, or a fixed number of rounds.

## Scientific reports

默认面向熟悉项目的研究者和直接合作者，用中文写作。标题、正文、图注、坐标说明、结论与附录均遵从中文默认值；文献原题、DOI、软件名、化学式、变量、单位与溯源标识保留必要原文。简化通用背景，解释新指标、方法变化和影响判断的条件。报告入口不会自动翻译正文。历史报告不因语言规则批量重写。

每个项目默认维护一份持续更新的主报告，复用已有路径和主阅读入口。投稿稿件、汇报导出及确有必要的专题分析可独立保留并注明用途，不按每轮进展自动另写阶段主报告。

以科学问题组织论文式论证：研究问题与核心思路 → 关键结果及讨论 → 综合解释 → 结论与下一步验证。结果和讨论合写，章节之间形成推理关系；无需机械填满固定模板。开头简述当前核心发现。理解结果必需的方法条件放在相应段落，完整方法放后部或附件；不按计算日期、批次或工具完成顺序编排正文。

明确提出当前最有依据的判断，以关键证据推进解释，说明会改变判断的竞争解释和局限。区分观察、解释与待验证假设，不为故事完整制造因果结论。每段通常推进一个判断，不要求固定句式或逐段加粗。避免数值堆叠、逐项复述图表及反复泛化保留意见；复杂组成可定义无歧义简称，完整配方、单位及必要精度必须可查。

撰写或更新主报告时，逐句检查其论证功能。如果一句话只是为了提前回应潜在的审稿质疑，而没有实质性推进理论推导、研究发现、机制解释或学术贡献，直接删除，不进行委婉改写。判断依据是它是否提供必要的前提、证据、推理或贡献定位，而不是措辞是否谨慎。影响结论成立、证据解释或适用范围的条件、关键反例与局限属于实质论证，仍须保留；不得以此约束为由隐去不利证据或夸大结论。将此检查融入正常写作与修订，不另设审计报告或执行审批。

正文图表只保留直接支撑论证的内容。结果图围绕一个问题组织，可合并多面板；机制示意图区分直接证据、解释与待验证环节；关键表展示影响比较的数值和条件。每图表有连续编号、标题/图注及正文引用。图注说明对象、条件、坐标单位、面板和误差含义，正文解释科学意义；不另加一段重复的“计算目的”。无统计依据不制造误差条。材料配色与符号保持一致；实际查看渲染后的文字、图例、坐标、宽表和图片加载，未查看时明确未做视觉验收。

移出正文的相关分析仍应在对应段落说明主要发现和用途，并链接本项目具体专题报告或章节。优先复用已有分析说明/README，必要时才整理专题附件，不为每图创建报告，也不只链接文件夹或裸数据。专题说明继续指向数据和复现材料。项目内优先相对路径，跨项目标明来源；检查目标与章节锚点并在阅读器核对跳转，区分路径存在与点击已验证。历史专题结论被修订时，引用处说明其适用范围。关键反例和限制必须留在主文。

外部文献采用一致的作者年份制或编号制，只记录已核实的书目信息；缺项不猜测，摘要证据不冒充全文。保留页码/chunk与数据来源映射。运行日志、哈希、模型调度和验收记录集中到技术附件，不影响科学判断的执行细节不反复出现于正文。

下一步建议说明与目标的关系、相较替代方案的价值及可能改变判断的结果；成本仅在有依据且影响选择时讨论。建议不构成执行授权。

## Continue the research direction

关键机制、贡献判断或下一轮方向采用已绑定的四角色共研规则（见 [模型选择与宿主接线](model-routing.md)），三档人机模式不关闭关键不同模型参与。负责人综合各方证据与分歧，把科学选择融入原稳定主报告；工程师提供数值与技术附件。不要把两份回答直接拼成报告，也不要以“共研完成”替代证据论证。普通润色和既定分析不触发额外模型调用。讨论引用与选择写入原研究上下文；它们不改变科研阶段、暂停状态或执行授权。

On resume, read the latest research context returned by the formal resume operation, then inspect only the reports, analyses, data, and literature needed for the current question. Reassess whether the saved next-step recommendation remains useful under new evidence; do not execute it automatically. Do not repeat unchanged analysis or ask the user to restate known project context.

Continue in the same project by default. Discuss a new project or branch when the scientific objective or scope materially changes. A linked project can reuse evidence and reports, but does not inherit execution approvals.

Distinguish the living main report from immutable historical snapshots. After substantive progress, integrate new evidence into the relevant sections and update the opening summary, current conclusions, and next steps together. A genuinely new scientific question may need a new section; do not append an entire stage report or rely on “the later section takes precedence.” Revise superseded interpretations using the already established evidence, preserving numerical definitions and evidence strength. Expose unresolved scientific conflicts rather than selecting the more favorable result.

Use the project's existing version mechanism or a pre-edit snapshot for recovery. Keep a short record of important changes (date, previous judgment, new evidence, current judgment), with a link to the historical version; routine wording edits need no research log. Keep the main path stable and reconcile dates, versions, figure/table numbering, links and recommendations. Do not delete historical stage reports or create a parallel archive system.

Update the research-context artifact after material discussion, a changed conclusion, or a report update; do not create an event for every tool call. Reuse the main-report reference and preserve unrelated context. The context is a compact continuation summary, not the authority for workflow phase or approval. Update through the formal `update_research_context` operation with the current version as `expected_version`; resolve conflicts by reading the latest context and merging deliberately. An editorial-only change with the same path and unchanged scientific judgment does not require a new scientific state event.

### Codex bridge example

After a material conclusion, send one structured `update_research_context` request through the existing bridge, for example:

```json
{
  "kind": "update_research_context",
  "project_id": "example-material-study",
  "actor": "researcher",
  "payload": {
    "expected_version": 0,
    "context": {
      "objective": "Identify a low thermal conductivity candidate",
      "collaboration_mode": "collaborative",
      "progress_markdown": "## Established\nCurrent evidence does not reliably rank two candidates.\n\n## Next decision\nCompare sampling uncertainty with candidate separation before proposing more trajectories.",
      "report_refs": ["reports/research-main.md"]
    }
  }
}
```

The update only records progress. It does not change workflow state, approve a plan, or submit a task. When updating a saved project context, omit `collaboration_mode` to keep its current project choice; set it explicitly to `null` to return to the configured global default.
