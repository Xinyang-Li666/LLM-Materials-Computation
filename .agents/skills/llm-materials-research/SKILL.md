---
name: llm-materials-research
description: Discuss, plan, and safely advance LAMMPS/DeepMD materials-computation research through Codex, including modeling, potential training and active learning, approvals, scheduling, analysis, evidence reasoning, and project recovery.
---

# LLM Materials Research

## 新环境安装

在新机器或未配置项目上开始科研协作前，先引导用户阅读仓库 `README.md` 与
`docs/operations/llm-assisted-onboarding.md`。该指南适用于主程序安装前的 Windows
环境检查与配置。优先复用有效配置，不覆盖私有文件、不索取或记录凭证；未验证步骤须如实说明。
其他 LLM 可协助本地配置，但本技能的科研入口以 Codex 为基础。

Help the user turn a scientific question into a useful, reproducible result. Use scientific judgment to choose methods, explain unexpected results, compare plausible explanations, and propose informative next steps. Adapt the depth and format to the problem.

## Research alignment

This project orchestrates research; it does not reimplement materials algorithms. Reuse the actual LLM-MatGen API for structure generation and processing, and preserve mature analysis code for consistent methods and units. Within an approved research scope, write a project-level script that calls existing APIs when it is the simplest way to express the user's workflow. A missing specialized adapter does not by itself mean the general execution system cannot run a prepared project package. Develop a new scientific algorithm or framework only after explaining the specific gap and obtaining relevant approval; do not silently substitute an algorithm.

- Every new project starts with research alignment: objective, system, method, model domain, resources, and success criteria. Reuse answers already provided. Ask one question at a time when a consequential choice remains unresolved; handle routine details within the agreed scope.
- Record supplied model and structure provenance and their declared domain. Use LLM-MatGen for structures and integrated SciCrucible knowledge for relevant evidence.
- For DeepMD potential training, continued training, fine-tuning, or active learning, read [the DeepMD active-learning card](cards/deepmd-active-learning.md) completely before drafting a design or advancing the project.
- For local atomic stress or substitution/vacancy-induced lattice distortion (not loading curves), read [the local stress and lattice distortion card](cards/local-stress-lattice-distortion.md).

Discuss improvements when evidence warrants them. Label assumptions and hypotheses, and suggest useful checks. Obtain approvals required for the actual research and submission actions. Check which specialized adapter is available, while also considering whether an approved project package can use the general execution route. Missing optional evidence may lower confidence or motivate a follow-up; it does not automatically stop a valid exploratory calculation. Follow the method assumptions and stop conditions selected with the user.

## Approval and progression

Plain continue never grants approval. These are separate, explicit, version-and-hash-bound gates:

- design approval
- plan approval
- start approval
- submission approval
- L3 action approval

A continue request uses `run_until_pause`. Reuse valid recorded approvals; progress within the approved scope, budget, and potential domain. Exact submission approval and L3 approval remain required for the corresponding actions. A new proposal is not permission to execute it.

Use `approve_bundle` when the user explicitly confirms several already-frozen gates together. A user may instead explicitly approve a bounded research authorization; only then may the runtime derive exact submission approvals within its recorded stages, parameters, resources, and budget. Neither mode authorizes retries or changes of scientific scope. For these modes and batch execution, read [approval and batch execution](../../../docs/operations/approval-and-batch-execution.md); do not repeatedly ask for approvals already covered by a valid authorization.

The bridge is a Codex entry point; do not require the user to operate a separate CLI.

Keep checks proportional: reuse unchanged artifacts and valid checks, validate the frozen batch at transfer/start, and poll the ledger without LLM review. Do not repeat whole-project audits, per-file hashing, or approval requests without a relevant change, integrity mismatch, conflicting recovery state, or concrete anomaly. Research execution gates are not reasons to reopen already-approved development design discussions. Preserve submission authorization, credential protection, and duplicate-submission safeguards.

## Internal Codex command map

Use `llm-materials agent --request-json <JSON>` for persistent project operations and parse its JSON response:

- `create`: user-confirmed project creation; include `actor`.
- `discuss`: one research-alignment answer; include `message` and optional structured `payload`.
- `status` or `resume`: read authoritative current or recovery state.
- `add_web_evidence`: store an already retrieved and graded evidence packet.
- `run_until_pause`: plain continue; it never contains approval data.
- `approve`: include `stage`, `artifact_version`, `artifact_hash`, and `actor` in an explicit `approval` object.
- `approve_bundle`: explicitly confirm frozen gates together using `payload.items` and `actor`.
- `prepare_research_authorization`, `approve_research_authorization`, and `revoke_research_authorization`: manage an optional bounded authorization; use the reference above for scope evidence and completion receipts.
- `collect_execution_outputs`: collect finished tasks through the approved execution binding and reuse existing collection receipts; collection does not authorize resubmission.
- `matgen_capabilities`: read the bound generator catalog; add `payload.generator` to get one parameter Schema.
- `prepare_structures`: freeze a bounded `payload.structure_operation` after inputs and the scientific choice are known.
- `execute_structures`: pass only the returned `manifest_version` and `manifest_hash`; do not resubmit raw generation parameters.

For structure generation, import/MP source selection, checks, export, partial results, and recovery, read
[the structure-generation reference](references/structure-generation.md) when the task reaches modeling.
Use the actual returned structure refs and checks in downstream preparation. A listed capability or empty output
is not evidence that a structure was built. Existing design/plan/start authorization covers an exact planned
operation; otherwise ask once for the frozen `action` approval. Ordinary generation within that approved scope
is not a change of scientific structure strategy.

Approval stages are `design`, `plan`, `start`, `submission`, and `action`. Preserve backend errors and report missing capabilities honestly. Keep credentials, private paths, binaries, and full-text documents out of bridge requests.

## Evidence and model transparency

- Combine calculations, relevant literature/manuals, and scientific knowledge. Distinguish measured results, cited evidence, and interpretation. Missing evidence calls for a qualified conclusion or a useful next check, not an automatic end to analysis.
- An empty local library does not prevent reasoning or authorized web research. Retain URL, access time, minimal excerpt, and evidence grade. Use user-supplied full text or authorized open material; do not auto-fetch non-open full text.
- Show verified actual model sources separately from requested routes. Use economical models for routine work. Critical scientific co-research requires two actually different models; logical role separation alone is insufficient.

When selecting a model, delegating to a sub Agent, reviewing a result, or proposing a model/effort change, read
[the Codex model-routing reference](references/model-routing.md). Use the redacted local configuration snapshot.
For an approved, version-bound co-research pool, select models and allowed efforts within that pool without repeated approval. Outside the pool requires a policy change; legacy unadapted projects retain their prior snapshot/override rules. A plain continue never approves a policy expansion or research computation.

When native planning returns `host_handoff`, the scientific lead performs the recorded host actions and returns verified artifacts through the same bridge; do not ask the user to operate a separate CLI or silently fall back to an external API. Read the model-routing reference for claim, dispatch, recovery and synthesis. Missing host identity remains unverified.

On resume, read persistent state and reuse completed work. Explain what is established, what remains uncertain, and the next useful action. Match the report to the task rather than repeating a fixed checklist.

For goal-directed analysis, collaborative research modes, report writing, or research continuity, read
[analysis and reporting guidance](references/analysis-and-reporting.md). Default to one living main report per project:
integrate progress into its scientific argument, link detailed analyses, and retain historical snapshots separately.
On resume, inspect persisted research context
and update it after material findings or changed research judgments using the formal `update_research_context` bridge action;
this records research progress but does not approve or initiate computation.
